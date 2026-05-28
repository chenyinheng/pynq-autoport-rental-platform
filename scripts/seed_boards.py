import argparse
import asyncio
import json
from pynq_rental.db import get_db


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="boards.seed.json")
    args = parser.parse_args()

    with open(args.file, "r", encoding="utf-8") as f:
        boards = json.load(f)

    for board in boards:
        board.setdefault("status", "free")
        board.setdefault("health", "unknown")
        await get_db().boards.update_one(
            {"board_id": board["board_id"]},
            {"$set": board},
            upsert=True,
        )
        print(f"Board ready: {board['board_id']} -> {board['host']}:{board.get('jupyter_port')}")


asyncio.run(main())
