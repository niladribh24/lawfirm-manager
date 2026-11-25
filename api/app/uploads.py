"""Upload checks and text extraction for POST /cases/{id}/documents.

Layer-2 rules: max size, allowed extension AND matching magic bytes, sanitised filename,
non-empty extractable text. The original binary is not stored - the DB keeps the extracted
text (D7, document.content_text) - see docs/decisions.md.
"""
from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from xml.etree import ElementTree

from fastapi import UploadFile, status
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from .errors import ApiError

ALLOWED = {"pdf", "docx", "txt"}
_CHUNK = 1024 * 1024


def sanitize_filename(name: str | None) -> str:
    name = (name or "upload").replace("\\", "/").rsplit("/", 1)[-1]          # drop any path
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "upload"
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    stem = stem[:80] or "upload"
    return f"{stem}.{ext.lower()}" if ext else stem


def read_limited(file: UploadFile, max_bytes: int) -> bytes:
    buf = bytearray()
    while chunk := file.file.read(_CHUNK):
        buf += chunk
        if len(buf) > max_bytes:
            raise ApiError(413, "payload_too_large",
                           f"File exceeds the {max_bytes // (1024 * 1024)} MB limit", field="file")
    if not buf:
        raise ApiError(422, "empty_file", "The uploaded file is empty", field="file")
    return bytes(buf)


def detect_format(filename: str, data: bytes) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED:
        raise ApiError(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "unsupported_media_type",
                       f"Only .pdf, .docx and .txt files are accepted (got '.{ext or '?'}')", field="file")
    ok = {
        "pdf": data.startswith(b"%PDF-"),
        "docx": data.startswith(b"PK\x03\x04") and _is_docx(data),
        "txt": b"\x00" not in data[:8192] and _is_text(data),
    }[ext]
    if not ok:
        raise ApiError(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "content_mismatch",
                       f"File content does not match its .{ext} extension", field="file")
    return ext


def _is_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return "word/document.xml" in z.namelist()
    except zipfile.BadZipFile:
        return False


def _is_text(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def extract_text(fmt: str, data: bytes) -> str:
    try:
        if fmt == "txt":
            text = data.decode("utf-8")
        elif fmt == "pdf":
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ApiError(422, "encrypted_pdf", "Encrypted PDFs are not accepted", field="file")
            text = "\n".join((p.extract_text() or "") for p in reader.pages)
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                root = ElementTree.fromstring(z.read("word/document.xml"))
            w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
            text = "\n".join("".join(t.text or "" for t in p.iter(f"{w}t")) for p in root.iter(f"{w}p"))
    except ApiError:
        raise
    except (PdfReadError, zipfile.BadZipFile, ElementTree.ParseError, KeyError, ValueError) as exc:
        raise ApiError(422, "unreadable_file", f"Could not read the {fmt} file: {type(exc).__name__}", field="file") from None
    text = text.replace("\x00", "").replace("\r\n", "\n").strip()
    if not text:
        raise ApiError(422, "no_text", "No text could be extracted (scanned image? run OCR first)", field="file")
    return text
