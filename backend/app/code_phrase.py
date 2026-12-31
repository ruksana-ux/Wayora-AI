"""Discreet voice code-phrase normalization, hashing, and matching helpers.

The raw code phrase is never persisted on the server. A per-user random salt and
SHA-256 digest are stored instead, together with the normalized word count so a
continuous speech transcript can be checked with contiguous n-gram windows.
"""

import hashlib
import hmac
import re
import secrets
import unicodedata
from dataclasses import dataclass
from typing import Optional

DEFAULT_CODE_PHRASE = "remind me to water the plants"
DEFAULT_CODE_PHRASE_NORMALIZED = "remind me to water the plants"
MIN_CODE_PHRASE_CHARS = 6
MAX_CODE_PHRASE_CHARS = 160
MIN_CODE_PHRASE_WORDS = 2
MAX_CODE_PHRASE_WORDS = 16


def normalize_code_phrase(value: str) -> str:
    """Lowercase, strip punctuation, collapse whitespace, and normalize unicode."""
    text = unicodedata.normalize("NFKC", value or "").lower()
    text = re.sub(r"[_\W]+", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def validate_code_phrase(value: str) -> str:
    """Validate and normalize a user-configured code phrase."""
    normalized = normalize_code_phrase(value)
    if len(normalized) < MIN_CODE_PHRASE_CHARS:
        raise ValueError(
            f"Code phrase must contain at least {MIN_CODE_PHRASE_CHARS} characters "
            "and two words"
        )
    if len(normalized) > MAX_CODE_PHRASE_CHARS:
        raise ValueError(
            f"Code phrase must be at most {MAX_CODE_PHRASE_CHARS} characters"
        )
    words = normalized.split()
    if len(words) < MIN_CODE_PHRASE_WORDS:
        raise ValueError("Code phrase must contain at least two words")
    if len(words) > MAX_CODE_PHRASE_WORDS:
        raise ValueError(
            f"Code phrase must contain at most {MAX_CODE_PHRASE_WORDS} words"
        )
    return normalized


def new_code_phrase_salt() -> str:
    return secrets.token_hex(16)


def hash_code_phrase(normalized_phrase: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{normalized_phrase}".encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CodePhraseRecord:
    phrase_hash: str
    salt: str
    word_count: int


def build_code_phrase_record(normalized_phrase: str) -> CodePhraseRecord:
    salt = new_code_phrase_salt()
    words = normalized_phrase.split()
    return CodePhraseRecord(
        phrase_hash=hash_code_phrase(normalized_phrase, salt),
        salt=salt,
        word_count=len(words),
    )


def default_word_count() -> int:
    return len(DEFAULT_CODE_PHRASE_NORMALIZED.split())


def transcript_matches_code_phrase(
    transcript: str,
    record: Optional[CodePhraseRecord] = None,
    *,
    default_phrase: str = DEFAULT_CODE_PHRASE,
) -> bool:
    """Return True when the transcript contains the configured phrase.

    Matching is case-insensitive, punctuation-insensitive, and works as a
    contiguous word-window substring check so surrounding chatter does not
    prevent a match. When a stored record is present only hashed windows are
    compared; otherwise the documented default phrase is used.
    """
    normalized_transcript = normalize_code_phrase(transcript)
    if not normalized_transcript:
        return False

    if record is None or record.word_count <= 0:
        default_normalized = normalize_code_phrase(default_phrase)
        if not default_normalized:
            return False
        return f" {default_normalized} " in f" {normalized_transcript} "

    words = normalized_transcript.split()
    window = record.word_count
    if len(words) < window:
        return False
    for index in range(0, len(words) - window + 1):
        candidate = " ".join(words[index : index + window])
        candidate_hash = hash_code_phrase(candidate, record.salt)
        if hmac.compare_digest(candidate_hash, record.phrase_hash):
            return True
    return False
