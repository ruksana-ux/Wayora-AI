"""Encrypted ambient audio evidence blackbox.

Audio chunks are encrypted at rest inside ``backend/evidence_vault/`` using
``cryptography.Fernet`` when installed, with a dependency-free authenticated
HMAC-SHA256 stream cipher fallback. If ``WAYORA_EVIDENCE_KEY`` is unset, an
ephemeral per-process development key is generated automatically.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import settings
from .db import AudioEvidenceChunk

try:  # pragma: no cover - depends on host packages
    from cryptography.fernet import Fernet, InvalidToken

    HAS_CRYPTOGRAPHY = True
except Exception:  # pragma: no cover
    Fernet = None  # type: ignore[assignment]
    InvalidToken = Exception  # type: ignore[assignment,misc]
    HAS_CRYPTOGRAPHY = False

EVIDENCE_TTL_DAYS = 7
DEFAULT_CHUNK_DURATION_MS = 15_000
MAX_CHUNK_BYTES = 25 * 1024 * 1024
VAULT_DIR = Path(__file__).resolve().parent.parent / "evidence_vault"
_EPHEMERAL_KEY = secrets.token_urlsafe(48)

FERNET_PREFIX = b"WYEF1:"
STREAM_PREFIX = b"WYEF2:"
_NONCE_BYTES = 16
_TAG_BYTES = 32


def _key_bytes(key: Optional[str] = None) -> bytes:
    material = key if key is not None else (getattr(settings, "wayora_evidence_key", "") or "")
    material = material.strip()
    if not material:
        material = _EPHEMERAL_KEY
    return hashlib.sha256(material.encode("utf-8")).digest()


def using_ephemeral_key() -> bool:
    return not (getattr(settings, "wayora_evidence_key", "") or "").strip()


def _stream_keys(key_material: bytes) -> tuple[bytes, bytes]:
    enc_key = hmac.new(key_material, b"wayora-evidence-stream-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(key_material, b"wayora-evidence-stream-mac-v1", hashlib.sha256).digest()
    return enc_key, mac_key


def _xor_stream(payload: bytes, enc_key: bytes, nonce: bytes) -> bytes:
    out = bytearray(len(payload))
    counter = 0
    offset = 0
    while offset < len(payload):
        block = hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        take = min(len(block), len(payload) - offset)
        for i in range(take):
            out[offset + i] = payload[offset + i] ^ block[i]
        offset += take
        counter += 1
    return bytes(out)


def _encrypt_stream(data: bytes, key: Optional[str] = None) -> bytes:
    enc_key, mac_key = _stream_keys(_key_bytes(key))
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext = _xor_stream(data, enc_key, nonce)
    tag = hmac.new(mac_key, STREAM_PREFIX + nonce + ciphertext, hashlib.sha256).digest()
    return STREAM_PREFIX + base64.urlsafe_b64encode(nonce + ciphertext + tag)


def _decrypt_stream(blob: bytes, key: Optional[str] = None) -> bytes:
    raw = base64.urlsafe_b64decode(blob[len(STREAM_PREFIX) :])
    if len(raw) < _NONCE_BYTES + _TAG_BYTES:
        raise ValueError("Encrypted audio evidence payload is truncated")
    nonce = raw[:_NONCE_BYTES]
    ciphertext = raw[_NONCE_BYTES:-_TAG_BYTES]
    tag = raw[-_TAG_BYTES:]
    enc_key, mac_key = _stream_keys(_key_bytes(key))
    expected = hmac.new(mac_key, STREAM_PREFIX + nonce + ciphertext, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expected):
        raise ValueError("Encrypted audio evidence failed integrity check")
    return _xor_stream(ciphertext, enc_key, nonce)


def encrypt_bytes_fallback(data: bytes, key: Optional[str] = None) -> bytes:
    """Explicit stdlib HMAC-SHA256 stream encryption helper (also used in tests)."""
    return _encrypt_stream(data, key)


def decrypt_bytes_fallback(blob: bytes, key: Optional[str] = None) -> bytes:
    return _decrypt_stream(blob, key)


def encrypt_bytes(data: bytes, key: Optional[str] = None) -> bytes:
    if HAS_CRYPTOGRAPHY and Fernet is not None:
        fernet = Fernet(base64.urlsafe_b64encode(_key_bytes(key)))
        return FERNET_PREFIX + fernet.encrypt(data)
    return encrypt_bytes_fallback(data, key)


def decrypt_bytes(blob: bytes, key: Optional[str] = None) -> bytes:
    if blob.startswith(FERNET_PREFIX):
        if not HAS_CRYPTOGRAPHY or Fernet is None:
            raise ValueError("cryptography package is required to decrypt Fernet evidence chunks")
        fernet = Fernet(base64.urlsafe_b64encode(_key_bytes(key)))
        try:
            return fernet.decrypt(blob[len(FERNET_PREFIX) :])
        except InvalidToken as exc:
            raise ValueError("Encrypted audio evidence failed integrity check") from exc
    if blob.startswith(STREAM_PREFIX):
        return decrypt_bytes_fallback(blob, key)
    raise ValueError("Unrecognized encrypted audio evidence format")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


sha256_checksum = sha256_hex


def chunk_file_path(chunk_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", chunk_id)
    return Path(VAULT_DIR) / f"{safe}.enc"


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _as_utc(value).isoformat()


def unlink_evidence_paths(paths: list[Path]) -> int:
    removed = 0
    for path in paths:
        try:
            if path.exists():
                path.unlink()
                removed += 1
        except OSError:
            continue
    return removed


def serialize_chunk(chunk: AudioEvidenceChunk) -> dict[str, Any]:
    return {
        "chunk_id": chunk.chunk_id,
        "trip_id": chunk.trip_id,
        "sequence_num": chunk.sequence_num,
        "sha256_checksum": chunk.sha256_checksum,
        "created_at": _iso(chunk.created_at),
        "expires_at": _iso(chunk.expires_at),
        "ttl_days": EVIDENCE_TTL_DAYS,
        "duration_ms": chunk.duration_ms,
        "content_type": chunk.content_type,
        "byte_size": chunk.byte_size,
        "encryption": chunk.encryption,
        "stored": True,
        "encrypted": True,
    }


async def _next_sequence_num(db: AsyncSession, trip_id: str) -> int:
    current = (
        await db.execute(
            select(func.max(AudioEvidenceChunk.sequence_num)).where(
                AudioEvidenceChunk.trip_id == trip_id
            )
        )
    ).scalar_one_or_none()
    return int(current or 0) + 1


async def store_audio_chunk(
    db: AsyncSession,
    *,
    trip_id: str,
    audio_bytes: bytes,
    sequence_num: Optional[int] = None,
    duration_ms: int = DEFAULT_CHUNK_DURATION_MS,
    content_type: str = "audio/m4a",
    created_at: Optional[datetime] = None,
) -> AudioEvidenceChunk:
    if not audio_bytes:
        raise ValueError("Audio chunk must not be empty")
    if len(audio_bytes) > MAX_CHUNK_BYTES:
        raise ValueError("Audio chunk exceeds the 25 MB maximum size")

    now = _as_utc(created_at) if created_at else datetime.now(timezone.utc)
    seq = int(sequence_num) if sequence_num is not None else await _next_sequence_num(db, trip_id)
    chunk_id = f"evc-{uuid.uuid4().hex}"
    checksum = sha256_hex(audio_bytes)
    encrypted = encrypt_bytes(audio_bytes)
    path = chunk_file_path(chunk_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encrypted)

    chunk = AudioEvidenceChunk(
        chunk_id=chunk_id,
        trip_id=trip_id,
        sequence_num=seq,
        sha256_checksum=checksum,
        content_type=(content_type or "audio/m4a").split(";")[0].strip()[:80] or "audio/m4a",
        byte_size=len(audio_bytes),
        duration_ms=int(duration_ms),
        encryption="fernet" if encrypted.startswith(FERNET_PREFIX) else "hmac-sha256-stream",
        created_at=now,
        expires_at=now + timedelta(days=EVIDENCE_TTL_DAYS),
    )
    try:
        db.add(chunk)
        await db.commit()
        await db.refresh(chunk)
    except Exception:
        path.unlink(missing_ok=True)
        await db.rollback()
        raise
    return chunk


async def purge_expired_chunks(
    db: AsyncSession,
    *,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    now_dt = _as_utc(now) if now else datetime.now(timezone.utc)
    rows = list((await db.execute(select(AudioEvidenceChunk))).scalars().all())
    expired = [row for row in rows if _as_utc(row.expires_at) <= now_dt]
    if not expired:
        return {
            "deleted_chunks": 0,
            "deleted_files": 0,
            "purged_chunk_ids": [],
            "expired_before": now_dt.isoformat(),
            "ttl_days": EVIDENCE_TTL_DAYS,
        }
    ids = [row.chunk_id for row in expired]
    paths = [chunk_file_path(chunk_id) for chunk_id in ids]
    await db.execute(delete(AudioEvidenceChunk).where(AudioEvidenceChunk.chunk_id.in_(ids)))
    await db.commit()
    deleted_files = unlink_evidence_paths(paths)
    return {
        "deleted_chunks": len(ids),
        "deleted_files": deleted_files,
        "purged_chunk_ids": ids,
        "expired_before": now_dt.isoformat(),
        "ttl_days": EVIDENCE_TTL_DAYS,
    }


async def delete_chunks_for_trips(
    db: AsyncSession,
    trip_ids: list[str],
) -> tuple[int, list[Path]]:
    """Delete metadata rows for trips (caller commits) and return files to unlink."""
    if not trip_ids:
        return 0, []
    rows = list(
        (
            await db.execute(
                select(AudioEvidenceChunk).where(AudioEvidenceChunk.trip_id.in_(trip_ids))
            )
        )
        .scalars()
        .all()
    )
    if not rows:
        return 0, []
    ids = [row.chunk_id for row in rows]
    paths = [chunk_file_path(chunk_id) for chunk_id in ids]
    await db.execute(delete(AudioEvidenceChunk).where(AudioEvidenceChunk.chunk_id.in_(ids)))
    return len(ids), paths
