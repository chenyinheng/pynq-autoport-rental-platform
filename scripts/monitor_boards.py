import asyncio
from pynq_rental.db import get_db
from pynq_rental.board_controller import check_board_health


async def main():
    db = get_db()
    while True:
        async for board in db.boards.find({}):
            health = await check_board_health(board)
            await db.boards.update_one({"board_id": board["board_id"]}, {"$set": health})
            print(f"{board['board_id']}: {health['health']} ssh={health['ssh_ok']} jupyter={health['jupyter_ok']}", flush=True)
        await asyncio.sleep(30)


asyncio.run(main())
