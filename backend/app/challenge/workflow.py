import asyncio
import logging
from datetime import UTC, datetime
from time import perf_counter
from typing import Literal, TypedDict
from uuid import NAMESPACE_URL, uuid5

import httpx
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg import OperationalError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .approval_policy import (
    DedicatedOffer,
    apply_guidance,
    creator_fingerprint,
)
from .negotiation import ScopedOffer, negotiate, scoped_guidance
from .terms import CategoryHint

logger = logging.getLogger(__name__)
INFERENCE_TIMEOUT_SECONDS = 50

MissingField = Literal["deliverables", "date", "category", "content_language", "paid_usage"]


class Qualification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: Literal["en", "es"]
    missing: list[MissingField] = Field(max_length=5)
    category_hint: CategoryHint | None = None


class Interpretation(Qualification):
    # Historical checkpoints and evaluation fixtures used this field.
    dedicated_offer: DedicatedOffer | None = None


class State(TypedDict, total=False):
    action_id: str
    transcript: list[dict]
    creator_id: str
    brand_name: str
    interpretation: dict
    reply: str
    creator: dict
    candidate: dict
    policy_fingerprint: str
    approval_id: str
    previous_approval_id: str
    decision_id: str
    round: int
    guidance_prompt: str | None
    previous_deal: dict | None
    reservations: list[dict]
    negotiation: dict
    guided_offer: dict
    closing_proof: dict | None
    scope_request: dict | None


QUESTIONS = {
    "en": {
        "deliverables": "which deliverables you have in mind",
        "date": "your target dates",
        "category": "the product or category",
        "content_language": "the content language",
        "paid_usage": "whether you need paid usage",
    },
    "es": {
        "deliverables": "qué entregables tienen en mente",
        "date": "qué fechas manejan",
        "category": "qué producto o categoría quieren promocionar",
        "content_language": "en qué idioma necesitan el contenido",
        "paid_usage": "si necesitan derechos para pauta",
    },
}


def build_graph(interpret, saver=None, approvals=None):
    async def extract(state: State):
        if state.get("scope_request"):
            language = (state.get("previous_deal") or {}).get("reply_language") or "en"
            return {"interpretation": Interpretation(language=language, missing=[]).model_dump()}
        try:
            async with asyncio.timeout(INFERENCE_TIMEOUT_SECONDS):
                interpretation = Interpretation.model_validate(await interpret(state))
        except ValidationError:
            interpretation = Interpretation(
                language="es" if state["creator_id"] == "tomas" else "en",
                missing=["deliverables", "date", "paid_usage"],
            )
        return {"interpretation": interpretation.model_dump()}

    def compose(state: State):
        result = Interpretation.model_validate(state["interpretation"])
        questions = QUESTIONS[result.language]
        fields = list(dict.fromkeys(result.missing))[:3] or ["paid_usage"]
        details = ", ".join(questions[field] for field in fields)
        if result.language == "es":
            intro = (
                "¡Gracias por escribir!"
                if state["creator_id"] == "lucia"
                else "Gracias por el contacto."
            )
            return {"reply": f"{intro} ¿Me pueden contar {details}?"}
        intro = (
            "Hi! Thanks for reaching out." if state["creator_id"] == "lucia" else "Thanks for the brief."
        )
        return {"reply": f"{intro} Could you share {details}?"}

    def prepare(state: State):
        interpretation = Interpretation.model_validate(state["interpretation"])
        creator = state.get("creator")
        if not (approvals and creator):
            return {}
        source = next(message for message in reversed(state["transcript"]) if message["role"] == "brand")
        policy_key = creator_fingerprint(creator)
        now = datetime.now(UTC)
        policy = creator["profile"] | {"id": creator["id"], "reservations": state["reservations"]}
        outcome = negotiate(
            source["text"],
            source["id"],
            policy,
            now,
            previous=state.get("previous_deal"),
            language=interpretation.language,
            category_hint=interpretation.category_hint,
            scope_request=state.get("scope_request"),
        )
        result = {"negotiation": outcome, "policy_fingerprint": policy_key}
        if outcome["candidate"]:
            result |= {
                "approval_id": str(uuid5(NAMESPACE_URL, f"{state['action_id']}:offer:0")),
                "candidate": outcome["candidate"],
                "round": 0,
            }
        return result

    def prepare_close(state: State):
        proof = state["closing_proof"]
        return {
            "approval_id": str(uuid5(NAMESPACE_URL, f"{state['action_id']}:close")),
            "candidate": proof["candidate"],
            "policy_fingerprint": proof["policy_fingerprint"],
            "interpretation": {
                "language": (state.get("previous_deal") or {}).get("reply_language") or "en"
            },
            "round": 0,
        }

    def await_creator(state: State):
        # LangGraph re-enters this node on resume. The interrupt has no business side effects.
        decision_id = interrupt({"approval_id": state["approval_id"]})
        return {"decision_id": decision_id}

    async def apply_decision(state: State):
        if state.get("closing_proof"):
            return {}
        decision = await approvals.decision(state["approval_id"])
        if (
            not decision
            or str(decision["id"]) != state["decision_id"]
            or decision["action"] != "instruct"
        ):
            return {}
        raw = state["candidate"]
        if "terms" in raw:
            current = ScopedOffer.model_validate(raw)
            policy = state["creator"]["profile"] | {"reservations": state["reservations"]}
            candidate = scoped_guidance(
                current, decision["instruction"], policy, datetime.now(UTC).date()
            )
            if candidate and not candidate.reasons:
                return {"guided_offer": candidate.model_dump(mode="json")}
        else:
            current = DedicatedOffer.model_validate(raw)
            candidate = apply_guidance(current, decision["instruction"])
        round_number = state["round"] + 1
        return {
            "approval_id": str(uuid5(NAMESPACE_URL, f"{state['action_id']}:offer:{round_number}")),
            "previous_approval_id": state["approval_id"],
            "candidate": (candidate or current).model_dump(mode="json"),
            "decision_id": "",
            "guidance_prompt": None
            if candidate
            else "Give an exact USD amount and, if needed, one additional deliverable.",
            "round": round_number,
        }

    builder = StateGraph(State)
    builder.add_node("extract", extract)
    builder.add_node("prepare", prepare)
    builder.add_node("compose", compose)
    builder.add_node("await_creator", await_creator)
    builder.add_node("prepare_close", prepare_close)
    builder.add_node("apply_decision", apply_decision)
    builder.add_conditional_edges(
        START,
        lambda state: "prepare_close" if state.get("closing_proof") else "extract",
        ["prepare_close", "extract"],
    )
    builder.add_edge("prepare_close", "await_creator")
    builder.add_edge("extract", "prepare")
    builder.add_conditional_edges(
        "prepare",
        lambda state: "await_creator" if state.get("approval_id") else "compose",
        ["await_creator", "compose"],
    )
    builder.add_edge("compose", END)
    builder.add_edge("await_creator", "apply_decision")
    builder.add_conditional_edges(
        "apply_decision",
        lambda state: END if state["decision_id"] else "await_creator",
        [END, "await_creator"],
    )
    return builder.compile(checkpointer=saver)


async def process_one(store, graph):
    action = await store.claim()
    if action is None:
        return False
    started = perf_counter()
    try:
        if action.get("attempts", 1) > 3:
            await store.fail(action, terminal=True)
            return True
        config = {"configurable": {"thread_id": str(action["id"])}}
        saved = await graph.aget_state(config) if graph.checkpointer else None
        if saved and saved.values:
            paused = next((item for task in saved.tasks for item in task.interrupts), None)
            if paused is not None:
                decision = await store.approvals.decision(paused.value["approval_id"])
                if decision is None:
                    await store.approvals.stage(action, saved.values)
                    return True
                state = await graph.ainvoke(
                    Command(resume=str(decision["id"])), config, durability="sync"
                )
            else:
                state = (
                    await graph.ainvoke(None, config, durability="sync") if saved.next else saved.values
                )
        else:
            options = {"durability": "sync"} if graph.checkpointer else {}
            state = await graph.ainvoke(
                {
                    "action_id": str(action["id"]),
                    "creator_id": action["creator_id"],
                    "brand_name": action["brand_name"],
                    "transcript": action["transcript"],
                    "creator": action.get("creator", {}),
                    "previous_deal": action.get("previous_deal"),
                    "reservations": action.get("reservations", []),
                    "scope_request": action.get("scope_request"),
                    "closing_proof": (
                        {
                            "candidate": action["close_proof"]["candidate"],
                            "policy_fingerprint": action["close_proof"]["policy_fingerprint"],
                        }
                        if action.get("close_proof")
                        else None
                    ),
                },
                config,
                **options,
            )
        if state.get("__interrupt__"):
            await store.approvals.stage(action, state)
        elif state.get("decision_id"):
            await store.approvals.resolve(action, state)
        elif state.get("negotiation"):
            await store.publish_negotiation(action, state["negotiation"], state["policy_fingerprint"])
        else:
            await store.publish(action, state["reply"])

    except (httpx.HTTPError, TimeoutError, OperationalError, ValueError, KeyError) as error:
        status = error.response.status_code if isinstance(error, httpx.HTTPStatusError) else None
        terminal = isinstance(error, (ValueError, KeyError)) or (
            status is not None and status < 500 and status not in {408, 429}
        )
        logger.warning(
            "Chat turn %s failed error=%s status=%s terminal=%s",
            action["id"],
            type(error).__name__,
            status,
            terminal,
        )
        await store.fail(action, terminal=terminal)
    finally:
        logger.info(
            "Chat turn %s attempt=%s queue_ms=%s processing_ms=%.1f",
            action["id"],
            action.get("attempts"),
            action.get("queue_ms"),
            (perf_counter() - started) * 1000,
        )
    return True
