import argparse
import asyncio
from pynq_rental.db import get_db
from pynq_rental.security import hash_password


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--email", required=True)
    args = parser.parse_args()

    await get_db().users.update_one(
        {"username": args.username},
        {"$set": {
            "username": args.username,
            "email": args.email,
            "role": "admin",
            "active": True,
            "password_hash": hash_password(args.password),
        }},
        upsert=True,
    )
    print(f"Admin user ready: {args.username}")


asyncio.run(main())
