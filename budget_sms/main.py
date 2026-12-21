"""HTTP API.

POST /ingest        the phone posts {"text": "<sms body>"} with
                    Authorization: Bearer <that person's token>. The reply's
                    "alert" says when a category passed 80% or 100% of its
                    budget this month (empty otherwise).
POST /sync-actual   retry anything that didn't reach Actual yet
GET  /transactions  JSON
GET  /export.csv    CSV, for a spreadsheet or dashboard
GET  /healthz

Read endpoints use a separate read token. If the service is on the internet,
put something like Cloudflare Access in front of them as well.
"""
from __future__ import annotations

import csv
import hmac
import io
import json
import logging
import os

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from .actual_sync import ActualConfig, ActualPusher
from .alerts import BudgetWatcher
from .categories import DEFAULT, Categorizer
from .llm import LlmCategorizer
from .parser import Ignored, parse
from .store import Store

log = logging.getLogger("budget_sms")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logging.getLogger("httpx").setLevel(logging.WARNING)  # actualpy logs every request


def load_tokens() -> dict[str, str]:
    """INGEST_TOKENS='{"alex": "..."}' plus one INGEST_TOKEN_<NAME> per extra
    person, so adding someone never means touching everyone else's secret."""
    tokens = json.loads(os.getenv("INGEST_TOKENS", "{}"))
    for key, value in os.environ.items():
        if key.startswith("INGEST_TOKEN_") and value:
            tokens[key.removeprefix("INGEST_TOKEN_").lower()] = value
    return tokens


class SmsIn(BaseModel):
    text: str = Field(max_length=1000)


def create_app(db_path: str | None = None, categories_path: str | None = None,
               tokens: dict[str, str] | None = None, read_token: str | None = None,
               pusher=None, llm=None, watcher=None) -> FastAPI:
    app = FastAPI(title="budget-sms", docs_url=None, redoc_url=None)
    store = Store(db_path or os.getenv("DB_PATH", "/data/budget.db"))
    categorizer = Categorizer.from_file(
        categories_path or os.getenv("CATEGORIES_PATH", "/config/categories.json"))
    ingest_tokens = tokens if tokens is not None else load_tokens()
    reader = read_token if read_token is not None else os.getenv("READ_TOKEN", "")
    actual_config = ActualConfig.from_env() if pusher is None or watcher is None else None
    push = pusher if pusher is not None else ActualPusher(store, actual_config)
    if watcher is None:
        watcher = BudgetWatcher(actual_config)
        watcher.refresh_all_in_background()
    llm = llm if llm is not None else LlmCategorizer.from_env()
    log.info("actual push %s, llm categories %s",
             "on" if actual_config else "off", "on" if llm else "off")

    def ask_llm(merchant: str, location: str | None, dedupe_key: str) -> None:
        category = llm.categorize(merchant, location)
        log.info("llm category=%s", category)
        if category:
            store.remember_category(merchant, category)
            store.set_category(dedupe_key, category)

    def owner_from(authorization: str = Header(default="")) -> str:
        token = authorization.removeprefix("Bearer ").strip()
        for owner, expected in ingest_tokens.items():
            if token and hmac.compare_digest(token, expected):
                return owner
        raise HTTPException(status_code=401)

    def require_reader(authorization: str = Header(default="")) -> None:
        token = authorization.removeprefix("Bearer ").strip()
        if not reader or not hmac.compare_digest(token, reader):
            raise HTTPException(status_code=401)

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    @app.post("/ingest")
    def ingest(body: SmsIn, background: BackgroundTasks, owner: str = Depends(owner_from)):
        result = parse(body.text, owner_hint=owner)
        if isinstance(result, Ignored):
            # Log the reason only. The text may hold a one time code.
            log.info("ignored owner=%s reason=%s", owner, result.reason)
            return {"status": "ignored", "reason": result.reason}
        # Regex rules first, then what the LLM picked for this merchant before.
        category = categorizer.categorize(result.merchant)
        if category == DEFAULT:
            category = store.known_category(result.merchant) or DEFAULT
        inserted = store.insert(owner, result, category)
        log.info("stored owner=%s bank=%s status=%s dup=%s",
                 owner, result.bank, result.status, not inserted)
        alert = None
        if inserted and result.status == "success" and not result.is_hold:
            alert = watcher.check(owner, category, result.amount_minor,
                                  result.currency, result.occurred_at.date())
        if inserted:
            # After the response, so the phone isn't kept waiting. Tasks run in
            # order, so the LLM's pick is saved before the push to Actual.
            if category == DEFAULT and llm:
                background.add_task(ask_llm, result.merchant, result.location, result.dedupe_key)
            background.add_task(push)
            # Read the budget back so the next alert counts edits made in Actual.
            background.add_task(watcher.refresh, owner)
        return {"status": "stored" if inserted else "duplicate",
                "category": category, "amount": result.amount_minor / 100,
                "currency": result.currency, "merchant": result.merchant,
                "alert": alert or ""}

    @app.post("/sync-actual", dependencies=[Depends(require_reader)])
    def sync_actual():
        return {"pushed": push()}

    @app.get("/transactions", dependencies=[Depends(require_reader)])
    def transactions(owner: str | None = None, since: str | None = None,
                     until: str | None = None, spending_only: bool = Query(True)):
        return store.query(owner, since, until, spending_only)

    @app.get("/export.csv", dependencies=[Depends(require_reader)],
             response_class=PlainTextResponse)
    def export_csv(owner: str | None = None, since: str | None = None,
                   until: str | None = None):
        rows = store.query(owner, since, until, spending_only=True)
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date", "time", "owner", "bank", "merchant", "category", "amount", "currency"])
        for r in rows:
            w.writerow([r["occurred_at"][:10], r["occurred_at"][11:16], r["owner"], r["bank"],
                        r["merchant"], r["category"], f"{r['amount_minor'] / 100:.2f}",
                        r["currency"]])
        return buf.getvalue()

    return app


app = create_app() if os.getenv("BUDGET_SMS_AUTOSTART", "1") == "1" else None
