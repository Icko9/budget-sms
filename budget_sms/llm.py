"""Ask Claude Haiku for a category when no regex rule matches a merchant.

Off unless ANTHROPIC_API_KEY and LLM_CATEGORIES are set. The answer is kept
per merchant in SQLite, so each new merchant costs one call. An error, a
refusal or a timeout leaves the payment Uncategorized.
"""
from __future__ import annotations

import json
import logging
import os

log = logging.getLogger("budget_sms.llm")

UNCATEGORIZED = "Uncategorized"


def system_prompt(country: str) -> str:
    where = f" from a bank in {country}" if country else ""
    return (
        f"You sort card payments{where} into budget categories. "
        "You get the merchant name as the bank printed it, often shortened or in "
        "capitals, and the city. Pick the category that fits the kind of business best. "
        f"If you can't tell what kind of business it is, pick {UNCATEGORIZED}."
    )


class LlmCategorizer:
    def __init__(self, categories: list[str], client, model: str, country: str = ""):
        self.categories = [c for c in dict.fromkeys(categories) if c != UNCATEGORIZED]
        self.model = model
        self.system = system_prompt(country)
        self._client = client

    @classmethod
    def from_env(cls) -> "LlmCategorizer | None":
        categories = json.loads(os.getenv("LLM_CATEGORIES", "[]"))
        if not os.getenv("ANTHROPIC_API_KEY") or not categories:
            return None
        import anthropic

        client = anthropic.Anthropic(timeout=30.0, max_retries=2)
        return cls(categories, client, os.getenv("LLM_MODEL", "claude-haiku-5-5"),
                   os.getenv("LLM_COUNTRY", "North Macedonia"))

    def categorize(self, merchant: str, location: str | None = None) -> str | None:
        """A category from the list, or None when Haiku couldn't tell or the call failed."""
        try:
            resp = self._client.messages.create(
                model=self.model,
                max_tokens=2048,
                system=self.system,
                output_config={
                    "effort": "low",
                    "format": {
                        "type": "json_schema",
                        "schema": {
                            "type": "object",
                            "properties": {
                                "category": {"type": "string",
                                             "enum": self.categories + [UNCATEGORIZED]},
                            },
                            "required": ["category"],
                            "additionalProperties": False,
                        },
                    },
                },
                messages=[{"role": "user",
                           "content": f"Merchant: {merchant}\nCity: {location or 'unknown'}"}],
            )
        except Exception as e:  # network, rate limit, bad key: stay Uncategorized
            log.warning("llm failed %s", type(e).__name__)
            return None

        if resp.stop_reason != "end_turn":
            log.warning("llm stop_reason=%s", resp.stop_reason)
            return None
        text = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            category = json.loads(text)["category"]
        except (ValueError, KeyError, TypeError):
            log.warning("llm gave unreadable output")
            return None
        return category if category in self.categories else None
