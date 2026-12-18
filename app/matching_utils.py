"""Normalisation and similarity helpers shared by providers and the matcher."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

FUZZY_MIN_SIMILARITY = 0.55
NAME_MATCH_SIMILARITY = 0.90


def normalize_name(value: str | None) -> str:
    if not value:
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold()
    # Apostrophes are removed so "Professor's" == "Professors".
    text = re.sub(r"['’‘`]", "", text)
    text = re.sub(r"[–—_/\\-]+", " ", text)
    text = re.sub(r"[^\w\s]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split())


def _token_sort(text: str) -> str:
    return " ".join(sorted(text.split()))


def name_similarity(a: str | None, b: str | None) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = SequenceMatcher(None, na, nb).ratio()
    if " " in na or " " in nb:
        ratio = max(ratio, SequenceMatcher(None, _token_sort(na), _token_sort(nb)).ratio())
    return ratio


def names_match(a: str | None, b: str | None) -> bool:
    return name_similarity(a, b) >= NAME_MATCH_SIMILARITY


def normalize_number(value: str | None) -> str:
    if value is None:
        return ""
    text = str(value).strip().upper()
    if "/" in text:
        # "076/198" -> "076"; collector numbers are compared by their first part.
        text = text.split("/", 1)[0]
    if text.isdigit():
        return str(int(text))
    # Strip leading zeros in each run of digits ("TG01" -> "TG1").
    text = re.sub(r"(?<![0-9])0+(\d)", r"\1", text)
    return text


def normalize_code(value: str | None) -> str:
    return (value or "").strip().upper()


def numbers_match(a: str | None, b: str | None) -> bool:
    na, nb = normalize_number(a), normalize_number(b)
    return bool(na) and na == nb


def codes_match(a: str | None, b: str | None) -> bool:
    na, nb = normalize_code(a), normalize_code(b)
    return bool(na) and na == nb


def normalize_supertype(value: str | None) -> str | None:
    """Map provider supertype strings (English / Chinese) to our categories."""
    text = (value or "").strip().casefold()
    if not text:
        return None
    if text.startswith("pok") or "宝可梦" in text or text.startswith("神奇宝贝"):
        return "pokemon"
    if text.startswith("trainer") or "训练家" in text:
        return "trainer"
    if text.startswith("energy") or "能量" in text:
        return "energy"
    return None
