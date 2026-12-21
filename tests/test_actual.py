import contextlib
import datetime as dt
from decimal import Decimal

import pytest
from sqlmodel import Session, SQLModel, create_engine, select

from actual.database import Transactions
from actual.queries import create_account, get_or_create_category

from budget_sms.actual_sync import ActualConfig, ActualPusher, to_actual_fields
from budget_sms.parser import parse
from budget_sms.store import Store
from tests.fixtures import HALK_EUR, HALK_FAILED, HALK_HOLD, UNI_OK, halk


def row(**kw):
    base = {"occurred_at": "2026-12-12T10:00:00+01:00", "amount_minor": 123450,
            "currency": "MKD", "merchant": "CORNER MARKET 7", "location": None,
            "dedupe_key": "a" * 64, "category": "Groceries"}
    return base | kw


def test_fields_for_a_payment():
    f = to_actual_fields(row())
    assert f == {"date": dt.date(2026, 12, 12), "payee": "CORNER MARKET 7", "notes": "",
                 "amount": Decimal("-1234.5"), "imported_id": "budget-sms:" + "a" * 32,
                 "category": "Groceries"}


def test_foreign_currency_and_uncategorized():
    f = to_actual_fields(row(currency="EUR", amount_minor=999, category="Uncategorized",
                             location="BERLIN"))
    assert f["amount"] == 0 and f["category"] is None
    assert f["notes"] == "Paid 9.99 EUR, set the MKD amount. BERLIN"


class FakeActual:
    """Stands in for actualpy's Actual(): one in-memory budget per file."""

    def __init__(self):
        self.files, self.opened = {}, []

    def add_file(self, name, accounts, categories=()):
        engine = create_engine("sqlite://")
        SQLModel.metadata.create_all(engine)
        s = Session(engine)
        for a in accounts:
            create_account(s, a)
        for c in categories:
            get_or_create_category(s, c, "Everyday")
        s.commit()
        self.files[name] = s

    @contextlib.contextmanager
    def __call__(self, config, file, encryption_password):
        self.opened.append((file, encryption_password))
        if file not in self.files:
            raise RuntimeError("no such file")
        s = self.files[file]

        class Handle:
            session = s

            @staticmethod
            def commit():
                s.commit()
        yield Handle

    def rows(self, file):
        s = self.files[file]
        return s.exec(select(Transactions).where(Transactions.tombstone == 0)).all()


CFG = ActualConfig(url="http://actual", password="p", file="Family",
                   accounts={"alex": "Checking", "sam": "Card"},
                   files={"sam": "Sam"}, encryption_passwords={"sam": "secret"})


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "b.db")
    s.insert("alex", parse(halk("1.234,50", "10:00"), "alex"), "Groceries")
    s.insert("alex", parse(halk("99,00", "11:00", "NEW PLACE"), "alex"), "Uncategorized")
    s.insert("alex", parse(HALK_FAILED, "alex"), "Uncategorized")
    s.insert("alex", parse(HALK_HOLD, "alex"), "Uncategorized")
    s.insert("alex", parse(HALK_EUR, "alex"), "Uncategorized")
    s.insert("sam", parse(UNI_OK, "sam"), "Groceries")
    s.insert("nobody", parse(halk("5,00", "12:00"), "nobody"), "Groceries")
    return s


def test_pushes_spending_to_each_file(store):
    fake = FakeActual()
    fake.add_file("Family", ["Checking"], ["Groceries"])
    fake.add_file("Sam", ["Card"], [])  # no Groceries category in Sam's file
    push = ActualPusher(store, CFG, opener=fake)
    assert push() == 4  # 3 of alex (no failed, no hold) + 1 of sam
    assert sorted(fake.opened) == [("Family", None), ("Sam", "secret")]

    family = fake.rows("Family")
    assert sorted(float(t.get_amount()) for t in family) == [-1234.5, -99.0, 0.0]
    groceries = [t for t in family if t.category is not None]
    assert len(groceries) == 1 and groceries[0].category.name == "Groceries"
    sam = fake.rows("Sam")
    assert len(sam) == 1 and sam[0].category is None  # never creates categories

    # Pushed once, nothing left, and a second push adds no copies.
    assert store.pending_actual(["alex", "sam"]) == []
    assert push() == 0
    assert len(fake.rows("Family")) == 3
    # Someone without an account stays in the local store only.
    assert len(store.pending_actual(["nobody"])) == 1


def test_broken_file_keeps_only_its_rows_pending(store):
    fake = FakeActual()
    fake.add_file("Family", ["Checking"], ["Groceries"])  # Sam's file missing
    assert ActualPusher(store, CFG, opener=fake)() == 3
    assert [r["owner"] for r in store.pending_actual(["alex", "sam"])] == ["sam"]


def test_retry_after_lost_mark_adds_no_copy(store):
    fake = FakeActual()
    fake.add_file("Family", ["Checking"], ["Groceries"])
    fake.add_file("Sam", ["Card"])
    ActualPusher(store, CFG, opener=fake)()
    store.db.execute("UPDATE transactions SET actual_synced = 0")  # crash before marking
    assert ActualPusher(store, CFG, opener=fake)() == 4
    assert len(fake.rows("Family")) == 3 and len(fake.rows("Sam")) == 1


def test_missing_account_stays_pending(store):
    fake = FakeActual()
    fake.add_file("Family", ["Savings"])
    fake.add_file("Sam", ["Card"])
    assert ActualPusher(store, CFG, opener=fake)() == 1
    assert {r["owner"] for r in store.pending_actual(["alex", "sam"])} == {"alex"}


def test_without_config_nothing_happens(store):
    assert ActualPusher(store, None)() == 0


def test_config_from_env(monkeypatch):
    monkeypatch.delenv("ACTUAL_PASSWORD", raising=False)
    assert ActualConfig.from_env() is None
    monkeypatch.setenv("ACTUAL_PASSWORD", "p")
    monkeypatch.setenv("ACTUAL_ACCOUNTS", '{"alex": "Checking", "sam": "Card"}')
    monkeypatch.setenv("ACTUAL_FILES", '{"sam": "Sam"}')
    monkeypatch.setenv("ACTUAL_ENCRYPTION_PASSWORD_SAM", "secret")
    c = ActualConfig.from_env()
    assert c.file_for("alex") == "My Budget" and c.file_for("sam") == "Sam"
    assert c.encryption_for(["sam"]) == "secret" and c.encryption_for(["alex"]) is None
