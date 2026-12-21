from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from budget_sms.parser import Ignored, Transaction, parse, parse_amount
from tests.fixtures import (CYRILLIC, FULL_CARD, HALK_BIG, HALK_EUR, HALK_FAILED, HALK_HOLD,
                            HALK_OK, MARKETING, OTP, OTP_IN_TEMPLATE, UNI_OK)

SKOPJE = ZoneInfo("Europe/Skopje")


@pytest.mark.parametrize("raw,minor", [("1,00", 100), ("480,00", 48000),
                                       ("1.234,50", 123450), ("345.678,90", 34567890)])
def test_parse_amount(raw, minor):
    assert parse_amount(raw) == minor


def test_halkbank_success():
    tx = parse(HALK_OK, owner_hint="alex")
    assert isinstance(tx, Transaction)
    assert (tx.bank, tx.status, tx.amount_minor, tx.currency) == ("halkbank", "success", 48000, "MKD")
    assert tx.balance_minor == 1234500
    assert tx.merchant == "MOVIE THEATER 1" and tx.location is None
    assert tx.occurred_at == datetime(2026, 12, 10, 19, 30, tzinfo=SKOPJE)
    assert tx.card == "VISA*0000" and not tx.is_hold


def test_halkbank_thousands_and_debit_card():
    tx = parse(HALK_BIG)
    assert tx.amount_minor == 123450 and tx.balance_minor == 10000000
    assert tx.card == "Mastercard Debit" and tx.merchant == "CORNER MARKET 7"


def test_foreign_currency_kept_as_is():
    tx = parse(HALK_EUR)
    assert tx.currency == "EUR" and tx.amount_minor == 999


def test_halkbank_failed_with_location():
    tx = parse(HALK_FAILED)
    assert tx.status == "failed" and tx.currency == "EUR"
    assert tx.merchant == "SOME HOSTING* HOLD ONLY" and tx.location == "BERLIN"
    assert tx.is_hold


def test_hold_only_flagged():
    assert parse(HALK_HOLD).is_hold


def test_unibank_uses_arrival_time_and_trims_country():
    arrived = datetime(2026, 12, 12, 9, 41, 37, tzinfo=SKOPJE)
    tx = parse(UNI_OK, owner_hint="sam", received_at=arrived)
    assert (tx.bank, tx.status, tx.amount_minor) == ("unibank", "success", 21500)
    assert tx.merchant == "CORNER SHOP 12 SKOPJE"
    assert tx.balance_minor is None
    assert tx.occurred_at == datetime(2026, 12, 12, 9, 41, tzinfo=SKOPJE)


def test_unibank_same_text_other_minute_is_a_new_payment():
    a = parse(UNI_OK, received_at=datetime(2026, 12, 12, 9, 41, tzinfo=SKOPJE))
    b = parse(UNI_OK, received_at=datetime(2026, 12, 12, 9, 41, 50, tzinfo=SKOPJE))
    c = parse(UNI_OK, received_at=datetime(2026, 12, 12, 9, 45, tzinfo=SKOPJE))
    assert a.dedupe_key == b.dedupe_key != c.dedupe_key


def test_unibank_needs_the_info_line():
    assert parse(UNI_OK.split(". Info")[0]) == Ignored("unknown_template")


def test_dedupe_key_depends_on_owner_and_ignores_whitespace():
    assert parse(HALK_OK, "alex").dedupe_key == parse(HALK_OK.replace(" ", "  "), "alex").dedupe_key
    assert parse(HALK_OK, "alex").dedupe_key != parse(HALK_OK, "sam").dedupe_key


@pytest.mark.parametrize("text,reason", [
    ("", "empty"),
    ("   ", "empty"),
    (OTP, "unknown_template"),
    (MARKETING, "unknown_template"),
    (CYRILLIC, "cyrillic_notice"),
    (OTP_IN_TEMPLATE, "sensitive"),
    (FULL_CARD, "sensitive"),
], ids=["empty", "blank", "otp", "marketing", "cyrillic_notice", "code_in_template",
        "full_card_number"])
def test_everything_else_is_ignored(text, reason):
    assert parse(text) == Ignored(reason)


def test_merchant_name_may_contain_code():
    tx = parse(HALK_OK.replace("MOVIE THEATER 1", "CODE ACADEMY"))
    assert tx.merchant == "CODE ACADEMY"
