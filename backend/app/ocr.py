"""Indian vehicle registration plate OCR and normalization.

Uses Pillow + pytesseract when installed and a Tesseract binary is available.
A deterministic regex/heuristic extractor always runs, so tests and CI work
without system OCR packages.
"""

from __future__ import annotations

import io
import re
from typing import Any, Optional

STATE_CODES: dict[str, str] = {
    "AN": "Andaman and Nicobar Islands",
    "AP": "Andhra Pradesh",
    "AR": "Arunachal Pradesh",
    "AS": "Assam",
    "BR": "Bihar",
    "CG": "Chhattisgarh",
    "CH": "Chandigarh",
    "DD": "Daman and Diu",
    "DH": "Dadra and Nagar Haveli and Daman and Diu",
    "DL": "Delhi",
    "DN": "Dadra and Nagar Haveli",
    "GA": "Goa",
    "GJ": "Gujarat",
    "HP": "Himachal Pradesh",
    "HR": "Haryana",
    "JH": "Jharkhand",
    "JK": "Jammu and Kashmir",
    "KA": "Karnataka",
    "KL": "Kerala",
    "LA": "Ladakh",
    "LD": "Lakshadweep",
    "MH": "Maharashtra",
    "ML": "Meghalaya",
    "MN": "Manipur",
    "MP": "Madhya Pradesh",
    "MZ": "Mizoram",
    "NL": "Nagaland",
    "OD": "Odisha",
    "OR": "Odisha (legacy OR)",
    "PB": "Punjab",
    "PY": "Puducherry",
    "RJ": "Rajasthan",
    "SK": "Sikkim",
    "TG": "Telangana",
    "TN": "Tamil Nadu",
    "TR": "Tripura",
    "TS": "Telangana (TS)",
    "UA": "Uttarakhand (legacy UA)",
    "UK": "Uttarakhand",
    "UP": "Uttar Pradesh",
    "WB": "West Bengal",
}
BH_STATE_NAME = "Bharat Series (BH)"

_DIGIT_FIX = str.maketrans(
    {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "T": "1", "Z": "2", "S": "5", "G": "6", "B": "8"}
)
_LETTER_FIX = str.maketrans(
    {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G", "4": "A", "7": "T"}
)


def _fix_letters(value: str) -> Optional[str]:
    out: list[str] = []
    for ch in value.upper():
        if "A" <= ch <= "Z":
            out.append(ch)
        elif ch in "0123456789":
            mapped = ch.translate(_LETTER_FIX)
            if mapped == ch:
                return None
            out.append(mapped)
        else:
            return None
    return "".join(out)


def _fix_digits(value: str) -> Optional[str]:
    out: list[str] = []
    for ch in value.upper():
        if "0" <= ch <= "9":
            out.append(ch)
        elif ch in "OQDILTZSGB":
            mapped = ch.translate(_DIGIT_FIX)
            if not ("0" <= mapped <= "9"):
                return None
            out.append(mapped)
        else:
            return None
    return "".join(out)


def _substitutions(original: str, fixed: str) -> int:
    return sum(1 for a, b in zip(original.upper(), fixed) if a != b)


def _parse_bh(compact: str) -> Optional[dict[str, Any]]:
    compact = compact.upper()
    if len(compact) not in (9, 10):
        return None
    middle = _fix_letters(compact[2:4])
    if middle != "BH":
        return None
    year = _fix_digits(compact[:2])
    number = _fix_digits(compact[4:8])
    suffix = _fix_letters(compact[8:])
    if not year or not number or not suffix or len(suffix) not in (1, 2):
        return None
    if not 20 <= int(year) <= 39:
        return None
    return {
        "normalized_plate": f"{year}-BH-{number}-{suffix}",
        "format": "bharat_series",
        "state_code": "BH",
        "state_name": BH_STATE_NAME,
        "year": year,
        "number": number,
        "suffix": suffix,
        "substitutions": _substitutions(compact[:2], year)
        + _substitutions(compact[2:4], middle)
        + _substitutions(compact[4:8], number)
        + _substitutions(compact[8:], suffix),
    }


def _parse_standard(compact: str) -> Optional[dict[str, Any]]:
    compact = compact.upper()
    if not 6 <= len(compact) <= 11:
        return None
    state = _fix_letters(compact[:2])
    if not state or state not in STATE_CODES:
        return None
    rest = compact[2:]
    best: Optional[tuple[int, int, int, dict[str, Any]]] = None
    for district_len in (2, 1):
        if len(rest) <= district_len + 1:
            continue
        district_raw = rest[:district_len]
        district = _fix_digits(district_raw)
        if not district:
            continue
        after = rest[district_len:]
        for series_len in (1, 2, 3):
            number_len = len(after) - series_len
            if number_len < 1 or number_len > 4:
                continue
            series_raw = after[:series_len]
            number_raw = after[series_len:]
            series = _fix_letters(series_raw)
            number = _fix_digits(number_raw)
            if not series or not number:
                continue
            substitutions = (
                _substitutions(compact[:2], state)
                + _substitutions(district_raw, district)
                + _substitutions(series_raw, series)
                + _substitutions(number_raw, number)
            )
            penalties = substitutions
            if district_len != 2:
                penalties += 4
            if number_len != 4:
                penalties += 2
            if series_len == 2:
                penalties -= 1
            canonical = f"{state}-{district.zfill(2)}-{series}-{number.zfill(4)}"
            detail = {
                "normalized_plate": canonical,
                "format": "standard",
                "state_code": state,
                "state_name": STATE_CODES[state],
                "district": district.zfill(2),
                "series": series,
                "number": number.zfill(4),
                "substitutions": substitutions,
            }
            score = (penalties, abs(series_len - 2), substitutions)
            if best is None or score < best[:3]:
                best = (penalties, abs(series_len - 2), substitutions, detail)
    return best[3] if best else None


def _parse_compact(compact: str) -> Optional[dict[str, Any]]:
    compact = re.sub(r"[^A-Z0-9]", "", compact.upper())
    if not compact:
        return None
    bh = _parse_bh(compact)
    if bh:
        return bh
    return _parse_standard(compact)


def normalize_plate(text: str) -> Optional[dict[str, Any]]:
    """Normalize one plate string into canonical form, or return None."""
    if not isinstance(text, str) or not text.strip():
        return None
    candidates = extract_plate_candidates(text)
    return candidates[0] if candidates else None


def extract_plate_candidates(raw_text: str) -> list[dict[str, Any]]:
    """Extract normalized plate details from noisy OCR text, best candidate first."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        return []
    tokens = re.findall(r"[A-Z0-9]+", raw_text.upper())
    found: list[tuple[int, int, int, dict[str, Any]]] = []
    seen_positions: set[tuple[int, int]] = set()

    for start in range(len(tokens)):
        for width in range(1, min(5, len(tokens) - start) + 1):
            joined = "".join(tokens[start : start + width])
            if not 8 <= len(joined) <= 11:
                continue
            parsed = _parse_compact(joined)
            if not parsed:
                continue
            key = (start, width)
            if key in seen_positions:
                continue
            seen_positions.add(key)
            score = int(parsed.get("substitutions", 0)) + (width - 1)
            found.append((score, start, width, parsed))

    # OCR occasionally glues a label or border character onto a compact plate.
    for token in tokens:
        if len(token) <= 11:
            continue
        for width in range(8, 12):
            for start in range(0, len(token) - width + 1):
                parsed = _parse_compact(token[start : start + width])
                if not parsed:
                    continue
                score = int(parsed.get("substitutions", 0)) + 3
                found.append((score, start, width, parsed))

    found.sort(key=lambda item: (item[0], item[1], -item[2]))
    candidates: list[dict[str, Any]] = []
    seen_plates: set[str] = set()
    for _score, _start, _width, parsed in found:
        plate = parsed["normalized_plate"]
        if plate in seen_plates:
            continue
        seen_plates.add(plate)
        candidates.append(parsed)
    return candidates


def analyze_plate_text(raw_text: str) -> dict[str, Any]:
    details = extract_plate_candidates(raw_text)
    candidates = [item["normalized_plate"] for item in details]
    if details:
        best = details[0]
        return {
            "valid": True,
            "normalized_plate": best["normalized_plate"],
            "plate": best["normalized_plate"],
            "format": best["format"],
            "state_code": best["state_code"],
            "state_name": best["state_name"],
            "raw_text": raw_text,
            "candidates": candidates,
            "message": "Indian vehicle registration number verified and normalized.",
        }
    return {
        "valid": False,
        "normalized_plate": None,
        "plate": None,
        "format": None,
        "state_code": None,
        "state_name": None,
        "raw_text": raw_text,
        "candidates": [],
        "message": "No valid Indian vehicle registration number detected.",
    }


def _printable_text_from_bytes(data: bytes) -> str:
    runs = re.findall(rb"[\x20-\x7E]{4,}", data[:2_000_000])
    return " ".join(run.decode("ascii", errors="ignore") for run in runs[:200]).strip()


def _ocr_image_text(image_bytes: bytes) -> tuple[str, str, bool]:
    """Return (text, engine, used_ocr). Never raises for missing OCR tooling."""
    try:
        from PIL import Image, ImageOps
        import pytesseract
    except Exception:
        return "", "deterministic_regex_fallback", False
    try:
        image = Image.open(io.BytesIO(image_bytes))
        image = ImageOps.exif_transpose(image)
        gray = image.convert("L")
        if max(gray.size) < 1600:
            gray = gray.resize((gray.width * 2, gray.height * 2))
        text = pytesseract.image_to_string(gray, config="--psm 11") or ""
        if not extract_plate_candidates(text):
            alt = pytesseract.image_to_string(gray, config="--psm 7") or ""
            if alt.strip():
                text = (text + "\n" + alt).strip()
        return text.strip(), "pytesseract+pillow", True
    except Exception:
        return "", "deterministic_regex_fallback", False


def recognize_plate(
    image_bytes: Optional[bytes] = None,
    text: Optional[str] = None,
) -> dict[str, Any]:
    """Run OCR (when an image is supplied) and always finish with normalization."""
    if not image_bytes and not (text and text.strip()):
        raise ValueError("image_bytes or text is required")

    raw_text = ""
    engine = "deterministic_text_heuristic"
    used_ocr = False
    fallback_used = False

    if image_bytes:
        ocr_text, engine, used_ocr = _ocr_image_text(image_bytes)
        raw_text = ocr_text
        if not extract_plate_candidates(ocr_text):
            fallback_used = True
            printable = _printable_text_from_bytes(image_bytes)
            if printable:
                raw_text = (raw_text + "\n" + printable).strip() if raw_text else printable
                engine = (
                    "pytesseract+pillow+byte_fallback"
                    if used_ocr
                    else "deterministic_byte_fallback"
                )
        if not extract_plate_candidates(raw_text) and text and text.strip():
            raw_text = (raw_text + "\n" + text.strip()).strip() if raw_text else text.strip()
            if not used_ocr:
                engine = "deterministic_text_heuristic"
    elif text:
        raw_text = text.strip()
        if not extract_plate_candidates(raw_text):
            fallback_used = True

    analysis = analyze_plate_text(raw_text[:4000])
    analysis["engine"] = engine
    analysis["used_ocr"] = used_ocr
    analysis["fallback_used"] = fallback_used
    if image_bytes and not analysis["valid"] and not (text and text.strip()):
        analysis["message"] = "No valid Indian vehicle registration number detected in the supplied image."
    return analysis
