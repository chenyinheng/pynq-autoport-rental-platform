from motor.motor_asyncio import AsyncIOMotorClient
from .config import settings

_client = AsyncIOMotorClient(settings.mongo_uri)
_db = _client[settings.mongo_db]


def get_db():
    return _db


async def create_indexes():
    await _db.users.create_index("username", unique=True)
    await _db.boards.create_index("board_id", unique=True)
    await _db.boards.create_index("status")
    await _db.leases.create_index("lease_id", unique=True)
    await _db.leases.create_index("status")
    await _db.leases.create_index("external_port")
    await _db.leases.create_index([("board_id", 1), ("status", 1)])
