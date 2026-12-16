"""Plate text normalization shared by corpus ingestion and metrics."""

from __future__ import annotations

import re
from typing import Final

CYRILLIC_TO_LATIN: Final[dict] = {
    "А": "A",
    "В": "B",
    "Е": "E",
    "І": "I",
    "К": "K",
    "М": "M",
    "Н": "H",
    "О": "O",
    "Р": "P",
    "С": "C",
    "Т": "T",
    "У": "Y",
    "Х": "X",
}

_NON_PLATE_CHARS = re.compile(r"[^A-Z0-9]")


def normalize_plate(text: str) -> str:
    """Normalize a plate annotation or OCR string to canonical A-Z/0-9 form.

    - uppercases input;
    - maps Cyrillic visual lookalikes to Latin;
    - removes spaces, hyphens, punctuation and any remaining non-plate chars.
    """
    if not text:
        return ""
    upper = str(text).strip().upper()
    mapped = "".join(CYRILLIC_TO_LATIN.get(char, char) for char in upper)
    return _NON_PLATE_CHARS.sub("", mapped)
