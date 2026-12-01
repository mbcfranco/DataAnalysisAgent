"""MongoDB access for measurements and chat history."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from pymongo import MongoClient

MONGO_URI = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
DB_NAME = "toulouse_air"
MEASUREMENTS = "measurements"
MESSAGES = "messages"

_client: MongoClient | None = None
_fallback = False


def get_client() -> MongoClient:
    """Return MongoDB, or an in-memory stand-in when no server is reachable."""
    global _client, _fallback
    if _client is not None:
        return _client

    if os.getenv("MONGO_MOCK", "").lower() not in {"1", "true", "yes"}:
        try:
            client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2500)
            client.admin.command("ping")
            _client = client
            _fallback = False
            return _client
        except Exception:
            pass

    import mongomock

    _client = mongomock.MongoClient()
    _fallback = True
    return _client


def using_fallback() -> bool:
    """True when the process is using in-memory mongomock instead of MongoDB."""
    get_client()
    return _fallback


def ping() -> bool:
    """Return True when a database client is available."""
    try:
        get_client().admin.command("ping")
        return True
    except Exception:
        return _fallback


def _db():
    return get_client()[DB_NAME]


def ensure_seeded(csv_path: str | Path) -> int:
    """Load the CSV into MongoDB when the measurements collection is empty."""
    collection = _db()[MEASUREMENTS]
    existing = collection.estimated_document_count()
    if existing:
        return existing

    frame = pd.read_csv(csv_path, parse_dates=["date"])
    frame = frame.dropna(subset=["valeur"])
    records = frame.to_dict("records")
    for row in records:
        stamp = row["date"]
        row["date"] = stamp.to_pydatetime() if hasattr(stamp, "to_pydatetime") else stamp
        row["valeur"] = float(row["valeur"])

    for start in range(0, len(records), 5000):
        collection.insert_many(records[start : start + 5000])

    collection.create_index("date")
    collection.create_index("nom_poll")
    collection.create_index("nom_station")
    collection.create_index("influence")
    return len(records)


def load_dataframe() -> pd.DataFrame:
    """Load every measurement into a DataFrame."""
    rows = list(_db()[MEASUREMENTS].find({}, {"_id": 0}))
    if not rows:
        raise RuntimeError("MongoDB has no measurements.")
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    frame["valeur"] = pd.to_numeric(frame["valeur"], errors="coerce")
    return frame.dropna(subset=["valeur"])


def append_message(
    session_id: str,
    role: str,
    content: str,
    lang: str,
    audio_url: str | None = None,
) -> None:
    """Store one chat turn."""
    _db()[MESSAGES].insert_one(
        {
            "session_id": session_id,
            "role": role,
            "content": content,
            "lang": lang,
            "audio_url": audio_url,
            "created_at": datetime.now(timezone.utc),
        }
    )


def list_messages(session_id: str, limit: int = 50) -> list[dict]:
    """Return the latest chat turns for a browser session, oldest first."""
    cursor = (
        _db()[MESSAGES]
        .find({"session_id": session_id}, {"_id": 0})
        .sort("created_at", -1)
        .limit(limit)
    )
    rows = list(cursor)
    rows.reverse()
    for row in rows:
        created = row.get("created_at")
        if isinstance(created, datetime):
            row["created_at"] = created.isoformat()
    return rows
