import json

from budget_sms.categories import DEFAULT, Categorizer


def test_first_match_wins_and_ignores_case():
    c = Categorizer([{"pattern": "GIFT", "category": "Gifts"},
                     {"pattern": "MARKET|SHOP", "category": "Groceries"}])
    assert c.categorize("Corner Market 7") == "Groceries"
    assert c.categorize("GIFT SHOP") == "Gifts"
    assert c.categorize("MOVIE THEATER 1") == DEFAULT


def test_missing_file_means_no_rules(tmp_path):
    assert Categorizer.from_file(tmp_path / "nope.json").categorize("MARKET") == DEFAULT


def test_example_file_loads():
    from pathlib import Path

    path = Path(__file__).parent.parent / "categories.example.json"
    rules = json.loads(path.read_text())["rules"]
    assert rules and Categorizer.from_file(path).categorize("WOLT") == "Food delivery"
