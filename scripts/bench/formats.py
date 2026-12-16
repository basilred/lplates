"""Declarative plate-format registry with ranked country hypotheses."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence

from common import BENCH_DIR, load_yaml
from normalize import normalize_plate


class FormatRegistry:
    def __init__(self, config: Dict[str, Any]) -> None:
        self._config = config
        self._compiled: Dict[str, List[re.Pattern]] = {}
        self._meta: Dict[str, Dict[str, Any]] = {}
        for country, spec in config.get("countries", {}).items():
            self._meta[country] = spec
            self._compiled[country] = [
                re.compile(pattern) for pattern in spec.get("patterns", [])
            ]

    @property
    def countries(self) -> List[str]:
        return list(self._compiled.keys())

    def to_dict(self) -> Dict[str, Any]:
        return self._config

    def matches(self, text: str, country: Optional[str] = None) -> bool:
        normalized = normalize_plate(text)
        if not normalized:
            return False
        targets = [country] if country else list(self._compiled.keys())
        for target in targets:
            spec = self._meta.get(target, {})
            min_len = spec.get("minLength")
            max_len = spec.get("maxLength")
            if min_len is not None and len(normalized) < min_len:
                continue
            if max_len is not None and len(normalized) > max_len:
                continue
            if any(pattern.match(normalized) for pattern in self._compiled.get(target, [])):
                return True
        return False

    def parse_region(self, text: str, country: str) -> Optional[str]:
        """Extract the region code using the same conventions as plateParser.ts."""
        normalized = normalize_plate(text)
        if country == "ru":
            patterns = [
                r"^[ABEKMHOPCTYX]\d{3}[ABEKMHOPCTYX]{2}(\d{2,3})$",
                r"^[ABEKMHOPCTYX]{2}\d{4}(\d{2,3})$",
                r"^\d{4}[ABEKMHOPCTYX]{2}(\d{2,3})$",
                r"^[ABEKMHOPCTYX]{2}\d{3}(\d{2})$",
                r"^[ABEKMHOPCTYX]\d{4}(\d{2})$",
                r"^[ABEKMHOPCTYX]{2}\d{3}[ABEKMHOPCTYX](\d{2})$",
            ]
            for pattern in patterns:
                match = re.match(pattern, normalized)
                if match:
                    return match.group(1)
        elif country == "ua":
            match = re.match(r"^([A-Z]{2})\d{4}[A-Z]{2}$", normalized)
            if match:
                return match.group(1)
        elif country == "cz":
            match = re.match(r"^\d([A-Z])[\dA-Z]\d{4}$", normalized)
            if match:
                return match.group(1)
        elif country == "by":
            match = re.match(r"^(\d{4}[A-Z]{2}|[A-Z]{2}\d{4})(\d)$", normalized)
            if match:
                return match.group(2)
        return None

    def hypotheses(self, text: str, allowed: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
        normalized = normalize_plate(text)
        if not normalized:
            return []
        targets = list(allowed) if allowed is not None else list(self._compiled.keys())
        found: List[Dict[str, Any]] = []
        for country in targets:
            if country not in self._compiled:
                continue
            spec = self._meta[country]
            min_len = spec.get("minLength")
            max_len = spec.get("maxLength")
            if min_len is not None and len(normalized) < min_len:
                continue
            if max_len is not None and len(normalized) > max_len:
                continue
            if any(pattern.match(normalized) for pattern in self._compiled[country]):
                found.append(
                    {
                        "country": country,
                        "confidence": float(spec.get("confidence", 0.8)),
                        "priority": int(spec.get("priority", 100)),
                    }
                )
        found.sort(key=lambda item: (-item["confidence"], item["priority"], item["country"]))
        return [
            {"country": item["country"], "confidence": item["confidence"]}
            for item in found
        ]

    def classify(
        self, text: str, allowed: Optional[Sequence[str]] = None
    ) -> Optional[Dict[str, Any]]:
        hypotheses = self.hypotheses(text, allowed=allowed)
        return hypotheses[0] if hypotheses else None


@lru_cache(maxsize=1)
def get_registry() -> FormatRegistry:
    config = load_yaml(BENCH_DIR / "formats.yaml")
    return FormatRegistry(config)


def classify_plate(
    text: str, allowed: Optional[Sequence[str]] = None
) -> List[Dict[str, Any]]:
    return get_registry().hypotheses(text, allowed=allowed)


def match_country(
    text: str, allowed: Optional[Sequence[str]] = None
) -> Optional[str]:
    hypothesis = get_registry().classify(text, allowed=allowed)
    return hypothesis["country"] if hypothesis else None


def is_valid_for_country(text: str, country: str) -> bool:
    return get_registry().matches(text, country=country)
