from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime
from typing import AsyncIterator, IO


@dataclass
class FileInfo:
    relative_path: str
    size: int
    modified_at: datetime
    etag: str | None = None
    file_id: str | None = None


class DriveProvider(ABC):
    @abstractmethod
    async def list_folder(self, path: str) -> list[dict]:
        """List immediate children (folders + files) at path. Returns dicts with name, type, path/id."""

    @abstractmethod
    async def walk_files(self, root: str) -> AsyncIterator[FileInfo]:
        """Recursively yield FileInfo for every file under root."""

    @abstractmethod
    async def download(self, file_info: FileInfo) -> bytes:
        """Download file content and return bytes."""

    @abstractmethod
    async def upload(self, dest_path: str, data: bytes, modified_at: datetime | None = None) -> FileInfo:
        """Upload bytes to dest_path, creating intermediate folders as needed."""

    @abstractmethod
    async def delete(self, file_info: FileInfo) -> None:
        """Delete a file."""
