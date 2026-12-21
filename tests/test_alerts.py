import datetime as dt
import json
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine

from actual.queries import create_account, create_budget, create_transaction, get_or_create_category

from budget_sms.actual_sync import ActualConfig
from budget_sms.alerts import BudgetWatcher, Envelope, alert_text, fmt_amount, read_envelopes
from budget_sms.main import create_app
from tests.fixtures import halk

DAY = dt.date(2026, 12, 12)
CFG = ActualConfig(url="x", password="p", file="Family",
                   accounts={"alex": "Checking", "sam": "Card"})


def test_fmt_amount():
    assert fmt_amount(34567890) == "345.679" and fmt_amount(90000) == "900" and fmt_amount(0) == "0"


def test_alert_only_when_crossing():
    b = 500000  # 5.000 budgeted
    assert alert_text("Groceries", b, 300000, 390000) is None          # 78%
    assert alert_text("Groceries", b, 390000, 410000) == (
        "Groceries is at 82%: 4.100 of 5.000 spent, 900 left this month")
    assert alert_text("Groceries", b, 410000, 450000) is None          # already past 80
    assert alert_text("Groceries", b, 450000, 500000) == (
        "Groceries is used up: 5.000 of 5.000 spent this month")
    assert alert_text("Groceries", b, 450000, 520000) == (
        "Groceries is over budget: 5.200 of 5.000 spent this month")
    assert alert_text("Groceries", b, 520000, 530000) is None          # still over, no nagging
    assert alert_text("Groceries", b, 0, 600000).startswith("Groceries is over budget")
    assert alert_text("Groceries", 0, 0, 100) is None


def watcher(data):
    return BudgetWatcher(CFG, reader=lambda owner, today: {
        k: Envelope(v.budgeted, v.spent) for k, v in data.get(owner, {}).items()},
        today=lambda: DAY, home_currency="MKD")


def test_watcher_counts_payments_between_refreshes():
    w = watcher({"alex": {"fuel": Envelope(300000, 200000)}})
    assert w.check("alex", "Fuel", 20000, "MKD", DAY) is None   # no snapshot yet
    w.refresh("alex")
    assert w.check("alex", "Fuel", 20000, "MKD", DAY) is None   # 2.200, 73%
    assert "is at 80%" in w.check("alex", "Fuel", 20000, "MKD", DAY)  # 2.400
    assert "over budget" in w.check("alex", "Fuel", 100000, "MKD", DAY)
    assert w.check("alex", "Other", 100000, "MKD", DAY) is None   # nothing budgeted
    assert w.check("alex", "Fuel", 100000, "EUR", DAY) is None    # foreign amount
    assert w.check("alex", "Fuel", 100000, "MKD", dt.date(2026, 11, 30)) is None
    assert w.check("sam", "Fuel", 100000, "MKD", DAY) is None     # own snapshot only
    w.refresh("alex")  # Actual is the truth again
    assert w._snap["alex"][1]["fuel"].spent == 200000


def test_failed_refresh_keeps_old_snapshot():
    calls = []

    def reader(owner, today):
        calls.append(owner)
        if len(calls) > 1:
            raise RuntimeError("down")
        return {"fuel": Envelope(100, 0)}
    w = BudgetWatcher(CFG, reader=reader, today=lambda: DAY)
    w.refresh("alex")
    w.refresh("alex")
    assert w._snap["alex"][1]["fuel"].budgeted == 100
    w.refresh("stranger")
    assert calls == ["alex", "alex"]


def test_no_config_means_no_alerts():
    w = BudgetWatcher(None)
    w.refresh("alex")
    w.refresh_all_in_background()
    assert w.check("alex", "Fuel", 100, "MKD", DAY) is None


def test_read_envelopes_from_actual():
    e = create_engine("sqlite://")
    SQLModel.metadata.create_all(e)
    s = Session(e)
    acct = create_account(s, "Checking")
    groc = get_or_create_category(s, "Groceries", "Everyday")
    fuel = get_or_create_category(s, "Fuel", "Transport")
    get_or_create_category(s, "Other", "Everyday")
    create_budget(s, dt.date(2026, 12, 1), groc, 5000)
    create_budget(s, dt.date(2026, 12, 1), fuel, 3000)
    create_budget(s, dt.date(2026, 11, 1), fuel, 3000)
    create_transaction(s, dt.date(2026, 12, 3), acct, "Corner Market", category=groc, amount=Decimal("-1500"))
    create_transaction(s, dt.date(2026, 12, 4), acct, "Corner Market", category=groc, amount=Decimal("200"))
    create_transaction(s, dt.date(2026, 11, 30), acct, "Gas station", category=fuel, amount=Decimal("-1000"))
    create_transaction(s, dt.date(2026, 12, 9), acct, "Somewhere", amount=Decimal("-50"))
    s.commit()
    assert read_envelopes(s, DAY) == {"groceries": Envelope(500000, 130000),
                                      "fuel": Envelope(300000, 0)}


def test_ingest_reply_carries_the_alert(tmp_path):
    cats = tmp_path / "categories.json"
    cats.write_text(json.dumps({"rules": [{"pattern": "MARKET", "category": "Groceries"}]}))
    refreshed = []
    w = BudgetWatcher(CFG, reader=lambda owner, today: (
        refreshed.append(owner) or {"groceries": Envelope(500000, 380000)}),
        today=lambda: DAY, home_currency="MKD")
    w.refresh("alex")
    app = create_app(str(tmp_path / "b.db"), str(cats), tokens={"alex": "t"}, read_token="r",
                     pusher=lambda: 0, llm=None, watcher=w)
    c = TestClient(app)
    h = {"Authorization": "Bearer t"}
    r = c.post("/ingest", json={"text": halk("400,00", "10:00")}, headers=h).json()
    assert r["alert"] == "Groceries is at 84%: 4.200 of 5.000 spent, 800 left this month"
    # The background refresh put Actual's number back (it doesn't have the push here).
    r = c.post("/ingest", json={"text": halk("250,00", "10:05")}, headers=h).json()
    assert r["alert"] == "Groceries is at 81%: 4.050 of 5.000 spent, 950 left this month"
    dup = c.post("/ingest", json={"text": halk("250,00", "10:05")}, headers=h).json()
    assert dup["status"] == "duplicate" and dup["alert"] == ""
    assert refreshed == ["alex", "alex", "alex"]
