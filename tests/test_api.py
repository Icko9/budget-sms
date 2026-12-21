import json

import pytest
from fastapi.testclient import TestClient

from budget_sms.main import create_app, load_tokens
from tests.fixtures import HALK_FAILED, HALK_OK, OTP, halk


class FakePusher:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return 0


class NoAlerts:
    def check(self, *a):
        return None

    def refresh(self, owner):
        pass


class FakeLlm:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def categorize(self, merchant, location=None):
        self.asked.append(merchant)
        return self.answer


@pytest.fixture
def make(tmp_path):
    cats = tmp_path / "categories.json"
    cats.write_text(json.dumps({"rules": [{"pattern": "MARKET", "category": "Groceries"}]}))

    def build(llm=None):
        pusher = FakePusher()
        app = create_app(str(tmp_path / "b.db"), str(cats),
                         tokens={"alex": "token-a", "sam": "token-s"}, read_token="reader",
                         pusher=pusher, llm=llm, watcher=NoAlerts())
        return TestClient(app), pusher
    return build


A = {"Authorization": "Bearer token-a"}
S = {"Authorization": "Bearer token-s"}
R = {"Authorization": "Bearer reader"}


def test_needs_a_known_token(make):
    c, _ = make()
    assert c.post("/ingest", json={"text": HALK_OK}).status_code == 401
    assert c.post("/ingest", json={"text": HALK_OK}, headers={"Authorization": "Bearer x"}).status_code == 401
    assert c.post("/ingest", json={"text": HALK_OK}, headers=R).status_code == 401
    assert c.get("/transactions", headers=A).status_code == 401
    assert c.get("/healthz").json() == {"ok": True}


def test_store_duplicate_and_ignore(make):
    c, pusher = make()
    r = c.post("/ingest", json={"text": halk("1.234,50", "10:00")}, headers=A).json()
    assert r == {"status": "stored", "category": "Groceries", "amount": 1234.5,
                 "currency": "MKD", "merchant": "CORNER MARKET 7", "alert": ""}
    assert c.post("/ingest", json={"text": halk("1.234,50", "10:00")}, headers=A).json()["status"] == "duplicate"
    # The same text from another person's phone is their own payment.
    assert c.post("/ingest", json={"text": halk("1.234,50", "10:00")}, headers=S).json()["status"] == "stored"
    assert c.post("/ingest", json={"text": OTP}, headers=A).json() == {
        "status": "ignored", "reason": "unknown_template"}
    assert pusher.calls == 2


def test_text_length_limit(make):
    c, _ = make()
    assert c.post("/ingest", json={"text": "x" * 1001}, headers=A).status_code == 422


def test_reads_and_csv(make):
    c, _ = make()
    c.post("/ingest", json={"text": halk("100,00", "09:00")}, headers=A)
    c.post("/ingest", json={"text": HALK_FAILED}, headers=A)
    c.post("/ingest", json={"text": halk("50,00", "09:30")}, headers=S)
    rows = c.get("/transactions", headers=R).json()
    assert [r["owner"] for r in rows] == ["alex", "sam"]
    assert len(c.get("/transactions?spending_only=false", headers=R).json()) == 3
    assert len(c.get("/transactions?owner=sam", headers=R).json()) == 1
    csv = c.get("/export.csv", headers=R).text.splitlines()
    assert csv[0] == "date,time,owner,bank,merchant,category,amount,currency"
    assert csv[1] == "2026-12-12,09:00,alex,halkbank,CORNER MARKET 7,Groceries,100.00,MKD"


def test_llm_asked_once_per_merchant(make):
    llm = FakeLlm("Entertainment")
    c, _ = make(llm=llm)
    first = c.post("/ingest", json={"text": HALK_OK}, headers=A).json()
    assert first["category"] == "Uncategorized"  # the reply doesn't wait for the LLM
    second = c.post("/ingest", json={"text": HALK_OK.replace("19:30h", "20:00h")}, headers=A).json()
    assert second["category"] == "Entertainment"
    assert llm.asked == ["MOVIE THEATER 1"]
    rows = c.get("/transactions", headers=R).json()
    assert [r["category"] for r in rows] == ["Entertainment", "Entertainment"]


def test_llm_unsure_leaves_uncategorized(make):
    llm = FakeLlm(None)
    c, _ = make(llm=llm)
    c.post("/ingest", json={"text": HALK_OK}, headers=A)
    c.post("/ingest", json={"text": HALK_OK.replace("19:30h", "20:00h")}, headers=A)
    assert llm.asked == ["MOVIE THEATER 1", "MOVIE THEATER 1"]


def test_tokens_from_env(monkeypatch):
    monkeypatch.setenv("INGEST_TOKENS", '{"alex": "a"}')
    monkeypatch.setenv("INGEST_TOKEN_SAM", "s")
    monkeypatch.setenv("INGEST_TOKEN_EMPTY", "")
    assert load_tokens() == {"alex": "a", "sam": "s"}
