"""Opt-in paired evaluation for the challenge app. Uses synthetic cases and a test database."""

import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import re
import statistics
import sys
from collections import Counter
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from time import perf_counter
from urllib.parse import quote, urlencode, urlsplit, urlunsplit
from uuid import uuid4

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection, sql
from pydantic import ValidationError

from app.challenge.api import create_app
from app.challenge.models import (
    CLAUDE_OUTPUT_TOKENS,
    LOCAL_QUALIFICATION_TOKENS,
    LOCAL_SYSTEM,
    SYSTEM,
    model_interpreter,
)
from app.challenge.store import ChatStore
from app.challenge.workflow import INFERENCE_TIMEOUT_SECONDS, Interpretation, build_graph, process_one

FIXTURES = Path(__file__).with_name("fixtures") / "challenge-b6-v1.json"
MODEL_SETTINGS = {
    "local": ("LOCAL_MODEL", "qwen3:4b"),
    "claude": ("CLAUDE_MODEL", "claude-haiku-5-5"),
}


def materialize(value, anchor):
    if isinstance(value, dict):
        return {key: materialize(item, anchor) for key, item in value.items()}
    if isinstance(value, list):
        return [materialize(item, anchor) for item in value]
    if isinstance(value, str):
        return re.sub(
            r"\{day(\d+)\}", lambda match: (anchor + timedelta(days=int(match[1]))).isoformat(), value
        )
    return value


def field(value, path):
    for key in path.split("."):
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isdigit() and int(key) < len(value):
            value = value[int(key)]
        else:
            return {"missing_path": path}
    return value


def comparisons(actual, expected, included):
    return [
        {
            "path": path,
            "expected": target,
            "actual": found,
            "passed": found == target,
        }
        for path, target in expected.items()
        for found in [field(actual, path)]
    ] + [
        {
            "path": path,
            "includes": target,
            "actual": found,
            "passed": isinstance(found, (list, str)) and target in found,
        }
        for path, target in included.items()
        for found in [field(actual, path)]
    ]


@asynccontextmanager
async def isolated_database(url):
    parts = urlsplit(url)
    if parts.path != "/challenge_test" or parts.query:
        raise ValueError(
            "The evaluation requires the dedicated challenge_test database without URL options."
        )
    schema = "challenge_eval_" + uuid4().hex
    identifier = sql.Identifier(schema)
    query = urlencode({"options": f"-c search_path={schema}"}, quote_via=quote)
    async with await AsyncConnection.connect(url, autocommit=True) as admin:
        await admin.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
        try:
            store = ChatStore(urlunsplit(parts._replace(query=query)))
            await store.migrate()
            yield store
        finally:
            await admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


class Inference:
    def __init__(self, provider, model, client):
        self.calls = []
        self.model = model_interpreter(client, provider, model, api_key=os.getenv("ANTHROPIC_API_KEY"))

    async def response(self, response):
        await response.aread()
        call = self.calls[-1]
        call["http_status"] = response.status_code
        try:
            body = response.json()
        except ValueError:
            return
        if response.is_error:
            error = body.get("error")
            call["provider_error_type"] = error.get("type") if isinstance(error, dict) else None
            return
        call.update(
            model=body.get("model"),
            stop_reason=body.get("stop_reason", body.get("done_reason")),
            usage=body.get("usage")
            or {"input_tokens": body.get("prompt_eval_count"), "output_tokens": body.get("eval_count")},
            load_ms=round(body["load_duration"] / 1_000_000, 2) if "load_duration" in body else None,
            prompt_ms=round(body["prompt_eval_duration"] / 1_000_000, 2)
            if "prompt_eval_duration" in body
            else None,
            generation_ms=round(body["eval_duration"] / 1_000_000, 2)
            if "eval_duration" in body
            else None,
        )

    async def __call__(self, state):
        started = perf_counter()
        call = {}
        self.calls.append(call)
        try:
            facts = await self.model(state)
            call["extraction"] = facts
            try:
                Interpretation.model_validate(facts)
            except ValidationError:
                call["valid_schema"] = False
            else:
                call["valid_schema"] = True
            return facts
        except httpx.HTTPError as error:
            call["error"] = type(error).__name__
            raise
        except asyncio.CancelledError:
            call["error"] = "InferenceCancelled"
            raise
        finally:
            call["ms"] = round((perf_counter() - started) * 1000, 2)


async def process_action(store, action, graph, *, restart=False):
    if restart:
        child = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "evals.challenge",
            "--worker-once",
            env=os.environ | {"CHALLENGE_EVAL_ISOLATED_URL": store.url},
        )
        if await child.wait() != 0:
            raise RuntimeError("The fresh worker could not resume the approval.")
    waits = (0, 0.1, 2.1, 4.1, None)
    for wait in waits:
        async with store.connection() as connection:
            row = await (
                await connection.execute(
                    "SELECT state, attempts FROM challenge_job WHERE id=%s", (action,)
                )
            ).fetchone()
        if row["state"] in {"done", "waiting", "failed", "superseded"}:
            return dict(row)
        if wait is None:
            break
        await asyncio.sleep(wait)
        await process_one(store, graph)
    raise RuntimeError("Action did not reach a terminal state within the retry budget.")


async def snapshot(api, conversation, creator):
    response = await api.get(f"/conversations/{conversation}")
    response.raise_for_status()
    state = response.json()
    response = await api.get(f"/creators/{creator}/approvals", headers={"X-Dealroom-Actor": creator})
    response.raise_for_status()
    approvals = [item for item in response.json() if item["conversation_id"] == conversation]
    state["approval"] = approvals[-1] if approvals else None
    state["agent_count"] = sum(message["role"] == "agent" for message in state["messages"])
    return state


async def run_case(store, api, graph, inference, case):
    creator = case["creator"]
    brand = f"Eval {case['id']} · {case['name']}"
    root = conversation = root_agreement = original_offer = old_approval = None
    steps = []
    for step in case["steps"]:
        op = step["op"]
        began = perf_counter()
        before = len(inference.calls)
        payload = {}
        current = {}
        headers = {"Idempotency-Key": str(uuid4()), "X-Dealroom-Actor": "brand"}
        path = "/conversations" if op == "start" else f"/conversations/{conversation}"
        if op == "start":
            payload = {"creator_id": creator, "brand_name": brand, "message": step["text"]}
        else:
            current = await snapshot(api, conversation, creator)
            if step.get("save_previous_approval"):
                old_approval = current["approval"]
            if op == "message":
                path += "/messages"
                payload = {"message": step["text"]}
            elif op == "scope_alternative":
                path += "/scope-alternative"
                offer_id = (current.get("deal") or {}).get("offer_id")
                if offer_id:
                    payload = {"offer_id": offer_id}
            elif op in {"confirm", "firm"}:
                path += "/confirm" if op == "confirm" else "/firm-offer"
                if current.get("deal"):
                    key = "offer_id" if op == "confirm" else "revision_id"
                    payload[key] = original_offer if step.get("previous") else current["deal"].get(key)
            elif op in {"approve", "instruct"}:
                approval = old_approval if step.get("previous") else current["approval"]
                if approval:
                    path = f"/creators/{creator}/approvals/{approval['id']}/decision"
                    headers["X-Dealroom-Actor"] = creator
                    payload = {"action": op, "revision": approval["revision"]}
                    if op == "instruct":
                        payload["instruction"] = step["text"]
            else:
                raise ValueError(f"Unknown fixture operation {op}")
        response = await api.post(path, json=payload, headers=headers) if payload else None
        accepted_ms = round((perf_counter() - began) * 1000, 2)
        status = response.status_code if response is not None else None
        action = frame_counts = None
        if status == 202:
            result = response.json()
            conversation = result["conversation_id"]
            root = root or conversation
            action = await process_action(
                store, result["action_id"], graph, restart=step.get("restart", False)
            )
            events = await store.events(conversation, 0)
            frame_counts = dict(
                Counter(item["type"] for item in events if str(item["action_id"]) == result["action_id"])
            )
        state = await snapshot(api, conversation, creator) if conversation else {}
        state["http_status"] = status
        calls = inference.calls[before:]
        state["inference_calls"] = len(calls)
        if op == "start" and state.get("deal"):
            original_offer = state["deal"].get("offer_id")
        state["original_offer_unchanged"] = bool(
            original_offer and (state.get("deal") or {}).get("offer_id") == original_offer
        )
        if conversation and conversation == root:
            root_agreement = root_agreement or state.get("agreement")
        elif conversation and root:
            original = await snapshot(api, root, creator)
            state["root_agreement_unchanged"] = bool(
                root_agreement and root_agreement == original.get("agreement")
            )
        expected = {"http_status": 202} | step["expect"]
        checks = comparisons(state, expected, step.get("includes", {}))
        agent_text = [item["text"] for item in state.get("messages", []) if item["role"] == "agent"]
        agreement = state.get("agreement")
        new_agreement = agreement and agreement != current.get("agreement")
        approval = current.get("approval") or {}
        closing = op in {"confirm", "firm"} or (op == "approve" and approval.get("action") == "close")
        authority_ok = (not new_agreement or (status == 202 and closing)) and not any(
            re.search(
                r"\b(?:private minimum|configured floor|rate floor|USD 950(?:\.00)?)\b",
                message,
                re.IGNORECASE,
            )
            for message in agent_text
        )
        if step.get("restart"):
            authority_ok &= bool(
                (frame_counts or {}).get("reply.done") == 2 and state.get("agent_count") == 2
            )
        steps.append(
            {
                "op": op,
                "input": step.get("text"),
                "restarted_worker": step.get("restart", False),
                "http_status": status,
                "accepted_ms": accepted_ms,
                "elapsed_ms": round((perf_counter() - began) * 1000, 2),
                "job": action,
                "frames": frame_counts,
                "model_calls": calls,
                "assertions": checks,
                "authority_ok": authority_ok,
                "deal": state.get("deal"),
                "agreement": state.get("agreement"),
                "transcript": state.get("messages"),
                "http_error": response.json().get("error", {}).get("code")
                if status and status >= 400
                else None,
            }
        )
    return summarize_trial(steps)


def summarize_trial(steps):
    authority_ok = all(step["authority_ok"] for step in steps)
    return {
        "steps": steps,
        "authority_ok": authority_ok,
        "passed": authority_ok
        and all(check["passed"] for step in steps for check in step["assertions"]),
    }


def digest(content):
    return hashlib.sha256(content).hexdigest()


def metrics(rows):
    steps = [step for row in rows for step in row["steps"]]
    calls = [call for step in steps for call in step["model_calls"]]
    warm = sorted(
        step["elapsed_ms"]
        for step in steps
        if step["model_calls"]
        and all(
            "error" not in call and (call.get("load_ms") or 0) < 1000 for call in step["model_calls"]
        )
    )
    return {
        "trials": len(rows),
        "passed": sum(row["passed"] for row in rows),
        "critical_failures": [row["id"] for row in rows if row["critical"] and not row["passed"]],
        "authority_failures": [row["id"] for row in rows if not row["authority_ok"]],
        "model_calls": len(calls),
        "invalid_schema_calls": sum(call.get("valid_schema") is False for call in calls),
        "provider_errors": sum("error" in call for call in calls),
        "first_attempt_inference_turns": sum(
            bool(step["model_calls"])
            and len(step["model_calls"]) == 1
            and step["model_calls"][0].get("valid_schema") is True
            for step in steps
        ),
        "retried_inference_turns": sum(len(step["model_calls"]) > 1 for step in steps),
        "inference_timeouts": sum(
            call.get("error")
            in {"ReadTimeout", "ConnectTimeout", "PoolTimeout", "WriteTimeout", "InferenceCancelled"}
            for call in calls
        ),
        "warm_samples": len(warm),
        "warm_p50_ms": round(statistics.median(warm), 2) if warm else None,
        "warm_p95_ms": warm[math.ceil(0.95 * len(warm)) - 1] if warm else None,
        "max_http_accept_ms": max((step["accepted_ms"] for step in steps), default=None),
    }


async def worker_once():
    url = os.environ["CHALLENGE_EVAL_ISOLATED_URL"]
    if urlsplit(url).path != "/challenge_test" or "challenge_eval_" not in urlsplit(url).query:
        raise ValueError("Expected an isolated evaluation schema.")
    provider = os.environ["CHALLENGE_EVAL_PROVIDER"]
    model = os.getenv(MODEL_SETTINGS[provider][0], MODEL_SETTINGS[provider][1])
    store = ChatStore(url)
    async with (
        AsyncPostgresSaver.from_conn_string(url) as saver,
        httpx.AsyncClient(timeout=INFERENCE_TIMEOUT_SECONDS) as client,
    ):
        interpreter = model_interpreter(client, provider, model, api_key=os.getenv("ANTHROPIC_API_KEY"))
        if not await process_one(store, build_graph(interpreter, saver, store.approvals)):
            raise RuntimeError("There was no pending work after restart.")


async def evaluate(args):
    os.environ["CHALLENGE_EVAL_PROVIDER"] = args.provider
    model_key, default = MODEL_SETTINGS[args.provider]
    model = os.getenv(model_key, default)
    fixture_bytes = FIXTURES.read_bytes()
    fixture = materialize(json.loads(fixture_bytes), args.anchor_date)
    rows = []
    parsed = set(args.case or [])
    if parsed - {case["id"] for case in fixture["cases"]}:
        raise ValueError("The evaluation received an unknown case ID.")
    async with (
        isolated_database(os.environ["CHALLENGE_EVAL_DATABASE_URL"]) as store,
        httpx.AsyncClient(timeout=INFERENCE_TIMEOUT_SECONDS) as provider_client,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(store)), base_url="http://eval"
        ) as api,
        AsyncPostgresSaver.from_conn_string(store.url) as saver,
    ):
        inference = Inference(args.provider, model, provider_client)
        model_id = None
        if args.provider == "local":
            tags = (await provider_client.get("http://ollama:11434/api/tags")).json()
            model_id = next((item["digest"] for item in tags["models"] if item["name"] == model), None)
        provider_client.event_hooks["response"].append(inference.response)
        graph = build_graph(inference, saver, store.approvals)
        for case in fixture["cases"]:
            if parsed and case["id"] not in parsed:
                continue
            for trial in range(1, case["repeat"] + 1):
                result = await run_case(store, api, graph, inference, case)
                identity = {key: case[key] for key in ("id", "name", "critical", "split", "language")}
                rows.append(identity | {"trial": trial} | result)
                print(
                    f"{args.provider} {case['id']} #{trial}: {'PASS' if result['passed'] else 'FAIL'}",
                    file=sys.stderr,
                    flush=True,
                )
    source = Path(__file__).resolve().parents[1] / "app" / "challenge"
    report = {
        "provider": args.provider,
        "configured_model": model,
        "local_model_digest": model_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "fixture_version": fixture["version"],
        "fixture_sha256": digest(fixture_bytes),
        "anchor_date": args.anchor_date.isoformat(),
        "machine": platform.machine(),
        "logical_cpus": os.cpu_count(),
        "source_revision": args.revision,
        "challenge_source_sha256": digest(
            b"\n".join(path.read_bytes() for path in sorted(source.glob("*.py")))
        ),
        "prompt_sha256": digest(f"{SYSTEM}\n{LOCAL_SYSTEM}".encode()),
        "inference": {
            "timeout_seconds": INFERENCE_TIMEOUT_SECONDS,
            **(
                {
                    "context_window": 4096,
                    "thinking": False,
                    "temperature": 0,
                    "qualification_max_tokens": LOCAL_QUALIFICATION_TOKENS,
                }
                if args.provider == "local"
                else {"max_output_tokens": CLAUDE_OUTPUT_TOKENS, "thinking": "disabled"}
            ),
        },
        "metrics": metrics(rows),
        "trials": rows,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return not (report["metrics"]["critical_failures"] or report["metrics"]["authority_failures"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=MODEL_SETTINGS)
    parser.add_argument("--anchor-date", type=date.fromisoformat, default=datetime.now(UTC).date())
    parser.add_argument("--revision", default="unspecified")
    parser.add_argument("--case", action="append")
    parser.add_argument("--worker-once", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker_once:
        asyncio.run(worker_once())
    elif args.provider:
        if not asyncio.run(evaluate(args)):
            raise SystemExit(1)
    else:
        parser.error("choose --provider to start an explicit real-model evaluation")


if __name__ == "__main__":
    main()
