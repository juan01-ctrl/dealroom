import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .agreements import Agreements, agreement_view, firm_terms
from .approval_policy import creator_fingerprint
from .approvals import ApprovalStore, Conflict, Missing
from .creator_workspace import CreatorWorkspace
from .negotiation import policy_result
from .outcomes import comparison_for_sheet
from .terms import Terms, acknowledgment_language

MIGRATIONS = Path(__file__).resolve().parents[2] / "challenge_migrations"
CREATORS = Path(__file__).with_name("creators.json")


class ChatStore:
    def __init__(self, url):
        self.url = url
        self.approvals = ApprovalStore(self)
        self.agreements = Agreements(self)
        self.workspace = CreatorWorkspace(self)

    @asynccontextmanager
    async def connection(self):
        async with await AsyncConnection.connect(self.url, row_factory=dict_row) as connection:
            yield connection

    async def migrate(self, *, seed_examples=False):
        async with self.connection() as connection:
            await connection.execute("SELECT pg_advisory_xact_lock(hashtext('challenge-migration'))")
            await connection.execute(
                "CREATE TABLE IF NOT EXISTS challenge_schema_version (name text PRIMARY KEY)"
            )
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                applied = await (
                    await connection.execute(
                        "SELECT 1 FROM challenge_schema_version WHERE name=%s", (migration.name,)
                    )
                ).fetchone()
                if not applied:
                    await connection.execute(migration.read_text())
                    await connection.execute(
                        "INSERT INTO challenge_schema_version VALUES (%s)", (migration.name,)
                    )
            for profile in json.loads(CREATORS.read_text()):
                creator_id, name, voice = (profile.pop(field) for field in ("id", "name", "voice"))
                await connection.execute(
                    "INSERT INTO challenge_creator (id,name,voice,profile) VALUES (%s, %s, %s, %s) ON CONFLICT (id) DO NOTHING",
                    (creator_id, name, voice, Jsonb(profile)),
                )
                if deal := profile.get("active_deal"):
                    await connection.execute(
                        """
                        INSERT INTO challenge_category_reservation (creator_id,category,brand,end_date)
                        VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING
                        """,
                        (creator_id, deal["category"], deal["brand"], deal["end_date"]),
                    )
                current = await self.workspace.require(connection, creator_id, creator_id)
                await self.workspace.record_initial(connection, current)
            if seed_examples:
                await self.workspace.seed_examples(connection)
        async with AsyncPostgresSaver.from_conn_string(self.url) as saver:
            await saver.setup()

    async def creators(self):
        async with self.connection() as connection:
            cursor = await connection.execute("SELECT id, name FROM challenge_creator ORDER BY id")
            return await cursor.fetchall()

    async def inbox(self, creator_id, *, filtered=False):
        async with self.connection() as connection:
            if not await (
                await connection.execute("SELECT id FROM challenge_creator WHERE id = %s", (creator_id,))
            ).fetchone():
                raise Missing
            cursor = await connection.execute(
                """
                SELECT c.id, c.brand_name,
                       CASE WHEN EXISTS (SELECT 1 FROM challenge_agreement a WHERE a.conversation_id=c.id) THEN 'closed'
                            WHEN j.state IN ('queued','running','waiting','failed') THEN j.state
                            ELSE coalesce(s.payload->>'status', j.state) END AS state,
                       (s.payload->'brand'->>'latest_amount') AS amount,
                       coalesce((s.payload->'brand'->>'product_only')::boolean,false) AS product_only,
                       coalesce((s.payload->>'score')::integer,0) AS score
                FROM challenge_conversation c
                JOIN LATERAL (
                    SELECT id, sequence, state FROM challenge_negotiation_job
                    WHERE conversation_id = c.id ORDER BY sequence DESC LIMIT 1
                ) j ON true
                LEFT JOIN LATERAL (
                    SELECT payload FROM challenge_deal_sheet WHERE conversation_id=c.id ORDER BY id DESC LIMIT 1
                ) s ON true
                WHERE c.creator_id = %s
                  AND coalesce(s.payload->>'status' = 'filtered' AND j.state='done',false) = %s
                ORDER BY coalesce((s.payload->>'tier')::integer,1) DESC,
                         coalesce((s.payload->>'score')::integer,0) DESC, j.sequence DESC, c.id
                """,
                (creator_id, filtered),
            )
            return await cursor.fetchall()

    async def start(self, creator_id, brand_name, message, key):
        payload = {"creator_id": creator_id, "brand_name": brand_name, "message": message}
        async with self.connection() as connection:
            replay = await self.replay(connection, "start", key, payload)
            if replay:
                return replay
            if not await (
                await connection.execute("SELECT id FROM challenge_creator WHERE id = %s", (creator_id,))
            ).fetchone():
                raise Missing
            conversation = uuid4()
            await connection.execute(
                "INSERT INTO challenge_conversation (id, creator_id, brand_name) VALUES (%s, %s, %s)",
                (conversation, creator_id, brand_name),
            )
            return await self.enqueue(connection, conversation, "start", key, payload)

    async def add_message(self, conversation_id, message, key):
        scope, payload = str(conversation_id), {"message": message}
        async with self.connection() as connection:
            replay = await self.replay(connection, scope, key, payload)
            if replay:
                return replay
            conversation = await self.get_conversation(connection, conversation_id)
            await self.agreements.lock_creator(connection, conversation["creator_id"])
            await self.get_conversation(connection, conversation_id, lock=True)
            if agreement := await self.agreements.get(connection, conversation_id=conversation_id):
                return await self.agreements.open_amendment(
                    connection, conversation, agreement, scope, key, payload
                )
            current = await self.latest_sheet(connection, conversation_id)
            if current and current["status"] in {"declined", "withdrawn"}:
                raise Conflict(
                    "This negotiation has ended. Start a new conversation to discuss a different offer."
                )
            language = acknowledgment_language(message)
            if language and current and current["status"] == "quoted":
                acknowledgment = await self.enqueue(
                    connection, conversation_id, scope, key, payload, acknowledgment=True
                )
                reply = (
                    "Claro, quedo pendiente."
                    if language == "es"
                    else "Sounds good. Let me know if you have any questions."
                )
                await self.write_reply(
                    connection,
                    {"id": acknowledgment["action_id"], "conversation_id": conversation_id},
                    reply,
                )
                return acknowledgment
            cursor = await connection.execute(
                """
                SELECT j.id, (EXISTS (SELECT 1 FROM challenge_deal_revision d WHERE d.job_id=j.id) OR
                  EXISTS (SELECT 1 FROM challenge_close_proof p WHERE p.id=j.id)) AS reviewed
                FROM challenge_job j WHERE j.conversation_id=%s AND j.state IN ('queued','running','waiting')
                FOR UPDATE
                """,
                (conversation_id,),
            )
            active = await cursor.fetchone()
            if active:
                if not active["reviewed"]:
                    raise Conflict("Wait for the current reply before sending another message.")
                await connection.execute(
                    """
                    UPDATE challenge_approval a SET state='superseded' FROM challenge_deal_revision d
                    WHERE a.id=d.id AND d.job_id=%s AND a.state IN ('pending','decided')
                    """,
                    (active["id"],),
                )
                await connection.execute(
                    "UPDATE challenge_job SET state='superseded', lease_token=NULL, lease_until=NULL WHERE id=%s",
                    (active["id"],),
                )
                await self.record_frame(connection, conversation_id, active["id"], "reply.done", {})
            return await self.enqueue(connection, conversation_id, scope, key, payload)

    async def request_scope_alternative(self, conversation_id, offer_id, actor, key):
        if actor != "brand":
            raise Missing
        scope, payload = f"scope-alternative:{conversation_id}", {"offer_id": str(offer_id)}
        async with self.connection() as connection:
            replay = await self.replay(connection, scope, key, payload)
            if replay:
                return replay
            conversation = await self.get_conversation(connection, conversation_id)
            creator = await self.agreements.lock_creator(connection, conversation["creator_id"])
            await self.get_conversation(connection, conversation_id, lock=True)
            context = await self.agreements.context(connection, conversation_id)
            row = await (
                await connection.execute(
                    """
                    SELECT j.id, j.state, d.payload, d.policy_fingerprint
                    FROM challenge_negotiation_job j
                    LEFT JOIN LATERAL (
                        SELECT payload, policy_fingerprint FROM challenge_deal_sheet
                        WHERE job_id = j.id ORDER BY id DESC LIMIT 1
                    ) d ON true
                    WHERE j.conversation_id = %s ORDER BY j.sequence DESC LIMIT 1
                    """,
                    (conversation_id,),
                )
            ).fetchone()
            sheet = (row["payload"] if row else None) or {}
            alternative = sheet.get("scope_alternative") or {}
            valid_until = sheet.get("valid_until")
            if (
                not row
                or row["id"] != offer_id
                or row["state"] != "done"
                or row["policy_fingerprint"] != creator_fingerprint(creator)
                or context["own_id"]
                or context["current_agreement_id"] != context["parent_agreement_id"]
                or sheet.get("offer_id") != str(offer_id)
                or sheet.get("status") != "quoted"
                or not valid_until
                or datetime.fromisoformat(valid_until) <= datetime.now(UTC)
                or not alternative.get("offer_terms")
            ):
                raise Conflict("This alternative is no longer available. Refresh the conversation.")
            message = (
                "La marca solicitó el alcance alternativo."
                if sheet.get("reply_language") == "es"
                else "Brand requested the alternative scope."
            )
            action = await self.enqueue(
                connection,
                conversation_id,
                scope,
                key,
                {"message": message},
                replay_payload=payload,
                message_kind="activity",
            )
            await connection.execute(
                """
                INSERT INTO challenge_scope_request (job_id,source_offer_id,terms,displayed_total)
                VALUES (%s,%s,%s,%s)
                """,
                (action["action_id"], offer_id, Jsonb(alternative["offer_terms"]), alternative["total"]),
            )
            return action

    async def replay(self, connection, scope, key, payload):
        await connection.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"challenge:{scope}:{key}",)
        )
        cursor = await connection.execute(
            """
            SELECT j.conversation_id, j.id AS action_id, i.payload
            FROM challenge_idempotency i JOIN challenge_job j ON j.id = i.action_id
            WHERE i.scope = %s AND i.key = %s
            """,
            (scope, key),
        )
        result = await cursor.fetchone()
        if result and result.pop("payload") != payload:
            raise Conflict("This idempotency key was used with a different request.")
        return result

    async def enqueue(
        self,
        connection,
        conversation_id,
        scope,
        key,
        payload,
        *,
        replay_payload=None,
        message_kind="message",
        acknowledgment=False,
    ):
        action_id = uuid4()
        await connection.execute(
            "INSERT INTO challenge_job (id, conversation_id, state, acknowledgment) VALUES (%s, %s, %s, %s)",
            (action_id, conversation_id, "done" if acknowledgment else "queued", acknowledgment),
        )
        await connection.execute(
            "INSERT INTO challenge_idempotency VALUES (%s, %s, %s, %s)",
            (scope, key, Jsonb(replay_payload if replay_payload is not None else payload), action_id),
        )
        await connection.execute(
            """
            INSERT INTO challenge_message (conversation_id, job_id, role, text, kind)
            VALUES (%s, %s, 'brand', %s, %s)
            """,
            (conversation_id, action_id, payload["message"], message_kind),
        )
        if not acknowledgment:
            await self.record_frame(connection, conversation_id, action_id, "thinking", {})
        return {"conversation_id": conversation_id, "action_id": action_id}

    async def get_conversation(self, connection, conversation_id, *, lock=False):
        query = "SELECT id, creator_id, brand_name FROM challenge_conversation WHERE id = %s"
        cursor = await connection.execute(query + (" FOR UPDATE" if lock else ""), (conversation_id,))
        result = await cursor.fetchone()
        if result is None:
            raise Missing
        return result

    async def snapshot(self, conversation_id):
        async with self.connection() as connection:
            await connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            state = await self.get_conversation(connection, conversation_id)
            messages = await connection.execute(
                "SELECT id, role, text, kind FROM challenge_message WHERE conversation_id = %s ORDER BY id",
                (conversation_id,),
            )
            state["messages"] = await messages.fetchall()
            state["deal"] = await self.latest_sheet(connection, conversation_id)
            if state["deal"] is not None:
                state["deal"]["comparison"] = comparison_for_sheet(state["deal"])
            events = await connection.execute(
                "SELECT coalesce(max(id), 0) AS cursor FROM challenge_event WHERE conversation_id = %s",
                (conversation_id,),
            )
            state["last_event_id"] = (await events.fetchone())["cursor"]
            latest = await connection.execute(
                "SELECT id, state FROM challenge_negotiation_job WHERE conversation_id = %s ORDER BY sequence DESC LIMIT 1",
                (conversation_id,),
            )
            action = await latest.fetchone()
            state["pending_action_id"] = (
                action["id"] if action and action["state"] in ("queued", "running") else None
            )
            state["failed_action_id"] = action["id"] if action and action["state"] == "failed" else None
            state["waiting_for_creator"] = False
            lineage = await self.agreements.context(connection, conversation_id)
            owned = await self.agreements.get(connection, conversation_id=conversation_id)
            parent = await self.agreements.get(connection, agreement_id=lineage["parent_agreement_id"])
            current = await self.agreements.get(connection, agreement_id=lineage["current_agreement_id"])
            state["agreement"] = agreement_view(owned)
            state["parent_agreement"] = agreement_view(parent)
            state["current_agreement_id"] = lineage["current_agreement_id"]
            state["active_amendment_conversation_id"] = (
                await self.agreements.active_amendment(connection, owned["id"])
                if owned and owned["id"] == lineage["current_agreement_id"]
                else None
            )
            state["current_agreement_conversation_id"] = current["conversation_id"] if current else None
            state["confirmable"] = False
            state["firm_offer_available"] = False
            if action and action["state"] in {"done", "waiting"} and not owned:
                latest = await (
                    await connection.execute(
                        "SELECT payload, policy_fingerprint FROM challenge_deal_sheet WHERE conversation_id=%s AND job_id=%s ORDER BY id DESC LIMIT 1",
                        (conversation_id, action["id"]),
                    )
                ).fetchone()
                owner = await self.workspace.require(
                    connection, state["creator_id"], state["creator_id"]
                )
                policy_key = creator_fingerprint(owner)
                now = datetime.now(UTC)
                if action["state"] == "waiting":
                    review = await (
                        await connection.execute(
                            """
                            SELECT a.expires_at, a.policy_fingerprint, a.action
                            FROM challenge_approval a JOIN challenge_deal_revision d ON d.id=a.id
                            WHERE d.job_id=%s AND a.state='pending'
                            ORDER BY a.created_at DESC LIMIT 1
                            """,
                            (action["id"],),
                        )
                    ).fetchone()
                    if review and review["policy_fingerprint"] == policy_key:
                        state["approval_expires_at"] = review["expires_at"]
                        state["approval_expired"] = review["expires_at"] <= now
                        state["waiting_for_creator"] = not state["approval_expired"]
                        state["firm_offer_available"] = bool(
                            state["waiting_for_creator"]
                            and review["action"] == "offer"
                            and latest
                            and latest["policy_fingerprint"] == policy_key
                            and latest["payload"]["status"] == "awaiting_review"
                            and firm_terms(latest["payload"])
                        )
                    elif review and state["deal"]:
                        state["deal"]["policy_stale"] = True
                elif latest and latest["policy_fingerprint"] != policy_key:
                    if state["deal"] and state["deal"]["status"] in {"quoted", "awaiting_review"}:
                        state["deal"]["policy_stale"] = True
                elif latest:
                    payload = latest["payload"]
                    validity = payload.get("valid_until")
                    state["confirmable"] = bool(
                        payload.get("quote") and validity and datetime.fromisoformat(validity) > now
                    )
                    state["firm_offer_available"] = bool(state["confirmable"] and firm_terms(payload))
            return state

    async def events(self, conversation_id, after):
        async with self.connection() as connection:
            await self.get_conversation(connection, conversation_id)
            events = await connection.execute(
                """
                SELECT id, action_id, type, data
                FROM challenge_event WHERE conversation_id = %s AND id > %s ORDER BY id LIMIT 100
                """,
                (conversation_id, after),
            )
            return await events.fetchall()

    async def claim(self):
        lease = uuid4()
        async with self.connection() as connection:
            cursor = await connection.execute(
                """
                WITH picked AS (
                    SELECT id FROM challenge_job
                    WHERE (state = 'queued' AND available_at <= now())
                       OR (state = 'running' AND lease_until < now())
                    ORDER BY sequence LIMIT 1 FOR UPDATE SKIP LOCKED
                )
                UPDATE challenge_job j SET state='running', attempts=j.attempts + 1,
                    lease_token=%s, lease_until=now() + interval '120 seconds'
                FROM picked, challenge_conversation c
                WHERE j.id=picked.id AND c.id=j.conversation_id
                RETURNING j.id, j.conversation_id, j.attempts, j.lease_token, c.creator_id, c.brand_name,
                          round(extract(epoch FROM (now() - j.available_at)) * 1000) AS queue_ms
                """,
                (lease,),
            )
            action = await cursor.fetchone()
            if action:
                history = await connection.execute(
                    """
                    SELECT id, role, text FROM (
                        SELECT m.role, m.text, m.id FROM challenge_message m
                        JOIN challenge_negotiation_job j ON j.id = m.job_id
                        WHERE m.conversation_id = %s ORDER BY m.id DESC LIMIT 6
                    ) recent ORDER BY id
                    """,
                    (action["conversation_id"],),
                )
                action["transcript"] = await history.fetchall()
                action["previous_deal"] = await self.latest_sheet(
                    connection, action["conversation_id"], exclude_job=action["id"]
                )
                action["reservations"] = await self.reservations(
                    connection,
                    action["creator_id"],
                    conversation_id=action["conversation_id"],
                )
                action["creator"] = await (
                    await connection.execute(
                        "SELECT id, profile, voice, policy_version FROM challenge_creator WHERE id=%s",
                        (action["creator_id"],),
                    )
                ).fetchone()
                action["close_proof"] = await self.agreements.proof(connection, action["id"])
                action["scope_request"] = await (
                    await connection.execute(
                        "SELECT source_offer_id, terms, displayed_total::text FROM challenge_scope_request WHERE job_id=%s",
                        (action["id"],),
                    )
                ).fetchone()
                if not action["previous_deal"]:
                    action["previous_deal"] = await self.agreements.amendment_seed(
                        connection,
                        action["conversation_id"],
                        action["creator"],
                    )
            return action

    async def latest_sheet(self, connection, conversation_id, *, exclude_job=None):
        result = await (
            await connection.execute(
                """
            SELECT payload FROM challenge_deal_sheet WHERE conversation_id=%s
              AND (%s::uuid IS NULL OR job_id<>%s::uuid) ORDER BY id DESC LIMIT 1
            """,
                (conversation_id, exclude_job, exclude_job),
            )
        ).fetchone()
        return result["payload"] if result else None

    async def reservations(self, connection, creator_id, *, conversation_id=None):
        excluded = None
        if conversation_id:
            context = await self.agreements.context(connection, conversation_id)
            if (
                context["parent_agreement_id"]
                and context["current_agreement_id"] == context["parent_agreement_id"]
            ):
                excluded = context["lineage_id"]
        cursor = await connection.execute(
            """
            SELECT category,brand,start_date::text,end_date::text
            FROM challenge_category_reservation WHERE creator_id=%s
            UNION ALL
            SELECT r.category,c.brand_name,r.start_date::text,r.end_date::text
            FROM challenge_agreement_reservation r JOIN challenge_agreement a ON a.id=r.agreement_id
            JOIN challenge_conversation c ON c.id=a.conversation_id
            WHERE r.creator_id=%s AND (%s::uuid IS NULL OR r.lineage_id<>%s::uuid)
            ORDER BY category,brand
            """,
            (creator_id, creator_id, excluded, excluded),
        )
        return await cursor.fetchall()

    async def write_sheet(self, connection, action, sheet, *, kind="result", policy_fingerprint=None):
        sheet = sheet | {"revision_id": str(action["id"]), "comparison": comparison_for_sheet(sheet)}
        if sheet.get("quote"):
            sheet = sheet | {"offer_id": str(action["id"])}
        await connection.execute(
            """
            INSERT INTO challenge_deal_sheet (conversation_id,job_id,kind,payload,policy_fingerprint) VALUES (%s,%s,%s,%s,%s)
            """,
            (action["conversation_id"], action["id"], kind, Jsonb(sheet), policy_fingerprint),
        )
        await self.record_frame(
            connection,
            action["conversation_id"],
            action["id"],
            "deal.updated",
            {
                key: value
                for key, value in sheet.items()
                if key
                not in {
                    "first_offer",
                    "baseline_frozen",
                    "pending_scope",
                    "original_deliverables",
                    "last_published_terms",
                }
            },
        )

    async def publish_negotiation(self, action, outcome, policy_fingerprint):
        async with self.connection() as connection:
            creator = await self.agreements.lock_creator(connection, action["creator_id"])
            if not await self.owns_lease(connection, action):
                return
            sheet, reply = outcome["sheet"], outcome["reply"]
            quote = sheet.get("quote")
            blocked = reasons = None
            if quote:
                reservations = await self.reservations(
                    connection, creator["id"], conversation_id=action["conversation_id"]
                )
                blocked, reasons = policy_result(
                    Terms.model_validate(quote["offer_terms"]),
                    creator["profile"] | {"reservations": reservations},
                    datetime.now(UTC).date(),
                    quote["total"],
                )
            if quote and (creator_fingerprint(creator) != policy_fingerprint or blocked or reasons):
                sheet = sheet | {"status": "clarifying", "tier": 1, "quote": None, "valid_until": None}
                reply = "The creator’s terms changed. We’ll need to review this proposal again."
            await self.write_sheet(
                connection, action, sheet, policy_fingerprint=creator_fingerprint(creator)
            )
            if reply:
                await self.finish_reply(connection, action, reply)
            else:
                await self.record_frame(
                    connection, action["conversation_id"], action["id"], "reply.done", {}
                )
                await connection.execute(
                    "UPDATE challenge_job SET state='done', lease_token=NULL, lease_until=NULL WHERE id=%s",
                    (action["id"],),
                )

    async def owns_lease(self, connection, action):
        await self.get_conversation(connection, action["conversation_id"], lock=True)
        cursor = await connection.execute(
            "SELECT 1 FROM challenge_job WHERE id=%s AND state='running' AND lease_token=%s FOR UPDATE",
            (action["id"], action["lease_token"]),
        )
        return await cursor.fetchone() is not None

    async def publish(self, action, reply):
        async with self.connection() as connection:
            if await self.owns_lease(connection, action):
                await self.finish_reply(connection, action, reply)

    async def finish_reply(self, connection, action, reply, *, kind="message"):
        await self.write_reply(connection, action, reply, kind=kind)
        await connection.execute(
            "UPDATE challenge_job SET state='done', lease_token=NULL, lease_until=NULL WHERE id=%s",
            (action["id"],),
        )

    async def write_reply(self, connection, action, reply, *, kind="message"):
        conversation_id, action_id = action["conversation_id"], action["id"]
        cursor = await connection.execute(
            """
            INSERT INTO challenge_message (conversation_id, job_id, role, text, kind)
            VALUES (%s, %s, 'agent', %s, %s) RETURNING id
            """,
            (conversation_id, action_id, reply, kind),
        )
        message_id = (await cursor.fetchone())["id"]
        for offset in range(0, len(reply), 32):
            await self.record_frame(
                connection,
                conversation_id,
                action_id,
                "reply.delta",
                {
                    "message_id": message_id,
                    "offset": offset,
                    "text": reply[offset : offset + 32],
                    "kind": kind,
                },
            )
        await self.record_frame(
            connection, conversation_id, action_id, "reply.done", {"message_id": message_id}
        )

    async def fail(self, action, *, terminal=False):
        action_id, conversation_id = action["id"], action["conversation_id"]
        async with self.connection() as connection:
            if not await self.owns_lease(connection, action):
                return
            exhausted = terminal or action["attempts"] >= 3
            await connection.execute(
                """
                UPDATE challenge_job SET state=%s, lease_token=NULL, lease_until=NULL,
                  available_at=now() + interval '2 seconds' * attempts WHERE id=%s
                """,
                ("failed" if exhausted else "queued", action_id),
            )
            if exhausted:
                await self.record_frame(connection, conversation_id, action_id, "failed", {})

    async def retry(self, conversation_id, action_id, key):
        scope = f"retry:{conversation_id}"
        payload = {"action_id": str(action_id)}
        async with self.connection() as connection:
            replay = await self.replay(connection, scope, key, payload)
            if replay:
                return replay
            await self.get_conversation(connection, conversation_id, lock=True)
            cursor = await connection.execute(
                "SELECT id, state FROM challenge_negotiation_job WHERE conversation_id=%s ORDER BY sequence DESC LIMIT 1",
                (conversation_id,),
            )
            job = await cursor.fetchone()
            if not job or job["id"] != action_id or job["state"] != "failed":
                raise Conflict("Only the latest failed reply can be retried.")
            await connection.execute(
                "UPDATE challenge_job SET state='queued', attempts=0, available_at=now() WHERE id=%s",
                (action_id,),
            )
            await connection.execute(
                "INSERT INTO challenge_idempotency VALUES (%s, %s, %s, %s)",
                (scope, key, Jsonb(payload), action_id),
            )
            await self.record_frame(connection, conversation_id, action_id, "thinking", {})
            return {"conversation_id": conversation_id, "action_id": action_id}

    async def record_frame(self, connection, conversation, action, kind, payload):
        await connection.execute(
            "INSERT INTO challenge_event (conversation_id, action_id, type, data) VALUES (%s, %s, %s, %s)",
            (conversation, action, kind, Jsonb(payload)),
        )
