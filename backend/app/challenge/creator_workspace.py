from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agreements import agreement_view
from .approval_policy import creator_fingerprint
from .approvals import Conflict, Missing
from .negotiation import compute_quote, negotiate
from .outcomes import summarize
from .terms import CATEGORIES, DELIVERABLES, MAX_BRAND_AMOUNT, MAX_PACKAGE_UNITS, MAX_RIGHTS_DAYS, Terms

# The agreement amount has ten USD digits and two fractional digits in PostgreSQL.
MAX_AGREEMENT_AMOUNT = Decimal("9999999999.99")
Money = Annotated[str, Field(pattern=r"^[0-9]{1,8}(?:\.[0-9]{1,2})?$")]
CATEGORY_CODES = sorted({*CATEGORIES, "betting"})
APPROVAL_CODES = (
    "youtube_dedicated_video",
    "dietary_supplement",
    "product_only",
    "short_lead_time",
    "english_content",
)


class Setting(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Voice(Setting):
    tone: Literal["warm", "direct"]
    length: Literal["concise", "standard"]
    emoji: bool
    note: str = Field(default="", max_length=200)


class RightsPolicy(Setting):
    percentage: int = Field(ge=0, le=100, strict=True)
    maximum_days: int = Field(ge=0, le=MAX_RIGHTS_DAYS, strict=True)


class BundlePolicy(Setting):
    minimum_units: int = Field(ge=2, le=MAX_PACKAGE_UNITS, strict=True)
    maximum_discount_percentage: int = Field(ge=0, le=100, strict=True)


class Settings(Setting):
    rates: dict[str, tuple[Money, Money]]
    paid_usage: RightsPolicy
    exclusivity: RightsPolicy
    bundle: BundlePolicy | None
    maximum_net_days: int = Field(ge=0, le=365, strict=True)
    content_languages: list[Literal["en", "es"]] = Field(min_length=1, max_length=2)
    blocked_categories: list[str] = Field(max_length=len(CATEGORY_CODES))
    needs_approval: list[str] = Field(max_length=len(APPROVAL_CODES))
    minimum_lead_days: int = Field(ge=0, le=365, strict=True)
    voice: Voice

    @model_validator(mode="after")
    def policy_checks(self):
        if not self.rates or not set(self.rates) <= DELIVERABLES.keys():
            raise ValueError("Select supported deliverables.")
        for code, (listed, floor) in self.rates.items():
            if Decimal(listed) <= 0 or Decimal(floor) > Decimal(listed):
                raise ValueError(
                    "Each active deliverable needs a positive list price at or above its floor."
                )
            self.rates[code] = (f"{Decimal(listed):.2f}", f"{Decimal(floor):.2f}")
        for values, allowed in (
            (self.content_languages, ("en", "es")),
            (self.blocked_categories, CATEGORY_CODES),
            (self.needs_approval, APPROVAL_CODES),
        ):
            if len(values) != len(set(values)) or not set(values) <= set(allowed):
                raise ValueError("Use distinct supported policy values.")
        if (
            "dietary_supplements" in self.blocked_categories
            and "dietary_supplement" in self.needs_approval
        ):
            raise ValueError("A blocked category cannot also require approval.")
        highest_rate = max(self.rates, key=lambda code: Decimal(self.rates[code][0]))
        maximum_scope = Terms(
            deliverables=[{"code": highest_rate, "quantity": MAX_PACKAGE_UNITS}],
            paid_usage_days=MAX_RIGHTS_DAYS,
            exclusivity_days=MAX_RIGHTS_DAYS,
        )
        policy = self.model_dump(mode="json")
        policy["bundle"] = None
        total = Decimal(compute_quote(maximum_scope, policy, stage=0)["total"])
        if total + MAX_BRAND_AMOUNT > MAX_AGREEMENT_AMOUNT:
            raise ValueError("These rates and surcharges can exceed the supported quote amount.")
        return self


class SettingsUpdate(Setting):
    version: int = Field(ge=1, strict=True)
    settings: Settings


class SettingsView(BaseModel):
    creator_id: str
    version: int
    settings: Settings
    blocked_category_options: list[str] = Field(default_factory=lambda: CATEGORY_CODES.copy())
    approval_options: list[str] = Field(
        default_factory=lambda: [
            "youtube_dedicated_video",
            "dietary_supplement",
        ]
    )


class ActivityItem(BaseModel):
    id: int
    type: Literal["filtered", "countered", "escalated", "closed"]
    conversation_id: str
    brand_name: str
    created_at: datetime | None


class InvalidSettings(Exception):
    pass


def default_voice(creator_id):
    return {
        "tone": "warm" if creator_id == "lucia" else "direct",
        "length": "standard",
        "emoji": False,
        "note": "",
    }


def settings_from_creator(creator):
    profile = creator["profile"]
    return Settings(
        **{
            name: profile[name]
            for name in (
                "rates",
                "paid_usage",
                "exclusivity",
                "maximum_net_days",
                "content_languages",
                "blocked_categories",
                "needs_approval",
            )
        },
        bundle=profile.get("bundle"),
        minimum_lead_days=profile.get("minimum_lead_days", 0),
        voice=profile.get("voice_settings", default_voice(creator["id"])),
    )


class CreatorWorkspace:
    def __init__(self, chats):
        self.chats = chats

    async def require(self, connection, creator_id, actor):
        if creator_id != actor:
            raise Missing
        cursor = await connection.execute(
            "SELECT id,profile,voice,policy_version FROM challenge_creator WHERE id=%s", (creator_id,)
        )
        row = await cursor.fetchone()
        if not row:
            raise Missing
        return row

    async def settings(self, creator_id, actor):
        async with self.chats.connection() as connection:
            creator = await self.require(connection, creator_id, actor)
            return SettingsView(
                creator_id=creator_id,
                version=creator["policy_version"],
                settings=settings_from_creator(creator),
            )

    async def save(self, creator_id, actor, payload):
        async with self.chats.connection() as connection:
            await self.require(connection, creator_id, actor)
            creator = await self.chats.agreements.lock_creator(connection, creator_id)
            if creator["policy_version"] != payload.version:
                raise Conflict("These settings changed. Reload the saved version before editing.")
            if set(payload.settings.rates) != set(creator["profile"]["rates"]):
                raise InvalidSettings("Edit the rates for this creator’s existing deliverables.")
            version = creator["policy_version"] + 1
            serialized = payload.settings.model_dump(mode="json")
            profile = (
                creator["profile"]
                | {key: value for key, value in serialized.items() if key != "voice"}
                | {"voice_settings": serialized["voice"]}
            )
            await connection.execute(
                "INSERT INTO challenge_creator_policy_version (creator_id,version,settings) VALUES (%s,%s,%s)",
                (creator_id, version, Jsonb(serialized)),
            )
            await connection.execute(
                "UPDATE challenge_creator SET profile=%s,policy_version=%s WHERE id=%s",
                (Jsonb(profile), version, creator_id),
            )
            return SettingsView(creator_id=creator_id, version=version, settings=payload.settings)

    async def record_initial(self, connection, creator):
        await connection.execute(
            """
            INSERT INTO challenge_creator_policy_version (creator_id,version,settings)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING
            """,
            (
                creator["id"],
                creator["policy_version"],
                Jsonb(settings_from_creator(creator).model_dump(mode="json")),
            ),
        )

    async def outcomes(self, creator_id, actor):
        async with self.chats.connection() as connection:
            await self.require(connection, creator_id, actor)
            rows = await connection.execute(
                """
                SELECT a.*, c.brand_name FROM challenge_agreement_head h
                JOIN challenge_agreement a ON a.id=h.agreement_id
                JOIN challenge_conversation c ON c.id=a.conversation_id
                WHERE a.creator_id=%s ORDER BY a.created_at DESC,a.id DESC
                """,
                (creator_id,),
            )
            deals = [
                agreement_view(row) | {"brand_name": row["brand_name"]} for row in await rows.fetchall()
            ]
            return {"deals": deals, "summary": summarize([deal["comparison"] for deal in deals])}

    async def activity(self, creator_id, actor):
        async with self.chats.connection() as connection:
            await self.require(connection, creator_id, actor)
            rows = await connection.execute(
                """
                SELECT e.id, e.conversation_id::text, c.brand_name, e.created_at,
                  CASE e.type WHEN 'agreement.closed' THEN 'closed'
                    WHEN 'approval.waiting' THEN 'escalated'
                    ELSE CASE e.data->>'status' WHEN 'quoted' THEN 'countered' ELSE 'filtered' END END AS type
                FROM challenge_event e JOIN challenge_conversation c ON c.id=e.conversation_id
                WHERE c.creator_id=%s AND (e.type IN ('agreement.closed','approval.waiting') OR
                  (e.type='deal.updated' AND (e.data->>'status' = 'filtered' OR (
                    e.data->>'status' = 'quoted' AND e.data->'brand'->>'latest_amount' IS NOT NULL
                    AND e.data->'quote'->>'total' <> e.data->'brand'->>'latest_amount'
                  ))))
                ORDER BY e.id DESC LIMIT 30
                """,
                (creator_id,),
            )
            return await rows.fetchall()

    async def seed_examples(self, connection):
        now = datetime.now(UTC)
        date = (now.date() + timedelta(days=45)).isoformat()
        examples = (
            (
                "lucia",
                "Sample · Trail Supply",
                f"Fitness apparel brand. One Instagram Reel in Spanish on {date}, organic only, no exclusivity, net 30. Our budget is USD 800.",
            ),
            ("lucia", "Sample · New outreach", "Hi, we'd like to work on something together."),
            ("tomas", "Sample · Filtered", "Click here to claim your marketing prize."),
        )
        for creator_id, brand, source in examples:
            conversation = uuid5(NAMESPACE_URL, f"dealroom-demo:{brand}")
            cursor = await connection.execute(
                """
                INSERT INTO challenge_conversation (id,creator_id,brand_name)
                VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id
                """,
                (conversation, creator_id, brand),
            )
            if not await cursor.fetchone():
                continue
            creator = await self.require(connection, creator_id, creator_id)
            result = await self.chats.enqueue(
                connection, conversation, "demonstration", brand, {"message": source}
            )
            action = {"id": result["action_id"], "conversation_id": conversation}
            message = await (
                await connection.execute(
                    "SELECT id FROM challenge_message WHERE job_id=%s AND role='brand'", (action["id"],)
                )
            ).fetchone()
            outcome = negotiate(source, message["id"], creator["profile"] | {"id": creator_id}, now)
            await self.chats.write_sheet(
                connection, action, outcome["sheet"], policy_fingerprint=creator_fingerprint(creator)
            )
            if outcome["reply"]:
                await self.chats.finish_reply(connection, action, outcome["reply"])
            else:
                await connection.execute(
                    "UPDATE challenge_job SET state='done' WHERE id=%s", (action["id"],)
                )
