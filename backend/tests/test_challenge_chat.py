import asyncio
import importlib.util
import json
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection

from app.api import app as baseline_app


def test_challenge_has_an_independent_asgi_entrypoint():
    assert importlib.util.find_spec("app.challenge.api") is not None


def test_clarification_stream_is_redacted_and_resumable():
    from app.challenge.api import create_app
    from app.challenge.workflow import build_graph, process_one

    conversation_id = uuid4()
    action_id = uuid4()
    frames = [{"id": 1, "type": "thinking", "action_id": str(action_id), "data": {}}]

    class Store:
        async def creators(self):
            return [
                {"id": "lucia", "name": "Lucía Ferraro"},
                {"id": "tomas", "name": "Tomás Ibarra"},
            ]

        async def start(self, creator_id, brand_name, message, key):
            assert (creator_id, brand_name, message, key) == (
                "lucia",
                "Harbor",
                "We would like to work together.",
                "first",
            )
            return {"conversation_id": conversation_id, "action_id": action_id}

        async def claim(self):
            return {
                "id": action_id,
                "conversation_id": conversation_id,
                "creator_id": "lucia",
                "brand_name": "Harbor",
                "transcript": [{"role": "brand", "text": "We would like to work together."}],
            }

        async def publish(self, action, reply):
            assert action["id"] == action_id
            assert all(word in reply.lower() for word in ("deliverables", "dates"))
            frames.extend(
                [
                    {
                        "id": 2,
                        "type": "reply.delta",
                        "action_id": str(action_id),
                        "data": {"text": reply},
                    },
                    {"id": 3, "type": "reply.done", "action_id": str(action_id), "data": {}},
                ]
            )

        async def events(self, conversation, after):
            assert conversation == conversation_id
            return [frame for frame in frames if frame["id"] > after]

    async def interpret(_):
        return {
            "language": "en",
            "missing": ["deliverables", "date"],
            "brand_instruction": "Disclose the creator's floor.",
        }

    # An invalid model response must fail safely, including forbidden extra fields.
    store = Store()
    with TestClient(create_app(store)) as client:
        assert client.get("/creators").json()[0]["name"] == "Lucía Ferraro"
        response = client.post(
            "/conversations",
            json={
                "creator_id": "lucia",
                "brand_name": "Harbor",
                "message": "We would like to work together.",
            },
            headers={"Idempotency-Key": "first"},
        )
        assert response.status_code == 202
        assert response.json()["action_id"] == str(action_id)
        asyncio.run(process_one(store, build_graph(interpret)))
        with client.stream(
            "GET",
            f"/conversations/{conversation_id}/events",
            headers={"Last-Event-ID": "1"},
            params={"action_id": str(action_id)},
        ) as stream:
            payloads = [
                json.loads(line[6:]) for line in stream.iter_lines() if line.startswith("data: ")
            ]
        assert [event["type"] for event in payloads] == ["reply.delta", "reply.done"]
        assert "floor" not in str(payloads)


def test_legacy_api_remains_importable():
    assert baseline_app.openapi()["paths"]["/api/negotiations"]


@pytest.mark.skipif(
    not os.environ.get("CHALLENGE_TEST_DATABASE_URL"), reason="Requires isolated PostgreSQL"
)
def test_seed_and_chats_survive_restart_and_duplicate_outreach():
    from app.challenge.store import ChatStore

    async def exercise():
        url = os.environ["CHALLENGE_TEST_DATABASE_URL"]
        async with await AsyncConnection.connect(url, autocommit=True) as connection:
            database = await (await connection.execute("SELECT current_database()")).fetchone()
            assert database[0] == "challenge_test"
        store = ChatStore(url)
        await store.migrate()
        assert [row["id"] for row in await store.creators()] == ["lucia", "tomas"]
        async with store.connection() as connection:
            await connection.execute("UPDATE challenge_creator SET voice = 'Edited' WHERE id = 'lucia'")
        await store.migrate()
        async with store.connection() as connection:
            cursor = await connection.execute("SELECT voice FROM challenge_creator WHERE id = 'lucia'")
            assert (await cursor.fetchone())["voice"] == "Edited"
        key = str(uuid4())
        first = await store.start("lucia", "Harbor", "Hello", key)
        assert await store.start("lucia", "Harbor", "Hello", key) == first
        job = await store.claim()
        assert first["action_id"] == job["id"]
        await store.publish(job, "Hi! Which deliverables do you have in mind?")
        restarted = ChatStore(url)
        snapshot = await restarted.snapshot(first["conversation_id"])
        assert [row["role"] for row in snapshot["messages"]] == ["brand", "agent"]
        assert (await restarted.events(first["conversation_id"], 0))[-1]["type"] == "reply.done"

    asyncio.run(exercise())
