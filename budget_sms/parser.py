"""Turn a bank card SMS into a transaction, or ignore it.

Design rule: allowlist, not denylist. A message only becomes a transaction
when it matches one of the known templates in budget_sms/banks. Everything
else (one time codes, 3D Secure checks, card notices, marketing) comes back
as Ignored and must never be stored or logged by the caller.
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from .banks import TEMPLATES
from .banks.common import Template

TZ = ZoneInfo(os.getenv("BUDGET_TZ", "Europe/Skopje"))

# Second line of defence. Even if a template matched, a message that smells
# like a code or a full card number is dropped.
_SENSITIVE_RE = re.compile(
    r"(kod|code|otp|lozinka|password|pin\b|3d\s*secure|verifik|apple\s*pay"
    r"|\d{12,19}|\b\d{4}\s\d{4}\s\d{4}\s\d{4}\b)",
    re.IGNORECASE,
)
# Macedonian banks send card notices (new card, Apple Pay added) in Cyrillic.
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")


@dataclass(frozen=True)
class Transaction:
    bank: str
    status: str            # "success" or "failed"
    amount_minor: int      # amount * 100
    currency: str
    balance_minor: int | None
    merchant: str
    location: str | None
    is_hold: bool          # card checks like "HOLD ONLY", never real spending
    occurred_at: datetime  # timezone aware
    card: str              # as the bank prints it, already masked
    dedupe_key: str


@dataclass(frozen=True)
class Ignored:
    reason: str            # short machine reason, safe to log. Never the text.


def parse_amount(s: str) -> int:
    """'345.678,90' -> 34567890 (minor units)."""
    value = Decimal(s.replace(".", "").replace(",", "."))
    return int(value * 100)


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    return re.sub(r"\s+", " ", text).strip()


def _split_merchant(raw: str) -> tuple[str, str | None]:
    # "SOME HOSTING* HOLD ONLY - BERLIN/" -> ("SOME HOSTING* HOLD ONLY", "BERLIN")
    raw = raw.strip().rstrip("/").strip()
    if " - " in raw:
        merchant, location = raw.rsplit(" - ", 1)
        return merchant.strip(), (location.strip() or None)
    return raw, None


def _dedupe_key(owner: str, text: str) -> str:
    return hashlib.sha256(f"{owner}\n{text}".encode()).hexdigest()


def _match(norm: str) -> tuple[Template, re.Match] | None:
    for template in TEMPLATES:
        m = template.regex.match(norm)
        if m:
            return template, m
    return None


def parse(text: str, owner_hint: str = "",
          received_at: datetime | None = None) -> Transaction | Ignored:
    """received_at stands in for the time on texts that carry none."""
    if not text or not text.strip():
        return Ignored("empty")
    norm = _normalize(text)
    if _CYRILLIC_RE.search(norm):
        return Ignored("cyrillic_notice")

    found = _match(norm)
    if found is None:
        return Ignored("unknown_template")
    template, m = found

    # Check everything except the merchant, since merchant names are free
    # text from the card network ("CODE ACADEMY" is a fine merchant).
    if _SENSITIVE_RE.search(norm.replace(m.group("merchant"), "")):
        return Ignored("sensitive")

    groups = m.groupdict()
    merchant, location = _split_merchant(groups["merchant"])
    if template.merchant_tail is not None:
        merchant = template.merchant_tail.sub("", merchant)

    key_text = norm
    if groups.get("date") and groups.get("time"):
        occurred = datetime.strptime(
            f"{groups['date']} {groups['time']}", "%d.%m.%Y %H:%M").replace(tzinfo=TZ)
    else:
        # No time in the text. The phone forwards it as it arrives, so the
        # arrival minute is the payment time. It also goes into the dedupe key,
        # or two identical coffees at the same place would count once.
        occurred = (received_at or datetime.now(TZ)).astimezone(TZ).replace(
            second=0, microsecond=0)
        key_text = f"{norm}\n{occurred.isoformat()}"

    return Transaction(
        bank=template.bank,
        status=template.status,
        amount_minor=parse_amount(groups["amount"]),
        currency=groups["currency"].upper(),
        balance_minor=parse_amount(groups["balance"]) if groups.get("balance") else None,
        merchant=merchant,
        location=location,
        is_hold="HOLD ONLY" in merchant.upper(),
        occurred_at=occurred,
        card=groups["card"].strip(),
        dedupe_key=_dedupe_key(owner_hint, key_text),
    )
