import logging
from datetime import datetime, timezone

from app.providers.base import FileInfo
from app.providers import icloud as icloud_provider
from app.providers import gdrive as gdrive_provider
from app.sync import state

logger = logging.getLogger(__name__)

_sync_running: bool = False
_last_sync_at: str | None = None


def is_running() -> bool:
    return _sync_running


def last_sync_at() -> str | None:
    return _last_sync_at


async def sync_all_pairs() -> None:
    global _sync_running, _last_sync_at
    if _sync_running:
        logger.info("Sync already in progress, skipping")
        return

    if not icloud_provider.is_authenticated():
        logger.warning("iCloud not authenticated, skipping sync")
        return
    if not gdrive_provider.is_authenticated():
        logger.warning("Google Drive not authenticated, skipping sync")
        return

    _sync_running = True
    await state.append_log(None, "sync_start", "Starting full sync")

    try:
        pairs = await state.get_all_pairs()
        for pair in pairs:
            if not pair["enabled"]:
                continue
            try:
                await sync_pair(pair["id"])
            except Exception as exc:
                logger.error("Error syncing pair %d: %s", pair["id"], exc)
                await state.append_log(pair["id"], "error", f"Pair sync failed: {exc}")
    finally:
        _sync_running = False
        _last_sync_at = datetime.now(timezone.utc).isoformat()
        await state.set_app_state("last_sync_at", _last_sync_at)
        await state.append_log(None, "sync_complete", "Full sync finished")


async def sync_pair(pair_id: int) -> None:
    pair = await state.get_pair(pair_id)
    if pair is None:
        return

    icloud_root = pair["icloud_path"]
    gdrive_root_id = pair["gdrive_id"]

    logger.info("Syncing pair %d: iCloud '%s' <-> GDrive '%s'", pair_id, icloud_root, pair["gdrive_path"])
    await state.append_log(pair_id, "sync_start", f"Syncing pair: {icloud_root} <-> {pair['gdrive_path']}")

    ic_provider = icloud_provider.ICloudProvider(icloud_root)
    gd_provider = gdrive_provider.GDriveProvider(gdrive_root_id)

    # Snapshot both sides
    ic_files: dict[str, FileInfo] = {}
    async for f in ic_provider.walk_files(""):
        ic_files[f.relative_path] = f

    gd_files: dict[str, FileInfo] = {}
    async for f in gd_provider.walk_files(gdrive_root_id):
        gd_files[f.relative_path] = f

    # Load DB records
    db_records = {r["relative_path"]: r for r in await state.get_all_file_records(pair_id)}

    all_paths = set(ic_files) | set(gd_files) | set(db_records)

    copied_to_gdrive = 0
    copied_to_icloud = 0
    conflicts = 0
    errors = 0
    skipped = 0

    for rel_path in all_paths:
        ic = ic_files.get(rel_path)
        gd = gd_files.get(rel_path)
        db = db_records.get(rel_path)

        try:
            action = _classify(ic, gd, db)
            if action == "skip":
                skipped += 1
            elif action == "copy_to_gdrive":
                await _copy_to_gdrive(pair_id, rel_path, ic, gd_provider)
                copied_to_gdrive += 1
            elif action == "copy_to_icloud":
                await _copy_to_icloud(pair_id, rel_path, gd, ic_provider)
                copied_to_icloud += 1
            elif action == "conflict_latest_wins":
                winner = _latest_wins(ic, gd)
                if winner == "icloud":
                    await _rename_conflict_gdrive(pair_id, rel_path, gd, gd_provider)
                    await _copy_to_gdrive(pair_id, rel_path, ic, gd_provider)
                else:
                    await _rename_conflict_icloud(pair_id, rel_path, ic, ic_provider)
                    await _copy_to_icloud(pair_id, rel_path, gd, ic_provider)
                conflicts += 1
                await state.append_log(pair_id, "file_conflict", f"Conflict resolved ({winner} wins): {rel_path}")
            elif action == "delete_both":
                await state.delete_file_record(pair_id, rel_path)
            elif action == "restore_to_gdrive":
                await _copy_to_gdrive(pair_id, rel_path, ic, gd_provider)
                copied_to_gdrive += 1
            elif action == "restore_to_icloud":
                await _copy_to_icloud(pair_id, rel_path, gd, ic_provider)
                copied_to_icloud += 1
        except Exception as exc:
            logger.error("Error processing %s: %s", rel_path, exc)
            await state.upsert_file_record(pair_id, rel_path, sync_status="error", error_message=str(exc))
            errors += 1

    msg = (
        f"Pair {pair_id} done: "
        f"+{copied_to_gdrive} to GDrive, +{copied_to_icloud} to iCloud, "
        f"{conflicts} conflicts, {errors} errors, {skipped} skipped"
    )
    await state.append_log(pair_id, "sync_complete", msg)
    logger.info(msg)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _classify(ic: FileInfo | None, gd: FileInfo | None, db) -> str:
    ic_mtime = _iso(ic.modified_at) if ic else None
    gd_mtime = _iso(gd.modified_at) if gd else None
    db_ic_mtime = db["icloud_mtime"] if db else None
    db_gd_mtime = db["gdrive_mtime"] if db else None

    if ic and not gd and not db:
        return "copy_to_gdrive"
    if gd and not ic and not db:
        return "copy_to_icloud"
    if ic and gd and not db:
        # Both new: copy newer to older side (pick one canonical direction)
        if ic.modified_at >= gd.modified_at:
            return "copy_to_gdrive"
        return "copy_to_icloud"
    if db and not ic and not gd:
        return "delete_both"
    if db and ic and not gd:
        if db_gd_mtime == db_ic_mtime:
            # Was in sync, GDrive copy deleted — delete iCloud too
            return "delete_both"
        # GDrive deleted but iCloud changed — restore to GDrive
        return "restore_to_gdrive"
    if db and gd and not ic:
        if db_ic_mtime == db_gd_mtime:
            return "delete_both"
        return "restore_to_icloud"
    if db and ic and gd:
        ic_changed = ic_mtime != db_ic_mtime
        gd_changed = gd_mtime != db_gd_mtime
        if ic_changed and gd_changed:
            return "conflict_latest_wins"
        if ic_changed:
            return "copy_to_gdrive"
        if gd_changed:
            return "copy_to_icloud"
        return "skip"

    return "skip"


def _latest_wins(ic: FileInfo, gd: FileInfo) -> str:
    ic_dt = ic.modified_at if ic.modified_at.tzinfo else ic.modified_at.replace(tzinfo=timezone.utc)
    gd_dt = gd.modified_at if gd.modified_at.tzinfo else gd.modified_at.replace(tzinfo=timezone.utc)
    return "icloud" if ic_dt >= gd_dt else "gdrive"


async def _copy_to_gdrive(pair_id: int, rel_path: str, ic: FileInfo, gd_provider: gdrive_provider.GDriveProvider) -> None:
    ic_provider_obj = icloud_provider.ICloudProvider("")  # root handled by ic FileInfo
    data = await _download_icloud(ic)
    content_hash = state.md5(data)
    result = await gd_provider.upload(rel_path, data, modified_at=ic.modified_at)
    await state.upsert_file_record(
        pair_id, rel_path,
        icloud_etag=ic.etag, icloud_mtime=_iso(ic.modified_at), icloud_size=ic.size,
        gdrive_file_id=result.file_id, gdrive_mtime=_iso(result.modified_at), gdrive_size=result.size,
        content_hash=content_hash, sync_status="synced",
    )
    await state.append_log(pair_id, "file_copied", f"iCloud -> GDrive: {rel_path}")
    logger.debug("Copied to GDrive: %s", rel_path)


async def _copy_to_icloud(pair_id: int, rel_path: str, gd: FileInfo, ic_provider_obj: icloud_provider.ICloudProvider) -> None:
    data = await _download_gdrive(gd)
    content_hash = state.md5(data)
    result = await ic_provider_obj.upload(rel_path, data, modified_at=gd.modified_at)
    await state.upsert_file_record(
        pair_id, rel_path,
        icloud_etag=result.etag, icloud_mtime=_iso(result.modified_at), icloud_size=result.size,
        gdrive_file_id=gd.file_id, gdrive_mtime=_iso(gd.modified_at), gdrive_size=gd.size,
        content_hash=content_hash, sync_status="synced",
    )
    await state.append_log(pair_id, "file_copied", f"GDrive -> iCloud: {rel_path}")
    logger.debug("Copied to iCloud: %s", rel_path)


async def _rename_conflict_gdrive(pair_id: int, rel_path: str, gd: FileInfo, gd_provider: gdrive_provider.GDriveProvider) -> None:
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    parts = rel_path.rsplit(".", 1)
    conflict_path = f"{parts[0]}.conflict.{suffix}.{parts[1]}" if len(parts) == 2 else f"{rel_path}.conflict.{suffix}"
    data = await _download_gdrive(gd)
    await gd_provider.upload(conflict_path, data)
    if gd.file_id:
        try:
            await gd_provider.delete(gd)
        except Exception:
            pass


async def _rename_conflict_icloud(pair_id: int, rel_path: str, ic: FileInfo, ic_provider_obj: icloud_provider.ICloudProvider) -> None:
    suffix = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    parts = rel_path.rsplit(".", 1)
    conflict_path = f"{parts[0]}.conflict.{suffix}.{parts[1]}" if len(parts) == 2 else f"{rel_path}.conflict.{suffix}"
    data = await _download_icloud(ic)
    await ic_provider_obj.upload(conflict_path, data)
    try:
        await ic_provider_obj.delete(ic)
    except Exception:
        pass


async def _download_icloud(ic: FileInfo) -> bytes:
    # Build a temporary provider rooted at drive root; the walk already captured full relative paths
    from app.providers.icloud import get_api
    import asyncio, io

    def _do():
        api = get_api()
        if api is None:
            raise RuntimeError("iCloud not authenticated")
        node = api.drive
        for part in ic.relative_path.split("/"):
            if part:
                node = node[part]
        resp = node.open(stream=True)
        return resp.raw.read()

    return await asyncio.to_thread(_do)


async def _download_gdrive(gd: FileInfo) -> bytes:
    provider = gdrive_provider.GDriveProvider("")
    return await provider.download(gd)
