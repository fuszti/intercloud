import asyncio
import io
import logging
from datetime import datetime, timezone
from typing import AsyncIterator

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload, MediaIoBaseDownload
from googleapiclient.errors import HttpError

from app.config import settings
from app.providers.base import DriveProvider, FileInfo

logger = logging.getLogger(__name__)

SCOPES = ["https://www.googleapis.com/auth/drive"]
GDRIVE_FOLDER_MIME = "application/vnd.google-apps.folder"

_service = None
_creds: Credentials | None = None


def _build_creds() -> Credentials:
    return Credentials(
        token=None,
        refresh_token=settings.google_refresh_token,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret,
        token_uri="https://oauth2.googleapis.com/token",
        scopes=SCOPES,
    )


def _ensure_fresh(creds: Credentials) -> Credentials:
    if not creds.valid:
        creds.refresh(Request())
    return creds


def get_service():
    return _service


def is_authenticated() -> bool:
    return _service is not None


async def connect() -> bool:
    global _service, _creds
    try:
        def _do():
            creds = _build_creds()
            creds = _ensure_fresh(creds)
            svc = build("drive", "v3", credentials=creds, cache_discovery=False)
            # Test call
            svc.files().list(pageSize=1, fields="files(id)").execute()
            return svc, creds

        svc, creds = await asyncio.to_thread(_do)
        _service = svc
        _creds = creds
        logger.info("Google Drive authenticated successfully")
        return True
    except Exception as exc:
        logger.error("Google Drive auth failed: %s", exc)
        _service = None
        return False


def _parse_gdrive_mtime(mtime_str: str | None) -> datetime:
    if not mtime_str:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(mtime_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class GDriveProvider(DriveProvider):
    def __init__(self, root_folder_id: str):
        self._root_id = root_folder_id

    def _svc(self):
        if _service is None:
            raise RuntimeError("Google Drive not authenticated")
        _ensure_fresh(_creds)
        return _service

    async def list_folder(self, path: str) -> list[dict]:
        folder_id = path if path != "" else self._root_id

        def _do():
            results = []
            page_token = None
            while True:
                resp = self._svc().files().list(
                    q=f"'{folder_id}' in parents and trashed=false",
                    fields="nextPageToken, files(id, name, mimeType)",
                    pageToken=page_token,
                ).execute()
                for f in resp.get("files", []):
                    results.append({
                        "name": f["name"],
                        "type": "folder" if f["mimeType"] == GDRIVE_FOLDER_MIME else "file",
                        "path": f["id"],
                    })
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break
            return results

        return await asyncio.to_thread(_do)

    async def walk_files(self, root: str) -> AsyncIterator[FileInfo]:
        root_id = root if root else self._root_id

        def _collect(folder_id: str, rel_prefix: str) -> list[FileInfo]:
            results = []
            page_token = None
            while True:
                try:
                    resp = self._svc().files().list(
                        q=f"'{folder_id}' in parents and trashed=false",
                        fields="nextPageToken, files(id, name, mimeType, size, modifiedTime, md5Checksum)",
                        pageToken=page_token,
                    ).execute()
                except HttpError as exc:
                    logger.warning("GDrive list error in %s: %s", folder_id, exc)
                    break

                for f in resp.get("files", []):
                    rel = f"{rel_prefix}/{f['name']}".lstrip("/")
                    if f["mimeType"] == GDRIVE_FOLDER_MIME:
                        results.extend(_collect(f["id"], rel))
                    else:
                        try:
                            results.append(FileInfo(
                                relative_path=rel,
                                size=int(f.get("size", 0) or 0),
                                modified_at=_parse_gdrive_mtime(f.get("modifiedTime")),
                                etag=f.get("md5Checksum"),
                                file_id=f["id"],
                            ))
                        except Exception as exc:
                            logger.warning("Skipping GDrive file %s: %s", rel, exc)

                page_token = resp.get("nextPageToken")
                if not page_token:
                    break
            return results

        files = await asyncio.to_thread(_collect, root_id, "")
        for f in files:
            yield f

    async def download(self, file_info: FileInfo) -> bytes:
        def _do():
            buf = io.BytesIO()
            request = self._svc().files().get_media(fileId=file_info.file_id)
            downloader = MediaIoBaseDownload(buf, request, chunksize=10 * 1024 * 1024)
            done = False
            while not done:
                _, done = downloader.next_chunk()
            return buf.getvalue()

        return await asyncio.to_thread(_do)

    async def upload(self, dest_path: str, data: bytes, modified_at: datetime | None = None) -> FileInfo:
        def _do():
            parts = dest_path.strip("/").split("/")
            filename = parts[-1]
            folder_id = self._root_id

            for folder_name in parts[:-1]:
                resp = self._svc().files().list(
                    q=f"'{folder_id}' in parents and name='{folder_name}' and mimeType='{GDRIVE_FOLDER_MIME}' and trashed=false",
                    fields="files(id)",
                ).execute()
                existing = resp.get("files", [])
                if existing:
                    folder_id = existing[0]["id"]
                else:
                    new_folder = self._svc().files().create(
                        body={"name": folder_name, "mimeType": GDRIVE_FOLDER_MIME, "parents": [folder_id]},
                        fields="id",
                    ).execute()
                    folder_id = new_folder["id"]

            # Check if file already exists
            resp = self._svc().files().list(
                q=f"'{folder_id}' in parents and name='{filename}' and trashed=false",
                fields="files(id)",
            ).execute()
            existing = resp.get("files", [])

            media = MediaIoBaseUpload(io.BytesIO(data), mimetype="application/octet-stream", resumable=True)
            if existing:
                result = self._svc().files().update(
                    fileId=existing[0]["id"],
                    media_body=media,
                    fields="id, modifiedTime, size, md5Checksum",
                ).execute()
            else:
                result = self._svc().files().create(
                    body={"name": filename, "parents": [folder_id]},
                    media_body=media,
                    fields="id, modifiedTime, size, md5Checksum",
                ).execute()

            return FileInfo(
                relative_path=dest_path,
                size=int(result.get("size", len(data)) or len(data)),
                modified_at=_parse_gdrive_mtime(result.get("modifiedTime")),
                etag=result.get("md5Checksum"),
                file_id=result["id"],
            )

        return await asyncio.to_thread(_do)

    async def delete(self, file_info: FileInfo) -> None:
        def _do():
            self._svc().files().delete(fileId=file_info.file_id).execute()

        await asyncio.to_thread(_do)


async def list_top_level_folders() -> list[dict]:
    def _do():
        if _service is None:
            return []
        resp = _service.files().list(
            q="'root' in parents and mimeType='application/vnd.google-apps.folder' and trashed=false",
            fields="files(id, name)",
            orderBy="name",
        ).execute()
        return [{"name": f["name"], "type": "folder", "path": f["id"]} for f in resp.get("files", [])]

    return await asyncio.to_thread(_do)


async def list_folder_by_id(folder_id: str) -> list[dict]:
    def _do():
        if _service is None:
            return []
        resp = _service.files().list(
            q=f"'{folder_id}' in parents and mimeType='application/vnd.google-apps.folder' and trashed=false",
            fields="files(id, name)",
            orderBy="name",
        ).execute()
        return [{"name": f["name"], "type": "folder", "path": f["id"]} for f in resp.get("files", [])]

    return await asyncio.to_thread(_do)
