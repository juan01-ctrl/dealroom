import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest


@pytest.mark.parametrize(("status", "terminal"), [(400, True), (429, False), (503, False)])
def test_worker_retries_transient_provider_errors_only(status, terminal):
    from app.challenge.workflow import process_one

    action = {"id": "test-action", "creator_id": "lucia", "brand_name": "Brand", "transcript": []}
    request = httpx.Request("POST", "http://provider.invalid/chat")
    error = httpx.HTTPStatusError("Provider error", request=request, response=httpx.Response(status))
    graph = SimpleNamespace(checkpointer=None, ainvoke=AsyncMock(side_effect=error))
    store = SimpleNamespace(claim=AsyncMock(return_value=action), fail=AsyncMock())

    assert asyncio.run(process_one(store, graph))
    store.fail.assert_awaited_once_with(action, terminal=terminal)


@pytest.mark.parametrize("provider", ["local", "claude"])
def test_adapters_supply_a_schema_and_return_the_same_typed_facts(provider):
    from app.challenge.models import model_interpreter

    facts = {"language": "es", "missing": ["date"]}

    def fake_provider(request):
        body = json.loads(request.content)
        assert "¿Les interesa un Reel?" in str(body["messages"])
        if provider == "local":
            assert request.url.path == "/api/chat"
            assert body["think"] is False
            assert body["format"]["properties"]["language"]["enum"] == ["en", "es"]
            assert "dedicated_offer" not in body["format"]["properties"]
            assert body["options"]["num_predict"] == 128
            return httpx.Response(200, json={"message": {"content": json.dumps(facts)}})
        assert request.url.path == "/v1/messages"
        assert request.headers["x-api-key"] == "synthetic"
        assert set(body).isdisjoint({"temperature", "top_p", "top_k"})
        assert body["thinking"] == {"type": "disabled"}
        assert body["output_config"]["format"]["type"] == "json_schema"
        schema = body["output_config"]["format"]["schema"]
        assert "dedicated_offer" not in schema["properties"]
        assert "maxItems" not in schema["properties"]["missing"]
        assert "minLength" not in schema["$defs"]["CategoryHint"]["properties"]["span"]
        assert schema["additionalProperties"] is False
        return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(facts)}]})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake_provider)) as client:
            interpret = model_interpreter(client, provider, "test-model", api_key="synthetic")
            result = await interpret(
                {
                    "transcript": [{"role": "brand", "text": "¿Les interesa un Reel?"}],
                    "creator_id": "lucia",
                }
            )
            assert result == facts

    asyncio.run(exercise())


@pytest.mark.parametrize("installed", [True, False])
def test_warmup_provisions_only_when_needed_and_bounds_generation(installed):
    from app.challenge.bootstrap import prepare_local_model

    requested = []
    evaluated_digest = "359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"

    def local_engine(request):
        requested.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(
                200, json={"models": [{"name": "qwen3:4b", "digest": evaluated_digest}]}
            )
        body = json.loads(request.content)
        assert body["model"] == "qwen3:4b"
        if request.url.path == "/api/show":
            return httpx.Response(200 if installed else 404, json={})
        if request.url.path == "/api/pull":
            assert body["stream"] is False
            return httpx.Response(200, json={"status": "success"})
        assert request.url.path == "/api/generate"
        assert request.extensions["timeout"]["read"] == 90
        assert request.extensions["timeout"]["connect"] == 5
        assert body["options"]["num_predict"] <= 8
        return httpx.Response(200, json={"done": True, "response": "OK"})

    with httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(local_engine)) as client:
        prepare_local_model(client, "qwen3:4b")

    assert requested == (
        ["/api/show", "/api/tags", "/api/generate"]
        if installed
        else ["/api/show", "/api/pull", "/api/tags", "/api/generate"]
    )


def test_default_warmup_rejects_unevaluated_weights():
    from app.challenge.bootstrap import prepare_local_model

    def local_engine(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={})
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen3:4b", "digest": "0" * 64}]})

    with (
        httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(local_engine)) as client,
        pytest.raises(RuntimeError, match="Qwen3 manifest digest"),
    ):
        prepare_local_model(client, "qwen3:4b")


def test_local_dedicated_brief_uses_the_same_bounded_qualification_schema():
    from app.challenge.models import model_interpreter

    latest = "One dedicated YouTube video in Spanish on 2027-04-15 for speakers. USD 8100, organic only."

    def provider(request):
        body = json.loads(request.content)
        messages = body["messages"]
        assert "dedicated_offer" not in body["format"]["properties"]
        assert body["options"]["num_predict"] == 128
        assert messages[-1] == {"role": "user", "content": latest}
        return httpx.Response(200, json={"message": {"content": '{"language":"en","missing":["date"]}'}})

    async def exercise():
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            interpret = model_interpreter(client, "local", "test-model")
            await interpret(
                {
                    "creator_id": "tomas",
                    "transcript": [
                        {"role": "brand", "text": "Earlier outreach for a different product"},
                        {"role": "agent", "text": "Can you send your terms?"},
                        {"role": "brand", "text": latest},
                    ],
                }
            )

    asyncio.run(exercise())
