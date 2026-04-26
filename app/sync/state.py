import hashlib
import logging
from datetime import datetime, timezone

import aiosqlite

from app.database import get_db

logger = logging.getLogger(__name__)


async def get_app_state(key: str) -> str | None:
    db = await get_db()
    async with db.execute("SELECT value FROM app_state WHERE key = ?", (key,)) as cur:
        row = await cur.fetchone()
    return row["value"] if row else None


async def set_app_state(key: str, value: str) -> None:
    db = await get_db()
    await db.execute(
        "INSERT INTO app_state(key, value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
        (key, value),
    )
    await db.commit()


async def get_file_record(pair_id: int, relative_path: str) -> aiosqlite.Row | None:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM file_records WHERE pair_id=? AND relative_path=?",
        (pair_id, relative_path),
    ) as cur:
        return await cur.fetchone()


async def upsert_file_record(
    pair_id: int,
    relative_path: str,
    *,
    icloud_etag: str | None = None,
    icloud_mtime: str | None = None,
    icloud_size: int | None = None,
    gdrive_file_id: str | None = None,
    gdrive_mtime: str | None = None,
    gdrive_size: int | None = None,
    content_hash: str | None = None,
    sync_status: str = "synced",
    error_message: str | None = None,
) -> None:
    db = await get_db()
    now = datetime.now(timezone.utc).isoformat()
    await db.execute(
        """
        INSERT INTO file_records
            (pair_id, relative_path, icloud_etag, icloud_mtime, icloud_size,
             gdrive_file_id, gdrive_mtime, gdrive_size, content_hash,
             sync_status, last_synced_at, error_message)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(pair_id, relative_path) DO UPDATE SET
            icloud_etag     = COALESCE(excluded.icloud_etag,    icloud_etag),
            icloud_mtime    = COALESCE(excluded.icloud_mtime,   icloud_mtime),
            icloud_size     = COALESCE(excluded.icloud_size,    icloud_size),
            gdrive_file_id  = COALESCE(excluded.gdrive_file_id, gdrive_file_id),
            gdrive_mtime    = COALESCE(excluded.gdrive_mtime,   gdrive_mtime),
            gdrive_size     = COALESCE(excluded.gdrive_size,    gdrive_size),
            content_hash    = COALESCE(excluded.content_hash,   content_hash),
            sync_status     = excluded.sync_status,
            last_synced_at  = excluded.last_synced_at,
            error_message   = excluded.error_message
        """,
        (
            pair_id, relative_path, icloud_etag, icloud_mtime, icloud_size,
            gdrive_file_id, gdrive_mtime, gdrive_size, content_hash,
            sync_status, now, error_message,
        ),
    )
    await db.commit()


async def get_all_file_records(pair_id: int) -> list[aiosqlite.Row]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM file_records WHERE pair_id=?", (pair_id,)
    ) as cur:
        return await cur.fetchall()


async def delete_file_record(pair_id: int, relative_path: str) -> None:
    db = await get_db()
    await db.execute(
        "DELETE FROM file_records WHERE pair_id=? AND relative_path=?",
        (pair_id, relative_path),
    )
    await db.commit()


async def append_log(pair_id: int | None, event_type: str, message: str) -> None:
    db = await get_db()
    await db.execute(
        "INSERT INTO sync_log(pair_id, event_type, message) VALUES(?,?,?)",
        (pair_id, event_type, message),
    )
    # Cap log at 1000 rows
    await db.execute(
        "DELETE FROM sync_log WHERE id NOT IN (SELECT id FROM sync_log ORDER BY id DESC LIMIT 1000)"
    )
    await db.commit()


async def get_recent_log(limit: int = 100) -> list[aiosqlite.Row]:
    db = await get_db()
    async with db.execute(
        "SELECT * FROM sync_log ORDER BY id DESC LIMIT ?", (limit,)
    ) as cur:
        return await cur.fetchall()


async def get_all_pairs() -> list[aiosqlite.Row]:
    db = await get_db()
    async with db.execute("SELECT * FROM sync_pairs ORDER BY id") as cur:
        return await cur.fetchall()


async def get_pair(pair_id: int) -> aiosqlite.Row | None:
    db = await get_db()
    async with db.execute("SELECT * FROM sync_pairs WHERE id=?", (pair_id,)) as cur:
        return await cur.fetchone()


async def create_pair(icloud_path: str, gdrive_id: str, gdrive_path: str) -> int:
    db = await get_db()
    cur = await db.execute(
        "INSERT INTO sync_pairs(icloud_path, gdrive_id, gdrive_path) VALUES(?,?,?)",
        (icloud_path, gdrive_id, gdrive_path),
    )
    await db.commit()
    return cur.lastrowid


async def delete_pair(pair_id: int) -> None:
    db = await get_db()
    await db.execute("DELETE FROM sync_pairs WHERE id=?", (pair_id,))
    await db.commit()


async def set_pair_enabled(pair_id: int, enabled: bool) -> None:
    db = await get_db()
    await db.execute(
        "UPDATE sync_pairs SET enabled=? WHERE id=?", (1 if enabled else 0, pair_id)
    )
    await db.commit()


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()
