"""Building blocks shared by the bank templates."""
from __future__ import annotations

import re
from dataclasses import dataclass


def amount(name: str) -> str:
    """Regex group for an amount like 99,00 or 345.678,90 (dot thousands, comma decimals)."""
    return rf"(?P<{name}>\d{{1,3}}(?:\.\d{{3}})*,\d{{2}})"


@dataclass(frozen=True)
class Template:
    """One kind of card message from one bank.

    The regex must define the groups card, amount, currency and merchant.
    It may also define balance, and date + time (dd.mm.yyyy and HH:MM).
    Without date and time, the moment the phone forwarded the text is used.
    """
    bank: str
    status: str                        # "success" or "failed"
    regex: re.Pattern
    merchant_tail: re.Pattern | None = None  # junk to strip from the merchant's end
