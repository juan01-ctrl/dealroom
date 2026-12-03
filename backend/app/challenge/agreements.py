from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from psycopg.types.json import Jsonb

from .approval_policy import creator_fingerprint, fingerprint
from .approvals import Conflict, Missing, offer_language, parse_candidate
from .negotiation import ScopedOffer, complete, compute_quote, money, policy_result, render_quote
from .outcomes import compare_offer
from .terms import Terms, term_patch

PROOF_COPY = {
    "confirm": "Brand confirmed the offer.",
    "firm_offer": "Brand sent a firm offer.",
}


def agreement_view(row):
    if not row:
        return None
    keys = ("id", "conversation_id", "lineage_id", "parent_agreement_id", "terms", "created_at")
    return {key: row[key] for key in keys} | {
        "amount": money(row["amount"]),
        "comparison": compare_offer(row.get("first_offer"), row["terms"], money(row["amount"])),
        "currency": "USD",
    }


def firm_terms(sheet):
    terms = Terms.model_validate(sheet["terms"])
    amount = "0.00" if terms.noncash_description else terms.brand_amount
    if amount is not None and complete(terms) and not sheet["unresolved"] and not sheet["defaults"]:
        return terms, amount
    return None


class Agreements:
    def __init__(self, chats):
        self.chats = chats

    async def lock_creator(self, connection, creator_id):
        cursor = await connection.execute(
            "SELECT id,profile,voice,policy_version FROM challenge_creator WHERE id=%s FOR UPDATE",
            (creator_id,),
        )
        return await cursor.fetchone()

    async def context(self, connection, conversation_id):
        cursor = await connection.execute(
            """
            SELECT own.id AS own_id, c.parent_agreement_id, coalesce(parent.lineage_id,c.id) AS lineage_id,
                   h.agreement_id AS current_agreement_id
            FROM challenge_conversation c
            LEFT JOIN challenge_agreement own ON own.conversation_id=c.id
            LEFT JOIN challenge_agreement parent ON parent.id=c.parent_agreement_id
            LEFT JOIN challenge_agreement_head h ON h.lineage_id=coalesce(parent.lineage_id,c.id)
            WHERE c.id=%s
            """,
            (conversation_id,),
        )
        return await cursor.fetchone()

    async def get(self, connection, *, agreement_id=None, conversation_id=None):
        cursor = await connection.execute(
            "SELECT * FROM challenge_agreement WHERE id=%s OR conversation_id=%s",
            (agreement_id, conversation_id),
        )
        return await cursor.fetchone()

    async def proof(self, connection, action_id):
        cursor = await connection.execute(
            "SELECT * FROM challenge_close_proof WHERE id=%s", (action_id,)
        )
        return await cursor.fetchone()

    async def evaluate(self, connection, creator, conversation_id, candidate):
        reservations = await self.chats.reservations(
            connection, creator["id"], conversation_id=conversation_id
        )
        policy = creator["profile"] | {"reservations": reservations}
        if not complete(candidate.terms):
            return "incomplete_terms", []
        if Decimal(candidate.amount) == 0 and not candidate.terms.noncash_description:
            return "invalid_amount", []
        return policy_result(candidate.terms, policy, datetime.now(UTC).date(), candidate.amount)

    async def validate_proof(self, connection, conversation_id, action_id, creator, candidate):
        proof = await self.proof(connection, action_id)
        latest_sheet = await (
            await connection.execute(
                "SELECT id FROM challenge_deal_sheet WHERE conversation_id=%s ORDER BY id DESC LIMIT 1",
                (conversation_id,),
            )
        ).fetchone()
        latest_job = await (
            await connection.execute(
                "SELECT id FROM challenge_negotiation_job WHERE conversation_id=%s ORDER BY sequence DESC LIMIT 1",
                (conversation_id,),
            )
        ).fetchone()
        context = await self.context(connection, conversation_id)
        valid = bool(
            proof
            and latest_sheet
            and latest_job
            and context
            and not context["own_id"]
            and context["current_agreement_id"] == context["parent_agreement_id"]
            and proof["conversation_id"] == conversation_id
            and latest_sheet["id"] == proof["sheet_id"]
            and latest_job["id"] == action_id
            and proof["expires_at"] > datetime.now(UTC)
            and proof["policy_fingerprint"] == creator_fingerprint(creator)
            and fingerprint(proof["candidate"]) == fingerprint(candidate.model_dump(mode="json"))
        )
        return proof if valid else None

    async def submit(self, conversation_id, revision_id, kind, actor, key):
        if actor != "brand":
            raise Missing
        payload = {"revision_id": str(revision_id), "kind": kind}
        scope = f"close:{conversation_id}"
        async with self.chats.connection() as connection:
            replay = await self.chats.replay(connection, scope, key, payload)
            if replay:
                return replay
            conversation = await self.chats.get_conversation(connection, conversation_id)
            creator = await self.lock_creator(connection, conversation["creator_id"])
            await self.chats.get_conversation(connection, conversation_id, lock=True)
            context = await self.context(connection, conversation_id)
            if context["own_id"] or context["current_agreement_id"] != context["parent_agreement_id"]:
                raise Conflict("This negotiation has already ended or been replaced.")
            row = await (
                await connection.execute(
                    """
                    SELECT d.*, j.state FROM challenge_deal_sheet d JOIN challenge_job j
                      ON j.id=(SELECT id FROM challenge_negotiation_job WHERE conversation_id=d.conversation_id ORDER BY sequence DESC LIMIT 1)
                      AND d.job_id=j.id
                    WHERE d.conversation_id=%s AND d.job_id=%s
                    ORDER BY d.id DESC LIMIT 1
                    """,
                    (conversation_id, revision_id),
                )
            ).fetchone()
            if not row or row["policy_fingerprint"] != creator_fingerprint(creator):
                raise Conflict("This offer is no longer current. Refresh the conversation.")
            sheet = row["payload"]
            quote = sheet.get("quote")
            publication = quote and row["state"] == "done" and sheet["status"] == "quoted"
            review = (
                kind == "firm_offer"
                and row["state"] == "waiting"
                and sheet["status"] == "awaiting_review"
            )
            if not (publication or review):
                raise Conflict("Confirm a current, complete offer.")
            if review:
                approval = await (
                    await connection.execute(
                        """
                    SELECT a.id,a.expires_at FROM challenge_approval a
                    JOIN challenge_deal_revision d ON d.id=a.id
                    WHERE d.job_id=%s AND a.state='pending' AND a.action='offer'
                    """,
                        (revision_id,),
                    )
                ).fetchone()
                if not approval:
                    raise Conflict("The reviewed offer is no longer current.")
                expires_at = approval["expires_at"]
            else:
                expires_at = datetime.fromisoformat(sheet["valid_until"])
            if expires_at <= datetime.now(UTC):
                raise Conflict("This offer has expired.")
            if kind == "confirm":
                if sheet["offer_id"] != str(revision_id) or not quote.get("offer_terms"):
                    raise Conflict("This offer is no longer confirmable.")
                terms, amount = Terms.model_validate(quote["offer_terms"]), quote["total"]
            else:
                firm = firm_terms(sheet)
                if firm is None:
                    raise Conflict(
                        "The brand needs a complete package and exact amount before sending a firm offer."
                    )
                terms, amount = firm
            provisional = ScopedOffer(terms=terms, amount=amount, reasons=[])
            stop, reasons = await self.evaluate(connection, creator, conversation_id, provisional)
            if stop:
                raise Conflict("The creator’s policy or existing reservations prevent this agreement.")
            candidate = provisional.model_copy(update={"reasons": reasons})
            if (
                kind == "firm_offer"
                and publication
                and not reasons
                and Decimal(amount) < Decimal(quote["total"])
            ):
                result = await self.chats.enqueue(
                    connection,
                    conversation_id,
                    scope,
                    key,
                    payload | {"message": PROOF_COPY[kind]},
                    replay_payload=payload,
                    message_kind="activity",
                )
                action = {"id": result["action_id"], "conversation_id": conversation_id}
                await self.chats.write_sheet(
                    connection, action, sheet, policy_fingerprint=creator_fingerprint(creator)
                )
                original_terms = Terms.model_validate(quote["offer_terms"])
                await self.chats.finish_reply(
                    connection,
                    action,
                    render_quote(
                        original_terms,
                        quote,
                        sheet.get("reply_language") or "en",
                        creator["id"],
                        voice=creator["profile"].get("voice_settings"),
                        follow_up=True,
                    ),
                )
                return result
            if review:
                await connection.execute(
                    "UPDATE challenge_approval SET state='superseded' WHERE id=%s", (approval["id"],)
                )
                await connection.execute(
                    "UPDATE challenge_job SET state='superseded' WHERE id=%s", (revision_id,)
                )
            result = await self.chats.enqueue(
                connection,
                conversation_id,
                scope,
                key,
                payload | {"message": PROOF_COPY[kind]},
                replay_payload=payload,
                message_kind="activity",
            )
            action = {"id": result["action_id"], "conversation_id": conversation_id}
            await connection.execute(
                "INSERT INTO challenge_close_proof VALUES (%s,%s,%s,%s,%s,%s,%s)",
                (
                    action["id"],
                    conversation_id,
                    row["id"],
                    kind,
                    Jsonb(candidate.model_dump(mode="json")),
                    creator_fingerprint(creator),
                    expires_at,
                ),
            )
            if not reasons:
                await self.commit_agreement(
                    connection, action, creator, candidate, context, sheet.get("reply_language")
                )
            return result

    async def commit_agreement(
        self, connection, action, creator, candidate, context, language, decision_id=None
    ):
        agreement_id = uuid4()
        terms = candidate.terms
        conversation_id, lineage_id = action["conversation_id"], context["lineage_id"]
        original_sheet = await self.chats.latest_sheet(connection, conversation_id)
        baseline = original_sheet.get("first_offer") if original_sheet else None
        if context["parent_agreement_id"]:
            parent = await self.get(connection, agreement_id=context["parent_agreement_id"])
            baseline = parent["first_offer"]
        await connection.execute(
            """
            INSERT INTO challenge_agreement
              (id,conversation_id,lineage_id,parent_agreement_id,creator_id,proof_id,decision_id,terms,amount,policy_fingerprint,first_offer)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                agreement_id,
                conversation_id,
                lineage_id,
                context["parent_agreement_id"],
                creator["id"],
                action["id"],
                decision_id,
                Jsonb(terms.model_dump(mode="json")),
                candidate.amount,
                creator_fingerprint(creator),
                Jsonb(baseline) if baseline is not None else None,
            ),
        )
        await connection.execute(
            """
            INSERT INTO challenge_agreement_head VALUES (%s,%s)
            ON CONFLICT (lineage_id) DO UPDATE SET agreement_id=EXCLUDED.agreement_id
            """,
            (lineage_id, agreement_id),
        )
        if terms.exclusivity_days:
            end = terms.publication_date + timedelta(days=terms.exclusivity_days - 1)
            await connection.execute(
                """
                INSERT INTO challenge_agreement_reservation VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (lineage_id) DO UPDATE SET agreement_id=EXCLUDED.agreement_id,
                    category=EXCLUDED.category, start_date=EXCLUDED.start_date, end_date=EXCLUDED.end_date
                """,
                (lineage_id, agreement_id, creator["id"], terms.category, terms.publication_date, end),
            )
        else:
            await connection.execute(
                "DELETE FROM challenge_agreement_reservation WHERE lineage_id=%s", (lineage_id,)
            )
        agreement = agreement_view(await self.get(connection, agreement_id=agreement_id))
        await self.chats.record_frame(
            connection,
            conversation_id,
            action["id"],
            "agreement.closed",
            {
                "agreement": {
                    key: str(value)
                    if key not in {"terms", "comparison"} and value is not None
                    else value
                    for key, value in agreement.items()
                }
            },
        )
        confirmation = "Acuerdo registrado." if language == "es" else "Agreement recorded."
        await self.chats.finish_reply(connection, action, confirmation, kind="activity")

    async def resolve(self, action, state):
        async with self.chats.connection() as connection:
            creator = await self.lock_creator(connection, action["creator_id"])
            if not await self.chats.owns_lease(connection, action):
                return
            record = await self.chats.approvals.record(connection, state["approval_id"])
            candidate = parse_candidate(record["candidate"])
            decision = await (
                await connection.execute(
                    "SELECT * FROM challenge_creator_decision WHERE id=%s AND approval_id=%s",
                    (state["decision_id"], state["approval_id"]),
                )
            ).fetchone()
            valid = (
                record["action"] == "close"
                and record["state"] == "decided"
                and record["job_id"] == action["id"]
                and decision
                and decision["actor"] == creator["id"]
                and await self.chats.approvals.is_current(connection, record, creator, candidate)
            )
            if not valid:
                await connection.execute(
                    "UPDATE challenge_approval SET state='superseded' WHERE id=%s", (record["id"],)
                )
                await self.chats.finish_reply(
                    connection, action, self.chats.approvals.unavailable(state)
                )
                return
            if decision["action"] == "approve":
                context = await self.context(connection, action["conversation_id"])
                await self.commit_agreement(
                    connection,
                    action,
                    creator,
                    candidate,
                    context,
                    offer_language(state),
                    decision["id"],
                )
            else:
                reply = (
                    "Gracias. No podemos cerrar este acuerdo."
                    if offer_language(state) == "es"
                    else "Thanks. We can’t enter this agreement."
                )
                await self.chats.finish_reply(connection, action, reply)
            await connection.execute(
                "UPDATE challenge_approval SET state='resolved' WHERE id=%s", (record["id"],)
            )

    async def active_amendment(self, connection, agreement_id):
        row = await (
            await connection.execute(
                """
                SELECT c.id FROM challenge_conversation c
                JOIN LATERAL (
                    SELECT j.state, s.payload FROM challenge_negotiation_job j
                    LEFT JOIN challenge_deal_sheet s ON s.job_id=j.id AND s.kind='result'
                    WHERE j.conversation_id=c.id ORDER BY j.sequence DESC LIMIT 1
                ) current ON true
                LEFT JOIN challenge_agreement a ON a.conversation_id=c.id
                WHERE c.parent_agreement_id=%s AND a.id IS NULL
                  AND coalesce(current.payload->>'status','') NOT IN ('declined','withdrawn')
                ORDER BY current.state, c.created_at DESC, c.id LIMIT 1
                """,
                (agreement_id,),
            )
        ).fetchone()
        return row["id"] if row else None

    async def open_amendment(self, connection, conversation, old, scope, key, payload):
        context = await self.context(connection, conversation["id"])
        if context["current_agreement_id"] != old["id"]:
            raise Conflict("Use the current agreement to request a change.")
        baseline = Terms.model_validate(old["terms"])
        patch, unresolved = term_patch(
            payload["message"], current=baseline, offer=baseline, original=baseline
        )
        changed = Terms.model_validate(old["terms"] | {key: value for key, (value, _) in patch.items()})
        if changed.model_dump(mode="json") == old["terms"] or unresolved:
            raise Conflict("Describe a specific change to the recorded terms to open an amendment.")
        pending = await self.active_amendment(connection, old["id"])
        if pending:
            raise Conflict("An amendment is already open. Continue in that conversation.")
        child = uuid4()
        await connection.execute(
            "INSERT INTO challenge_conversation (id,creator_id,brand_name,parent_agreement_id) VALUES (%s,%s,%s,%s)",
            (child, conversation["creator_id"], conversation["brand_name"], old["id"]),
        )
        return await self.chats.enqueue(connection, child, scope, key, payload)

    async def amendment_seed(self, connection, conversation_id, creator):
        context = await self.context(connection, conversation_id)
        if not context["parent_agreement_id"]:
            return None
        parent = await self.get(connection, agreement_id=context["parent_agreement_id"])
        terms = Terms.model_validate(parent["terms"])
        quote = compute_quote(terms, creator["profile"], 0)
        difference = parent["amount"] - Decimal(quote["total"])
        quote["brand_offer_adjustment"] = money(max(difference, 0))
        quote["offer_terms"] = parent["terms"]
        return {
            "terms": parent["terms"],
            "status": "quoted",
            "stage": 0,
            "quote": quote,
            "brand": {"first_amount": (parent["first_offer"] or {}).get("amount")},
            "first_offer": parent["first_offer"],
            "baseline_frozen": True,
        }
