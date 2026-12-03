"""Detect the real type of an uploaded file from its first bytes ("magic numbers").

The Content-Type header and the extension come from the client and can lie (an .exe renamed to .jpg).
Only types from this allowlist are accepted, and the detected type is what gets stored and served.
"""

import re
import unicodedata
from pathlib import PurePath

HEAD_SIZE = 64

_OFFICE_ZIP = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}
_OFFICE_LEGACY = {
    ".doc": "application/msword",
    ".xls": "application/vnd.ms-excel",
    ".ppt": "application/vnd.ms-powerpoint",
}
_TEXT = {".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"}
_HEIF_BRANDS = {b"heic", b"heix", b"heif", b"mif1", b"msf1"}


def _looks_like_text(head: bytes) -> bool:
    if b"\x00" in head:
        return False
    try:
        head.decode("utf-8")
    except UnicodeDecodeError as exc:
        return exc.start >= len(head) - 3  # a multi-byte character cut by the HEAD_SIZE boundary
    return True


def detect_content_type(head: bytes, filename: str) -> str | None:
    """Returns the MIME type, or None when the file is not in the allowlist."""
    ext = PurePath(filename).suffix.lower()
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[4:8] == b"ftyp" and head[8:12] in _HEIF_BRANDS:
        return "image/heic"
    if head.startswith(b"%PDF-"):
        return "application/pdf"
    if head.startswith(b"PK\x03\x04") and ext in _OFFICE_ZIP:
        return _OFFICE_ZIP[ext]
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1") and ext in _OFFICE_LEGACY:
        return _OFFICE_LEGACY[ext]
    if ext in _TEXT and head and _looks_like_text(head):
        return _TEXT[ext]
    return None


def safe_file_name(name: str | None, fallback: str = "file") -> str:
    """Display name only (never used as a path): no directories, control characters or huge lengths."""
    name = PurePath((name or "").replace("\\", "/")).name
    name = "".join(ch for ch in unicodedata.normalize("NFC", name) if unicodedata.category(ch)[0] != "C")
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:255] or fallback
