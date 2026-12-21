"""Budget alerts.

When a card payment takes its category past 80% or 100% of this month's
budget, the ingest reply carries an "alert" line. The phone shows it as a
notification, so each person only ever sees alerts from their own budget.

Opening an Actual file takes a few seconds, so the reply never reads Actual.
We keep a snapshot per person (budgeted and spent per category, this month),
add each new payment to it, and refresh it from Actual in the background
after every push. Edits made in Actual are picked up on the next refresh.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import threading
from dataclasses import dataclass
from typing import Callable

log = logging.getLogger("budget_sms.alerts")

THRESHOLDS = (80, 100)  # percent of the month's budget
HOME_CURRENCY = os.getenv("HOME_CURRENCY", "MKD")


@dataclass
class Envelope:
    budgeted: int  # minor units
    spent: int     # minor units, positive means money went out


def fmt_amount(minor: int) -> str:
    """34567890 -> '345.679', whole units with dot thousands."""
    return f"{round(minor / 100):,}".replace(",", ".")


def alert_text(category: str, budgeted: int, before: int, after: int) -> str | None:
    """The alert for a payment that moved spending from `before` to `after`,
    or None when it crossed no threshold. Pure, so it's testable."""
    if budgeted <= 0:
        return None
    crossed = [t for t in THRESHOLDS if before * 100 < t * budgeted <= after * 100]
    if not crossed:
        return None
    if max(crossed) >= 100:
        if after > budgeted:
            return (f"{category} is over budget: {fmt_amount(after)} of "
                    f"{fmt_amount(budgeted)} spent this month")
        return (f"{category} is used up: {fmt_amount(after)} of "
                f"{fmt_amount(budgeted)} spent this month")
    percent = after * 100 // budgeted
    return (f"{category} is at {percent}%: {fmt_amount(after)} of {fmt_amount(budgeted)} "
            f"spent, {fmt_amount(budgeted - after)} left this month")


Reader = Callable[[str, dt.date], dict[str, Envelope]]


class BudgetWatcher:
    def __init__(self, config, reader: Reader | None = None,
                 today: Callable[[], dt.date] = dt.date.today,
                 home_currency: str = HOME_CURRENCY):
        self.config = config
        self._reader = reader or self._read_actual
        self._today = today
        self._currency = home_currency
        self._snap: dict[str, tuple[str, dict[str, Envelope]]] = {}
        self._lock = threading.Lock()

    def owners(self) -> list[str]:
        return list(self.config.accounts) if self.config else []

    def check(self, owner: str, category: str, amount_minor: int,
              currency: str, when: dt.date) -> str | None:
        """Count a new payment and return its alert, if any."""
        if currency != self._currency or amount_minor <= 0:
            return None  # foreign amounts reach Actual as 0 until set by hand
        with self._lock:
            month, envelopes = self._snap.get(owner, ("", {}))
            if month != when.strftime("%Y-%m"):
                return None  # no snapshot yet, or a payment from another month
            env = envelopes.get(category.lower())
            if env is None:
                return None  # nothing budgeted for this category this month
            before = env.spent
            env.spent += amount_minor
            return alert_text(category, env.budgeted, before, env.spent)

    def refresh(self, owner: str) -> None:
        if owner not in self.owners():
            return
        today = self._today()
        try:
            envelopes = self._reader(owner, today)
        except Exception as e:  # keep the old snapshot, try again next push
            log.warning("budget refresh failed owner=%s error=%s", owner, type(e).__name__)
            return
        with self._lock:
            self._snap[owner] = (today.strftime("%Y-%m"), envelopes)
        log.info("budget refresh owner=%s categories=%d", owner, len(envelopes))

    def refresh_all_in_background(self) -> None:
        def run():
            for owner in self.owners():
                self.refresh(owner)
        threading.Thread(target=run, name="budget-refresh", daemon=True).start()

    def _read_actual(self, owner: str, today: dt.date) -> dict[str, Envelope]:
        from .actual_sync import open_actual

        c = self.config
        with open_actual(c, c.file_for(owner), c.encryption_for([owner])) as actual:
            return read_envelopes(actual.session, today)


def read_envelopes(session, month: dt.date) -> dict[str, Envelope]:
    """Budgeted and spent per category for the month, keyed by lower case
    category name. Categories with nothing budgeted are left out."""
    from actual.queries import get_budgets

    envelopes = {}
    for budget in get_budgets(session, month):
        if budget.category is None or not budget.amount:
            continue
        # balance is the month's net spending in the category, negative for
        # money out, so refunds lower it.
        spent = -int(round(budget.balance * 100))
        envelopes[budget.category.name.lower()] = Envelope(budget.amount, spent)
    return envelopes
