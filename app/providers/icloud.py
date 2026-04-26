import asyncio
import logging
from datetime import datetime, timezone
from typing import AsyncIterator

from pyicloud import PyiCloudService
from pyicloud.exceptions import PyiCloudAPIResponseException, PyiCloudFailedLoginException

from app.config import settings
from app.providers.base import DriveProvider, FileInfo

logger = logging.getLogger(__name__)

_api: PyiCloudService | None = None
_2fa_pending: bool = False


def get_api() -> PyiCloudService | None:
    return _api


def is_2fa_pending() -> bool:
    return _2fa_pending


def is_authenticated() -> bool:
    return _api is not None and not _2fa_pending


async def connect() -> bool:
    """Attempt to connect to iCloud. Returns True if fully authenticated."""
    global _api, _2fa_pending

    settings.icloud_cookie_dir.mkdir(parents=True, exist_ok=True)

    def _do_login():
        return PyiCloudService(
            apple_id=settings.icloud_email,
            password=settings.icloud_password,
            cookie_directory=str(settings.icloud_cookie_dir),
        )

    try:
        api = await asyncio.to_thread(_do_login)
    except PyiCloudFailedLoginException as exc:
        logger.error("iCloud login failed: %s", exc)
        _api = None
        _2fa_pending = False
        return False

    if api.requires_2fa:
        logger.info("iCloud requires 2FA")
        _api = api
        _2fa_pending = True
        return False

    _api = api
    _2fa_pending = False
    logger.info("iCloud authenticated successfully")
    return True


async def validate_2fa(code: str) -> bool:
    global _2fa_pending
    if _api is None:
        return False

    def _do_validate():
        result = _api.validate_2fa_code(code)
        if not result:
            return False
        if not _api.is_trusted_session:
            _api.trust_session()
        return True

    ok = await asyncio.to_thread(_do_validate)
    if ok:
        _2fa_pending = False
        logger.info("iCloud 2FA validated, session trusted")
    return ok


class ICloudProvider(DriveProvider):
    def __init__(self, root_path: str):
        self._root = root_path

    def _get_node(self, path: str):
        api = get_api()
        if api is None:
            raise RuntimeError("iCloud not authenticated")
        node = api.drive
        for part in path.strip("/").split("/"):
            if part:
                node = node[part]
        return node

    async def list_folder(self, path: str) -> list[dict]:
        def _do():
            node = self._get_node(path)
            items = []
            for name, child in node.dir().items() if hasattr(node, "dir") else {}.items():
                items.append({
                    "name": name,
                    "type": "folder" if child.type == "folder" else "file",
                    "path": f"{path}/{name}".lstrip("/"),
                })
            return items

        return await asyncio.to_thread(_do)

    async def walk_files(self, root: str) -> AsyncIterator[FileInfo]:
        def _collect(node, rel_prefix: str) -> list[FileInfo]:
            results = []
            try:
                children = node.dir() if hasattr(node, "dir") else {}
            except Exception:
                return results
            for name, child in children.items():
                rel = f"{rel_prefix}/{name}".lstrip("/")
                if child.type == "folder":
                    results.extend(_collect(child, rel))
                else:
                    try:
                        mtime = child.date_modified or datetime.now(timezone.utc)
                        if mtime.tzinfo is None:
                            mtime = mtime.replace(tzinfo=timezone.utc)
                        results.append(FileInfo(
                            relative_path=rel,
                            size=child.size or 0,
                            modified_at=mtime,
                            etag=child.document_id,
                            file_id=child.document_id,
                        ))
                    except Exception as exc:
                        logger.warning("Skipping iCloud file %s: %s", rel, exc)
            return results

        node = self._get_node(root)
        files = await asyncio.to_thread(_collect, node, "")
        for f in files:
            yield f

    async def download(self, file_info: FileInfo) -> bytes:
        def _do():
            node = self._get_node(self._root)
            for part in file_info.relative_path.split("/"):
                node = node[part]
            response = node.open(stream=True)
            return response.raw.read()

        return await asyncio.to_thread(_do)

    async def upload(self, dest_path: str, data: bytes, modified_at: datetime | None = None) -> FileInfo:
        import io

        def _do():
            parts = dest_path.strip("/").split("/")
            filename = parts[-1]
            folder_parts = parts[:-1]

            node = self._get_node(self._root)
            for part in folder_parts:
                try:
                    node = node[part]
                except KeyError:
                    node.mkdir(part)
                    node = node[part]

            node.upload(io.BytesIO(data), filename)

            try:
                child = node[filename]
                mtime = child.date_modified or datetime.now(timezone.utc)
                if mtime.tzinfo is None:
                    mtime = mtime.replace(tzinfo=timezone.utc)
                return FileInfo(
                    relative_path=dest_path,
                    size=len(data),
                    modified_at=mtime,
                    etag=child.document_id,
                    file_id=child.document_id,
                )
            except Exception:
                return FileInfo(
                    relative_path=dest_path,
                    size=len(data),
                    modified_at=modified_at or datetime.now(timezone.utc),
                )

        return await asyncio.to_thread(_do)

    async def delete(self, file_info: FileInfo) -> None:
        def _do():
            parts = file_info.relative_path.strip("/").split("/")
            node = self._get_node(self._root)
            for part in parts[:-1]:
                node = node[part]
            child = node[parts[-1]]
            child.delete()

        await asyncio.to_thread(_do)


async def list_top_level_folders() -> list[dict]:
    """List top-level folders in iCloud Drive for the folder picker."""
    def _do():
        api = get_api()
        if api is None:
            return []
        items = []
        try:
            children = api.drive.dir() if hasattr(api.drive, "dir") else {}
            for name, child in children.items():
                items.append({
                    "name": name,
                    "type": child.type,
                    "path": name,
                })
        except Exception as exc:
            logger.warning("Could not list iCloud root: %s", exc)
        return items

    return await asyncio.to_thread(_do)


async def list_folder_at_path(path: str) -> list[dict]:
    def _do():
        api = get_api()
        if api is None:
            return []
        node = api.drive
        for part in path.strip("/").split("/"):
            if part:
                node = node[part]
        items = []
        try:
            children = node.dir() if hasattr(node, "dir") else {}
            for name, child in children.items():
                items.append({
                    "name": name,
                    "type": child.type,
                    "path": f"{path}/{name}".lstrip("/"),
                })
        except Exception as exc:
            logger.warning("Could not list iCloud folder %s: %s", path, exc)
        return items

    return await asyncio.to_thread(_do)
