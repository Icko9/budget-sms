"""Push stored card payments into Actual Budget accounts.

Uses actualpy (imported lazily so the rest of the app runs without it).
Each row carries imported_id = budget-sms:<dedupe key>. Before creating a
transaction we look that id up, so a retry never adds a second copy. No fuzzy
matching: two coffees for the same price at the same place are two rows.

Each person (owner) maps to an account, and optionally to their own budget
file, so a couple can keep separate budgets on one server.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

log = logging.getLogger("budget_sms.actual")

HOME_CURRENCY = os.getenv("HOME_CURRENCY", "MKD")


@dataclass(frozen=True)
class ActualConfig:
    url: str
    password: str
    file: str                          # default budget file
    accounts: dict[str, str]           # owner -> Actual account name
    files: dict[str, str] = field(default_factory=dict)   # owner -> own budget file
    encryption_password: str | None = None                # for the default file
    encryption_passwords: dict[str, str] = field(default_factory=dict)  # owner -> own file's

    def file_for(self, owner: str) -> str:
        return self.files.get(owner, self.file)

    def encryption_for(self, owners: list[str]) -> str | None:
        for owner in owners:
            if owner in self.encryption_passwords:
                return self.encryption_passwords[owner]
        if any(owner not in self.files for owner in owners):
            return self.encryption_password
        return None

    @classmethod
    def from_env(cls) -> "ActualConfig | None":
        password = os.getenv("ACTUAL_PASSWORD", "")
        if not password:
            return None  # not configured yet: keep storing, push later
        return cls(
            url=os.getenv("ACTUAL_URL", "http://localhost:5006"),
            password=password,
            file=os.getenv("ACTUAL_FILE", "My Budget"),
            accounts=json.loads(os.getenv("ACTUAL_ACCOUNTS", "{}")),
            files=json.loads(os.getenv("ACTUAL_FILES", "{}")),
            encryption_password=os.getenv("ACTUAL_ENCRYPTION_PASSWORD") or None,
            encryption_passwords=_per_owner("ACTUAL_ENCRYPTION_PASSWORD_"),
        )


def _per_owner(prefix: str) -> dict[str, str]:
    """ACTUAL_ENCRYPTION_PASSWORD_ALEX=... -> {"alex": "..."}"""
    return {k.removeprefix(prefix).lower(): v for k, v in os.environ.items()
            if k.startswith(prefix) and v}


def to_actual_fields(row: dict, home_currency: str = HOME_CURRENCY) -> dict:
    """Map a stored row to Actual transaction fields. Pure, so it's testable."""
    when = dt.datetime.fromisoformat(row["occurred_at"]).date()
    amount = -Decimal(row["amount_minor"]) / 100  # payments lower the balance
    notes = row.get("location") or ""
    if row["currency"] != home_currency:
        # The account is in the home currency and the text gives no exchange rate.
        notes = (f"Paid {row['amount_minor'] / 100:.2f} {row['currency']}, "
                 f"set the {home_currency} amount. {notes}").strip()
        amount = Decimal(0)
    return {
        "date": when,
        "payee": row["merchant"],
        "notes": notes,
        "amount": amount,
        "imported_id": f"budget-sms:{row['dedupe_key'][:32]}",
        "category": row["category"] if row["category"] != "Uncategorized" else None,
    }


def open_actual(config: ActualConfig, file: str, encryption_password: str | None):
    """Open a budget file. Returns a context manager whose value has .session and .commit()."""
    from actual import Actual

    return Actual(base_url=config.url, password=config.password, file=file,
                  encryption_password=encryption_password)


Opener = Callable[[ActualConfig, str, "str | None"], contextlib.AbstractContextManager]


class ActualPusher:
    def __init__(self, store, config: ActualConfig | None, opener: Opener = open_actual):
        self.store = store
        self.config = config
        self._open = opener
        self._lock = threading.Lock()

    def __call__(self) -> int:
        """Push every pending row. Returns how many were pushed."""
        if self.config is None:
            return 0
        if not self._lock.acquire(blocking=False):
            return 0  # a push is already running, it picks up new rows too
        try:
            rows = self.store.pending_actual(owners=list(self.config.accounts))
            if not rows:
                return 0
            pushed = self._push(rows)
            self.store.mark_actual(pushed)
            log.info("actual pushed=%d pending=%d", len(pushed), len(rows) - len(pushed))
            return len(pushed)
        except Exception as e:  # leave rows pending, the next ingest retries
            log.warning("actual push failed: %s", type(e).__name__)
            return 0
        finally:
            self._lock.release()

    def _push(self, rows: list[dict]) -> list[int]:
        """File by file. A file that fails (wrong encryption password, say)
        leaves only its own rows pending."""
        by_file: dict[str, list[dict]] = defaultdict(list)
        for row in rows:
            by_file[self.config.file_for(row["owner"])].append(row)
        done = []
        for file, file_rows in by_file.items():
            owners = sorted({r["owner"] for r in file_rows})
            try:
                done += self._push_file(file, owners, file_rows)
            except Exception as e:
                log.warning("actual push failed owners=%s error=%s",
                            ",".join(owners), type(e).__name__)
        return done

    def _push_file(self, file: str, owners: list[str], rows: list[dict]) -> list[int]:
        from sqlmodel import select

        from actual.database import Transactions
        from actual.queries import create_transaction, get_account, get_category

        c = self.config
        with self._open(c, file, c.encryption_for(owners)) as actual:
            s = actual.session
            accounts = {}
            for owner in owners:
                accounts[owner] = get_account(s, c.accounts[owner])
                if accounts[owner] is None:
                    # Leave that person's rows pending, everyone else still goes in.
                    log.warning("actual account not found owner=%s", owner)
            done = []
            for row in rows:
                account = accounts.get(row["owner"])
                if account is None:
                    continue
                f = to_actual_fields(row)
                # Only use categories that already exist in Actual, never create new ones.
                category = get_category(s, f["category"]) if f["category"] else None
                exists = s.exec(select(Transactions).where(
                    Transactions.financial_id == f["imported_id"],
                    Transactions.tombstone == 0)).first()
                if exists is None:
                    create_transaction(
                        s, f["date"], account, payee=f["payee"], notes=f["notes"],
                        category=category, amount=f["amount"], imported_id=f["imported_id"])
                done.append(row["id"])
            actual.commit()
            return done
