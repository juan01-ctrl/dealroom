import asyncio
import json
import os
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg import OperationalError
from pydantic import BaseModel, ConfigDict, Field

from .approval_policy import DedicatedOffer
from .approvals import Conflict, Missing
from .creator_workspace import ActivityItem, InvalidSettings, SettingsUpdate, SettingsView
from .negotiation import ScopedOffer
from .outcomes import Comparison, OutcomeSummary
from .store import ChatStore
from .terms import Terms


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class NewChat(Input):
    creator_id: str = Field(min_length=1, max_length=32)
    brand_name: str = Field(min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=4000)


class NewMessage(Input):
    message: str = Field(min_length=1, max_length=4000)


class DecisionInput(Input):
    action: Literal["approve", "reject", "instruct"]
    revision: int = Field(gt=0, strict=True)
    instruction: str | None = Field(default=None, min_length=1, max_length=1000)


class PendingApproval(BaseModel):
    id: UUID
    revision: int
    conversation_id: UUID
    brand_name: str
    candidate: DedicatedOffer | ScopedOffer
    source: str
    reasons: list[str]
    created_at: datetime
    expires_at: datetime
    action: Literal["offer", "close"]
    guidance_prompt: str | None


class Creator(BaseModel):
    id: str
    name: str


class Action(BaseModel):
    conversation_id: UUID
    action_id: UUID


class Message(BaseModel):
    id: int
    role: str
    text: str
    kind: Literal["message", "holding", "activity"] = "message"


class OfferLine(BaseModel):
    code: str
    quantity: int
    amount: str


class QuoteView(BaseModel):
    currency: Literal["USD"]
    lines: list[OfferLine]
    content_subtotal: str
    list_subtotal: str
    bundle_discount_percentage: str
    paid_usage: str
    exclusivity: str
    total: str
    approval_adjustment: str | None = None
    brand_offer_adjustment: str | None = None
    offer_terms: Terms | None = None


class EvidenceView(BaseModel):
    message_id: int
    text: str


class BrandOfferView(BaseModel):
    first_amount: str | None
    latest_amount: str | None
    product_only: bool


class DealView(BaseModel):
    policy_stale: bool = False
    comparison: Comparison | None = None
    terms: Terms
    reply_language: Literal["es", "en"] | None = None
    brand: BrandOfferView
    evidence: dict[str, EvidenceView]
    stage: int = Field(ge=0, le=2)
    score: int = Field(ge=0, le=100)
    tier: int = Field(ge=0, le=3)
    status: Literal["quoted", "awaiting_review", "clarifying", "declined", "withdrawn", "filtered"]
    quote: QuoteView | None
    unresolved: list[str]
    defaults: list[str]
    valid_until: str | None
    offer_id: UUID | None
    revision_id: UUID | None = None
    scope_alternative: QuoteView | None = None


class InboxView(BaseModel):
    id: UUID
    brand_name: str
    state: str
    amount: str | None
    product_only: bool
    score: int


class AgreementView(BaseModel):
    comparison: Comparison | None = None
    id: UUID
    conversation_id: UUID
    lineage_id: UUID
    parent_agreement_id: UUID | None
    terms: Terms
    amount: str
    currency: Literal["USD"]
    created_at: datetime


class DealOutcome(AgreementView):
    brand_name: str


class OutcomesView(BaseModel):
    summary: OutcomeSummary
    deals: list[DealOutcome]


class ConfirmInput(Input):
    offer_id: UUID


class FirmOfferInput(Input):
    revision_id: UUID


class Snapshot(BaseModel):
    id: UUID
    creator_id: str
    brand_name: str
    messages: list[Message]
    last_event_id: int
    pending_action_id: UUID | None
    failed_action_id: UUID | None
    waiting_for_creator: bool = False
    approval_expires_at: datetime | None = None
    approval_expired: bool = False
    deal: DealView | None = None
    agreement: AgreementView | None = None
    parent_agreement: AgreementView | None = None
    current_agreement_id: UUID | None = None
    current_agreement_conversation_id: UUID | None = None
    active_amendment_conversation_id: UUID | None = None
    confirmable: bool = False
    firm_offer_available: bool = False


def create_app(store: ChatStore) -> FastAPI:
    app = FastAPI(title="Dealroom challenge")

    def error(status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content={"error": {"code": code, "message": message, "request_id": str(uuid4())}},
        )

    @app.exception_handler(Missing)
    async def missing(_request, _error):
        return error(404, "not_found", "Resource not found.")

    @app.exception_handler(Conflict)
    async def conflict(_request, problem):
        return error(409, "conflict", str(problem))

    @app.exception_handler(InvalidSettings)
    async def invalid_settings(_request, problem):
        return error(422, "invalid_settings", str(problem))

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, _error):
        return error(422, "invalid_request", "Check the submitted fields and try again.")

    @app.exception_handler(OperationalError)
    async def database_unavailable(_request, _error):
        return error(503, "unavailable", "The conversation store is temporarily unavailable.")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/ready")
    async def ready():
        await store.creators()
        return {"status": "ready", "provider": os.getenv("MODEL_PROVIDER", "local")}

    @app.get("/creators", response_model=list[Creator])
    async def creators():
        return await store.creators()

    @app.post("/conversations", status_code=202, response_model=Action)
    async def start(payload: NewChat, idempotency_key: str = Header(min_length=1, max_length=128)):
        return await store.start(
            payload.creator_id, payload.brand_name, payload.message, idempotency_key
        )

    @app.get(
        "/conversations/{conversation_id}", response_model=Snapshot, response_model_exclude_unset=True
    )
    async def snapshot(conversation_id: UUID):
        return await store.snapshot(conversation_id)

    @app.post("/conversations/{conversation_id}/messages", status_code=202, response_model=Action)
    async def message(
        conversation_id: UUID,
        payload: NewMessage,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return await store.add_message(conversation_id, payload.message, idempotency_key)

    @app.post(
        "/conversations/{conversation_id}/actions/{action_id}/retry",
        status_code=202,
        response_model=Action,
    )
    async def retry(
        conversation_id: UUID,
        action_id: UUID,
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return await store.retry(conversation_id, action_id, idempotency_key)

    @app.post("/conversations/{conversation_id}/confirm", status_code=202, response_model=Action)
    async def confirm(
        conversation_id: UUID,
        payload: ConfirmInput,
        x_dealroom_actor: str = Header(min_length=1, max_length=32),
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return await store.agreements.submit(
            conversation_id, payload.offer_id, "confirm", x_dealroom_actor, idempotency_key
        )

    @app.post(
        "/conversations/{conversation_id}/scope-alternative", status_code=202, response_model=Action
    )
    async def request_scope_alternative(
        conversation_id: UUID,
        payload: ConfirmInput,
        x_dealroom_actor: str = Header(min_length=1, max_length=32),
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return await store.request_scope_alternative(
            conversation_id, payload.offer_id, x_dealroom_actor, idempotency_key
        )

    @app.post("/conversations/{conversation_id}/firm-offer", status_code=202, response_model=Action)
    async def firm_offer(
        conversation_id: UUID,
        payload: FirmOfferInput,
        x_dealroom_actor: str = Header(min_length=1, max_length=32),
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        return await store.agreements.submit(
            conversation_id, payload.revision_id, "firm_offer", x_dealroom_actor, idempotency_key
        )

    @app.get("/creators/{creator_id}/inbox", response_model=list[InboxView])
    async def inbox(creator_id: str, filtered: bool = False):
        return await store.inbox(creator_id, filtered=filtered)

    @app.get("/creators/{creator_id}/settings", response_model=SettingsView)
    async def settings(creator_id: str, x_dealroom_actor: str = Header(min_length=1, max_length=32)):
        return await store.workspace.settings(creator_id, x_dealroom_actor)

    @app.put("/creators/{creator_id}/settings", response_model=SettingsView)
    async def save_settings(
        creator_id: str,
        payload: SettingsUpdate,
        x_dealroom_actor: str = Header(min_length=1, max_length=32),
    ):
        return await store.workspace.save(creator_id, x_dealroom_actor, payload)

    @app.get("/creators/{creator_id}/outcomes", response_model=OutcomesView)
    async def outcomes(creator_id: str, x_dealroom_actor: str = Header(min_length=1, max_length=32)):
        return await store.workspace.outcomes(creator_id, x_dealroom_actor)

    @app.get("/creators/{creator_id}/activity", response_model=list[ActivityItem])
    async def activity(creator_id: str, x_dealroom_actor: str = Header(min_length=1, max_length=32)):
        return await store.workspace.activity(creator_id, x_dealroom_actor)

    @app.get("/creators/{creator_id}/approvals", response_model=list[PendingApproval])
    async def approvals(creator_id: str, x_dealroom_actor: str = Header(min_length=1, max_length=32)):
        if creator_id != x_dealroom_actor:
            raise Missing
        return await store.approvals.pending(creator_id)

    @app.post(
        "/creators/{creator_id}/approvals/{approval_id}/decision", status_code=202, response_model=Action
    )
    async def decision(
        creator_id: str,
        approval_id: UUID,
        payload: DecisionInput,
        x_dealroom_actor: str = Header(min_length=1, max_length=32),
        idempotency_key: str = Header(min_length=1, max_length=128),
    ):
        if (payload.action == "instruct") != (payload.instruction is not None):
            return error(422, "invalid_request", "Provide guidance only when choosing Instruct.")
        return await store.approvals.decide(
            creator_id,
            approval_id,
            payload.revision,
            x_dealroom_actor,
            idempotency_key,
            payload.model_dump(),
        )

    @app.get("/conversations/{conversation_id}/events")
    async def events(
        request: Request,
        conversation_id: UUID,
        action_id: UUID | None = None,
        after: int = 0,
        last_event_id: int | None = Header(None),
    ):
        cursor = last_event_id if last_event_id is not None else after
        pending = await store.events(conversation_id, cursor)

        async def stream() -> AsyncIterator[str]:
            nonlocal cursor, pending
            idle = 0
            while not await request.is_disconnected():
                for event in pending:
                    cursor = event["id"]
                    yield f"id: {cursor}\ndata: {json.dumps(event, default=str)}\n\n"
                    if (
                        action_id
                        and str(event["action_id"]) == str(action_id)
                        and event["type"] in {"reply.done", "failed"}
                    ):
                        return
                idle = 0 if pending else idle + 1
                if idle == 40:
                    yield ": heartbeat\n\n"
                    idle = 0
                await asyncio.sleep(0.25)
                pending = await store.events(conversation_id, cursor)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


app = create_app(ChatStore(os.getenv("DATABASE_URL", "postgresql://localhost/challenge")))
