"""MongoDB async client wrapper using Motor."""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import motor.motor_asyncio
from pymongo import DESCENDING

from config import MONGO_URI, DB_NAME

logger = logging.getLogger(__name__)

_client: Optional[motor.motor_asyncio.AsyncIOMotorClient] = None
_db: Optional[motor.motor_asyncio.AsyncIOMotorDatabase] = None


def get_db() -> motor.motor_asyncio.AsyncIOMotorDatabase:
    if _db is None:
        raise RuntimeError("Database not initialized. Call init_db() first.")
    return _db


async def init_db() -> None:
    global _client, _db
    _client = motor.motor_asyncio.AsyncIOMotorClient(MONGO_URI)
    _db = _client[DB_NAME]
    await _create_indexes()
    logger.info("MongoDB connected: %s / %s", MONGO_URI, DB_NAME)


async def _create_indexes() -> None:
    db = get_db()
    await db.jobs.create_index("user_id")
    await db.jobs.create_index("state")
    await db.jobs.create_index([("created_at", DESCENDING)])
    await db.users.create_index("user_id", unique=True)
    await db.logs.create_index([("created_at", DESCENDING)])


# ── Users ──────────────────────────────────────────────────────────────────────

async def upsert_user(user_id: int, username: Optional[str], full_name: str) -> None:
    db = get_db()
    await db.users.update_one(
        {"user_id": user_id},
        {
            "$set": {
                "username": username,
                "full_name": full_name,
                "last_seen": datetime.now(timezone.utc),
            },
            "$setOnInsert": {
                "user_id": user_id,
                "joined_at": datetime.now(timezone.utc),
                "total_jobs": 0,
            },
        },
        upsert=True,
    )


async def increment_user_jobs(user_id: int) -> None:
    db = get_db()
    await db.users.update_one({"user_id": user_id}, {"$inc": {"total_jobs": 1}})


async def count_users() -> int:
    return await get_db().users.count_documents({})


# ── Jobs ───────────────────────────────────────────────────────────────────────

async def create_job(user_id: int, chat_id: int) -> str:
    db = get_db()
    doc: Dict[str, Any] = {
        "user_id": user_id,
        "chat_id": chat_id,
        "state": "waiting_first_video",
        "video1_path": None,
        "video2_path": None,
        "result_path": None,
        "removed_clips": [],
        "summary": None,
        "error": None,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }
    result = await db.jobs.insert_one(doc)
    return str(result.inserted_id)


async def get_active_job(user_id: int) -> Optional[Dict[str, Any]]:
    db = get_db()
    doc = await db.jobs.find_one(
        {
            "user_id": user_id,
            "state": {
                "$nin": ["completed", "failed"]
            },
        },
        sort=[("created_at", DESCENDING)],
    )
    return doc


async def update_job(job_id: str, **fields: Any) -> None:
    from bson import ObjectId

    db = get_db()
    fields["updated_at"] = datetime.now(timezone.utc)
    await db.jobs.update_one({"_id": ObjectId(job_id)}, {"$set": fields})


async def get_job(job_id: str) -> Optional[Dict[str, Any]]:
    from bson import ObjectId

    return await get_db().jobs.find_one({"_id": ObjectId(job_id)})


async def count_active_jobs() -> int:
    return await get_db().jobs.count_documents(
        {"state": {"$nin": ["completed", "failed"]}}
    )


async def count_total_jobs() -> int:
    return await get_db().jobs.count_documents({})


# ── Logs ───────────────────────────────────────────────────────────────────────

async def save_log(job_id: Optional[str], user_id: int, level: str, message: str) -> None:
    db = get_db()
    await db.logs.insert_one(
        {
            "job_id": job_id,
            "user_id": user_id,
            "level": level,
            "message": message,
            "created_at": datetime.now(timezone.utc),
        }
    )


async def get_recent_failures(limit: int = 20) -> List[Dict[str, Any]]:
    db = get_db()
    cursor = db.logs.find({"level": "ERROR"}).sort("created_at", DESCENDING).limit(limit)
    return await cursor.to_list(length=limit)
