"""UNI Bank (North Macedonia).

These texts carry no time and no balance. The bank's info line at the end is
required, so free text after the merchant can't slip in as the merchant.
Fake example, same shape as the real ones:

    USPESNO plakanje so Mastercard **0000 karticka, iznos 215,00 MKD, CORNER SHOP 12 SKOPJE MKDMK. Info na 020000000
"""
import re

from .common import Template, amount

PAYMENT = re.compile(
    r"^USPESNO\s+plakanje\s+so\s+(?P<card>.+?)\s+karticka,\s+iznos\s+"
    + amount("amount")
    + r"\s+(?P<currency>[A-Z]{3}),\s+(?P<merchant>.+?)\.\s+Info\s+na\s+[\d/ ]+\s*$",
    re.IGNORECASE | re.DOTALL,
)

# Country code the card network glues to the end of the merchant: "MK", "MKDMK".
COUNTRY_TAIL = re.compile(r"\s+(?:MKD)?MK$", re.IGNORECASE)

TEMPLATES = [
    Template("unibank", "success", PAYMENT, merchant_tail=COUNTRY_TAIL),
]
