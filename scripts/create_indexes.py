import asyncio
from pynq_rental.db import create_indexes

asyncio.run(create_indexes())
print("Indexes created.")
