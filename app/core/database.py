import re
from motor.motor_asyncio import AsyncIOMotorClient
from .config import settings
from typing import AsyncGenerator


client: AsyncIOMotorClient = None
database = None


def _mask_uri(uri: str) -> str:
    # Replace :password@ with :***@ in any connection string
    return re.sub(r"(?<=:)[^:@]+(?=@)", "***", uri)


async def connect_to_mongo():
    """Connect to MongoDB"""
    global client, database
    client = AsyncIOMotorClient(settings.mongodb_uri)
    database = client[settings.mongodb_db_name]

    masked = _mask_uri(settings.mongodb_uri)
    print(f"[DB] URI:      {masked}")
    print(f"[DB] Database: {settings.mongodb_db_name}")
    try:
        ping_result = await database.command("ping")
        print(f"[DB] Ping:     {ping_result}")
    except Exception as e:
        print(f"[DB] Ping FAILED: {e}")


async def close_mongo_connection():
    """Close MongoDB connection"""
    global client
    if client:
        client.close()
        print("MongoDB connection closed")


async def get_db():
    """Get database instance"""
    if database is None:
        await connect_to_mongo()
    return database
