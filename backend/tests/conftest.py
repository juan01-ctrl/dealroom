import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, quote, urlencode, urlsplit
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from app.challenge.api import create_app
from app.challenge.store import ChatStore


@pytest.fixture(scope="session")
def store():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL integration tests")
    from app.storage import Store

    parts = urlsplit(url)
    if parts.scheme not in {"postgres", "postgresql"}:
        pytest.fail("TEST_DATABASE_URL must be a PostgreSQL URI for an isolated test schema.")
    schema = "dealroom_test_" + uuid4().hex
    identifier = sql.Identifier(schema)
    original = Store(url)
    args = dict(parse_qsl(parts.query, keep_blank_values=True))
    args["options"] = f"{args.get('options', '')} -c search_path={schema}".strip()
    query = urlencode(args, quote_via=quote)
    isolated_url = f"{parts.scheme}://{parts.netloc}{parts.path}?{query}"
    with original.connect() as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(identifier))
    try:
        isolated = Store(isolated_url)
        isolated.migrate()
        yield isolated
    finally:
        with original.connect() as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(identifier))


WORKER = """
import asyncio
import json
import os
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from app.challenge.store import ChatStore
from app.challenge.workflow import build_graph, process_one

async def interpret(_):
    return json.loads(os.environ['CHALLENGE_TEST_INTERPRETATION'])

async def run():
    url = os.environ['CHALLENGE_TEST_DATABASE_URL']
    async with AsyncPostgresSaver.from_conn_string(url) as saver:
        store = ChatStore(url)
        phase = os.environ.get('CHALLENGE_APPROVAL_FAILPOINT')
        if phase:
            async def abandon(*_):
                os._exit(78)
            if phase == 'after_interrupt':
                store.approvals.stage = abandon
            else:
                store.approvals.resolve = abandon
        await process_one(store, build_graph(interpret, saver, store.approvals))

asyncio.run(run())
"""


@pytest.fixture
def approval_chat():
    import json
    from urllib.parse import quote, urlsplit, urlunsplit

    from psycopg import connect, sql

    if not (database_url := os.getenv("CHALLENGE_TEST_DATABASE_URL")):
        pytest.skip("Requires isolated PostgreSQL")
    parts = urlsplit(database_url)
    assert parts.path == "/challenge_test"
    schema = "approval_" + uuid4().hex
    url = urlunsplit(
        parts._replace(
            query=parts.query
            + ("&" if parts.query else "")
            + "options="
            + quote(f"-c search_path={schema}")
        )
    )
    with connect(database_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        store = ChatStore(url)
        asyncio.run(store.migrate())
        publish_date = (datetime.now(UTC).date() + timedelta(days=30)).isoformat()
        source = (
            f"We'd like one dedicated YouTube video in Spanish on {publish_date} for our headphones. "
            "Our budget is USD 8000, organic only, no exclusivity, net 30."
        )
        interpretation = {
            "language": "en",
            "missing": [],
            "dedicated_offer": {
                "publication_date": publish_date,
                "content_language": "es",
                "category": "consumer_electronics",
                "product": "headphones",
                "amount": "8000",
                "payment_days": 30,
                "organic_only": True,
                "no_exclusivity": True,
            },
        }

        def worker(result=None, *, failpoint=None):
            environment = os.environ | {
                "CHALLENGE_TEST_DATABASE_URL": url,
                "CHALLENGE_TEST_INTERPRETATION": json.dumps(
                    interpretation if result is None else result
                ),
            }
            if failpoint:
                environment["CHALLENGE_APPROVAL_FAILPOINT"] = failpoint
            return subprocess.run(
                [sys.executable, "-c", WORKER],
                env=environment,
                timeout=20,
                capture_output=True,
                check=False,
            )

        try:
            with TestClient(create_app(store)) as client:
                yield client, source, worker, url
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
