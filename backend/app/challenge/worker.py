import asyncio
import logging
import os

import httpx
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver

from .models import model_interpreter
from .store import ChatStore
from .workflow import INFERENCE_TIMEOUT_SECONDS, build_graph, process_one


async def main():
    url = os.environ["DATABASE_URL"]
    provider = os.getenv("MODEL_PROVIDER", "local")
    model = (
        os.getenv("CLAUDE_MODEL", "claude-haiku-5-5")
        if provider == "claude"
        else (os.getenv("LOCAL_MODEL", "qwen3:4b"))
    )
    async with (
        AsyncPostgresSaver.from_conn_string(url) as saver,
        httpx.AsyncClient(timeout=INFERENCE_TIMEOUT_SECONDS) as client,
    ):
        interpret = model_interpreter(client, provider, model, api_key=os.getenv("ANTHROPIC_API_KEY"))
        store = ChatStore(url)
        graph = build_graph(interpret, saver, store.approvals)
        while True:
            if not await process_one(store, graph):
                await asyncio.sleep(0.25)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    asyncio.run(main())
