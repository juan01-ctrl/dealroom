import asyncio
import os

from .store import ChatStore

if __name__ == "__main__":
    asyncio.run(ChatStore(os.environ["DATABASE_URL"]).migrate(seed_examples=True))
