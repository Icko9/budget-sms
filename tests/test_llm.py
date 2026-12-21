import json
from types import SimpleNamespace

from budget_sms.llm import LlmCategorizer, system_prompt


def reply(text, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    def __init__(self, result):
        self.result, self.calls = result, []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


CATS = ["Groceries", "Fuel", "Uncategorized", "Groceries"]


def test_picks_from_the_list():
    client = FakeClient(reply(json.dumps({"category": "Fuel"})))
    llm = LlmCategorizer(CATS, client, "some-model", country="North Macedonia")
    assert llm.categories == ["Groceries", "Fuel"]
    assert llm.categorize("GAS STATION 3", "SKOPJE") == "Fuel"
    call = client.calls[0]
    assert call["model"] == "some-model"
    assert call["messages"][0]["content"] == "Merchant: GAS STATION 3\nCity: SKOPJE"
    enum = call["output_config"]["format"]["schema"]["properties"]["category"]["enum"]
    assert enum == ["Groceries", "Fuel", "Uncategorized"]
    assert "North Macedonia" in call["system"]


def test_unsure_or_broken_answers_give_none():
    for result in (reply('{"category": "Uncategorized"}'), reply('{"category": "Yachts"}'),
                   reply("not json"), reply("{}"), reply("", stop="max_tokens"),
                   RuntimeError("network down")):
        assert LlmCategorizer(CATS, FakeClient(result), "m").categorize("X") is None


def test_off_without_key_or_categories(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("LLM_CATEGORIES", '["Fuel"]')
    assert LlmCategorizer.from_env() is None
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("LLM_CATEGORIES", "[]")
    assert LlmCategorizer.from_env() is None


def test_prompt_without_country():
    assert "from a bank" not in system_prompt("")
