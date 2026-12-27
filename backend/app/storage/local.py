"""Private local PDF storage with type, size, and content validation."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core.exceptions import PDFExtractionError, StorageValidationError
from app.core.logging import get_logger
from app.pipelines.pdf_extraction import ExtractedBook, extract_pdf

_LOGGER = get_logger("storage.local")

_ALLOWED_CONTENT_TYPES = {
    "",
    "application/pdf",
    "application/x-pdf",
    "application/octet-stream",
}
_CHUNK_SIZE = 64 * 1024


@dataclass(frozen=True)
class StoredFileMetadata:
    """Validated and privately persisted PDF file metadata."""

    storage_key: str
    absolute_path: Path
    original_filename: str
    file_size_bytes: int
    file_sha256: str
    extracted_book: ExtractedBook


class PrivateLocalStorage:
    """Stores uploaded PDFs outside public static roots with strict validation and cleanup."""

    def __init__(self, base_dir: str | Path, max_upload_bytes: int) -> None:
        self._base_dir = Path(base_dir).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._max_upload_bytes = max_upload_bytes

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    def resolve_path(self, storage_key: str) -> Path:
        """Resolve a relative storage_key safely inside base_dir."""
        candidate = (self._base_dir / storage_key).resolve()
        if not candidate.is_relative_to(self._base_dir):
            raise StorageValidationError("Invalid storage key path traversal attempt.")
        return candidate

    def validate_and_store_pdf(
        self,
        *,
        file_stream: BinaryIO,
        filename: str | None,
        content_type: str | None,
        user_id: uuid.UUID,
    ) -> StoredFileMetadata:
        """Validate file type, size, and PDF content, then store privately."""
        safe_name = Path(filename or "").name.strip()
        if not safe_name or not safe_name.lower().endswith(".pdf"):
            raise StorageValidationError("Only .pdf files are supported.")

        normalized_ct = (content_type or "").split(";")[0].strip().lower()
        if normalized_ct not in _ALLOWED_CONTENT_TYPES:
            raise StorageValidationError(
                f"Invalid file MIME type {content_type!r}; expected application/pdf."
            )

        storage_key = f"books/{user_id}/{uuid.uuid4()}.pdf"
        dest_path = self.resolve_path(storage_key)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        total_bytes = 0
        sha256 = hashlib.sha256()
        first_chunk = b""

        try:
            with dest_path.open("wb") as out_file:
                while True:
                    chunk = file_stream.read(_CHUNK_SIZE)
                    if not chunk:
                        break
                    if total_bytes == 0:
                        first_chunk = chunk[:1024]
                    total_bytes += len(chunk)
                    if total_bytes > self._max_upload_bytes:
                        raise StorageValidationError(
                            f"PDF exceeds maximum allowed size of "
                            f"{self._max_upload_bytes // (1024 * 1024)} MB."
                        )
                    sha256.update(chunk)
                    out_file.write(chunk)

            if total_bytes == 0:
                raise StorageValidationError("Uploaded PDF file is empty.")

            if b"%PDF-" not in first_chunk:
                raise StorageValidationError(
                    "Invalid PDF content: missing %PDF- file signature."
                )

            try:
                extracted = extract_pdf(dest_path)
            except PDFExtractionError as exc:
                raise StorageValidationError(f"Invalid or unreadable PDF content: {exc}") from exc

            return StoredFileMetadata(
                storage_key=storage_key,
                absolute_path=dest_path,
                original_filename=safe_name,
                file_size_bytes=total_bytes,
                file_sha256=sha256.hexdigest(),
                extracted_book=extracted,
            )
        except Exception:
            self.delete_file(storage_key)
            raise

    def delete_file(self, storage_key: str) -> bool:
        """Delete a stored PDF and prune empty user directory if applicable."""
        if not storage_key:
            return False
        try:
            target = self.resolve_path(storage_key)
        except StorageValidationError:
            return False

        deleted = False
        if target.exists() and target.is_file():
            target.unlink()
            deleted = True
            _LOGGER.info("Deleted private PDF file at %s", storage_key)

        parent = target.parent
        books_root = self._base_dir / "books"
        if parent != self._base_dir and parent != books_root and parent.exists():
            try:
                if not any(parent.iterdir()):
                    parent.rmdir()
            except OSError:
                pass
        return deleted
