"""Halkbank (North Macedonia), sender HALKBANKMK.

Fake examples, same shape as the real ones:

    USPESNA TRN so VISA*0000 na iznos 480,00 MKD Raspolozlivo saldo 12.345,00 MKD 10.12.2026 god 19:30h MOVIE THEATER 1
    Transakcijata e neuspesna so VISA*0000 na iznos od 1,00 EUR na POS SOME HOSTING* HOLD ONLY - BERLIN/ na 10.12.2026 19:31
"""
import re

from .common import Template, amount

SUCCESS = re.compile(
    r"^USPESNA\s+TRN\s+so\s+(?P<card>.+?)\s+na\s+iznos\s+"
    + amount("amount")
    + r"\s+(?P<currency>[A-Z]{3})\s+Raspolozlivo\s+saldo\s+"
    + amount("balance")
    + r"\s+(?P<bal_currency>[A-Z]{3})\s+"
    r"(?P<date>\d{2}\.\d{2}\.\d{4})\s+god\s+(?P<time>\d{2}:\d{2})h\s+"
    r"(?P<merchant>.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)

FAILURE = re.compile(
    r"^Transakcijata\s+e\s+neuspesna\s+so\s+(?P<card>.+?)\s+na\s+iznos\s+od\s+"
    + amount("amount")
    + r"\s+(?P<currency>[A-Z]{3})\s+na\s+POS\s+(?P<merchant>.+?)\s+na\s+"
    r"(?P<date>\d{2}\.\d{2}\.\d{4})\s+(?P<time>\d{2}:\d{2})\s*$",
    re.IGNORECASE | re.DOTALL,
)

TEMPLATES = [
    Template("halkbank", "success", SUCCESS),
    Template("halkbank", "failed", FAILURE),
]
