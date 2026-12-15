import json
from pathlib import Path

import pytest

from agent.common import CollectionError, Unavailable
from agent.deepseek import collect_deepseek, parse_balance, read_api_key

FIXTURES = Path(__file__).with_name("fixtures")


def test_parse_balance_prefers_cny_even_when_not_first():
    value = parse_balance(json.loads((FIXTURES / "deepseek_balance.json").read_text()))
    assert value == {
        "currency": "CNY", "total_balance": 8.51, "is_available": True,
        "balances": [{"currency": "USD", "total_balance": 3.50},
                     {"currency": "CNY", "total_balance": 8.51}],
    }
    assert parse_balance({"is_available": False, "balance_infos": []})["is_available"] is False
    with pytest.raises(CollectionError):
        parse_balance({"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "NaN"}]})


def test_missing_key_short_circuits_request(tmp_path, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert read_api_key(tmp_path) is None
    with pytest.raises(Unavailable, match="DEEPSEEK_API_KEY"):
        collect_deepseek(tmp_path)
