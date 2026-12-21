"""Merchant -> category rules, first match wins. Loaded from JSON so they
can live in a mounted file or ConfigMap and change without a rebuild."""
from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT = "Uncategorized"


class Categorizer:
    def __init__(self, rules: list[dict]):
        self._rules = [(re.compile(r["pattern"], re.IGNORECASE), r["category"]) for r in rules]

    @classmethod
    def from_file(cls, path: str | Path) -> "Categorizer":
        p = Path(path)
        if not p.exists():
            return cls([])
        return cls(json.loads(p.read_text())["rules"])

    def categorize(self, merchant: str) -> str:
        for rx, cat in self._rules:
            if rx.search(merchant):
                return cat
        return DEFAULT
