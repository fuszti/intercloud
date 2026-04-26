import aiosqlite
from app.config import settings

_db: aiosqlite.Connection | None = None


async def get_db() -> aiosqlite.Connection:
    return _db


async def init_db() -> None:
    global _db
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    _db = await aiosqlite.connect(settings.db_path)
    _db.row_factory = aiosqlite.Row
    await _db.execute("PRAGMA journal_mode=WAL")
    await _db.execute("PRAGMA foreign_keys=ON")
    await _run_migrations(_db)
    await _db.commit()


async def close_db() -> None:
    global _db
    if _db:
        await _db.close()
        _db = None


async def _run_migrations(db: aiosqlite.Connection) -> None:
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS sync_pairs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            icloud_path TEXT    NOT NULL,
            gdrive_id   TEXT    NOT NULL,
            gdrive_path TEXT    NOT NULL,
            enabled     INTEGER NOT NULL DEFAULT 1,
            created_at  TEXT    NOT NULL DEFAULT (datetime('now')),
            UNIQUE(icloud_path, gdrive_id)
        );

        CREATE TABLE IF NOT EXISTS file_records (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            pair_id         INTEGER NOT NULL REFERENCES sync_pairs(id) ON DELETE CASCADE,
            relative_path   TEXT    NOT NULL,
            icloud_etag     TEXT,
            icloud_mtime    TEXT,
            icloud_size     INTEGER,
            gdrive_file_id  TEXT,
            gdrive_mtime    TEXT,
            gdrive_size     INTEGER,
            content_hash    TEXT,
            sync_status     TEXT NOT NULL DEFAULT 'synced',
            last_synced_at  TEXT,
            error_message   TEXT,
            UNIQUE(pair_id, relative_path)
        );

        CREATE TABLE IF NOT EXISTS sync_log (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            pair_id     INTEGER REFERENCES sync_pairs(id) ON DELETE SET NULL,
            event_type  TEXT NOT NULL,
            message     TEXT NOT NULL,
            created_at  TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS app_state (
            key        TEXT PRIMARY KEY,
            value      TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
    """)
