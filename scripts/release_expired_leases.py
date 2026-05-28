import asyncio
from datetime import datetime, timezone
from pynq_rental.db import get_db
from pynq_rental.proxy_manager import stop_proxy


async def main():
    db = get_db()
    now = datetime.now(timezone.utc).isoformat()
    cursor = db.leases.find({"status": "active", "expires_at": {"$lte": now}})
    count = 0
    async for lease in cursor:
        stop_proxy(lease.get("proxy_pid"))
        await db.leases.update_one({"lease_id": lease["lease_id"]}, {"$set": {"status": "expired", "released_at": now}})
        await db.boards.update_one({"board_id": lease["board_id"]}, {"$set": {"status": "free"}, "$unset": {"rented_by": ""}})
        count += 1
    print(f"Expired leases released: {count}")


asyncio.run(main())
