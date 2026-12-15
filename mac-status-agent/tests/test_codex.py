import json
import subprocess
import sys
from pathlib import Path

import pytest

from agent import codex
from agent.common import CollectionError, RateLimited, Unavailable

FIXTURES = Path(__file__).with_name("fixtures")


def test_rpc_windows_match_duration_even_when_swapped():
    data = json.loads((FIXTURES / "codex_rate_limits.json").read_text())
    value = codex.parse_rate_limits(data["account"], data["limits"])
    assert value["plan_type"] == "plus"
    assert value["five_hour"]["remaining_percent"] == 88
    assert value["weekly"]["remaining_percent"] == 17
    assert value["weekly"]["reset_at"] == "2026-05-28T20:26:40+00:00"


def test_wham_windows_with_missing_and_fractional_values():
    windows = dict(primary_window={"used_percent": 4.25, "reset_at": 1779000000})
    result = codex.parse_wham({"rate_limit": windows, "plan_type": "pro"})
    assert result["five_hour"]["remaining_percent"] == 95.75
    assert result["weekly"] == {"remaining_percent": None, "reset_at": None}
    with pytest.raises(Unavailable):
        codex.parse_wham({"rate_limit": {}})


def test_token_usage_builds_seven_days_and_distinguishes_missing_from_zero():
    sample = {
        "summary": {"lifetimeTokens": 5000},
        "dailyUsageBuckets": [
            {"startDate": "2026-11-19", "tokens": 42},
            {"startDate": "2026-11-18", "tokens": 0},
            {"startDate": "2026-11-17", "tokens": True},
            {"startDate": "2026-11-12", "tokens": 12},
            {"startDate": "2026-11-99", "tokens": 100},
        ],
    }
    usage = codex.parse_token_usage(sample)
    assert usage["status"] == "ok"
    assert usage["lifetime_tokens"] == 5000
    assert [day["date"] for day in usage["daily"]] == [f"2026-11-{day}" for day in range(13, 20)]
    assert [day["tokens"] for day in usage["daily"]] == [None, None, None, None, None, 0, 42]
    assert codex.parse_token_usage({"summary": {"lifetimeTokens": 0}})["status"] == "ok"
    assert codex.parse_token_usage({"summary": {"lifetimeTokens": True}})["status"] == "unavailable"


def test_provider_fallback_does_not_expose_raw_errors(monkeypatch, tmp_path):
    (tmp_path / "config.toml").write_text('model_provider = "relay"')

    def fail(_root):
        raise CollectionError("请求失败")

    monkeypatch.setattr(codex, "rpc_usage", fail)
    monkeypatch.setattr(codex, "wham_usage", fail)
    result = codex.collect_codex(tmp_path)
    assert result["status"] == "unavailable"
    assert result["source_note"] == codex.PROXY_NOTE
    assert result["updated_at"] is None

    monkeypatch.setattr(codex, "wham_usage", lambda _root: {"plan_type": "plus"})
    result = codex.collect_codex(tmp_path)
    assert result["source"] == "wham"
    assert result["source_note"] == codex.PROXY_NOTE


def test_provider_note_identifies_alternate_base_url(tmp_path):
    config = tmp_path / "config.toml"
    config.write_text('openai_base_url = "https://api.openai.com/v1"')
    assert codex.provider_note(tmp_path) is None
    config.write_text('openai_base_url = "https://relay.invalid/v1"')
    assert codex.provider_note(tmp_path) == codex.PROXY_NOTE


def test_rpc_429_does_not_try_the_fallback(monkeypatch, tmp_path):
    def throttle(_root):
        raise RateLimited("HTTP 429")

    monkeypatch.setattr(codex, "rpc_usage", throttle)
    monkeypatch.setattr(codex, "wham_usage", lambda *_: pytest.fail("429 must not trigger fallback"))
    with pytest.raises(RateLimited):
        codex.collect_codex(tmp_path)


@pytest.mark.parametrize("usage_code", [None, -32601, 429])
def test_rpc_sends_handshake_and_preserves_quota_with_optional_usage(usage_code):
    server = """
import json, sys
def read(method, identifier=None):
    msg = json.loads(sys.stdin.readline())
    assert "jsonrpc" not in msg and msg["method"] == method
    assert msg.get("id") == identifier
def respond(identifier, result):
    print(json.dumps(dict(id=identifier, result=result)), flush=True)
read("initialize", 1)
respond(1, {})
read("initialized")
read("account/read", 2)
read("account/rateLimits/read", 3)
respond(3, {"rateLimits": {}})
respond(2, {"account": None})
read("account/usage/read", 4)
code = json.loads(sys.argv[1])
if code is None:
    respond(4, {"summary": {"lifetimeTokens": 12}})
else:
    print(json.dumps({"id": 4, "error": {"code": code}}), flush=True)
"""
    with subprocess.Popen([sys.executable, "-c", server, json.dumps(usage_code)],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        account, limits, usage = codex.read_rpc(proc)
    assert (account, limits) == ({"account": None}, {"rateLimits": {}})
    if usage_code is None:
        assert usage == {"summary": {"lifetimeTokens": 12}}
    elif usage_code == 429:
        assert isinstance(usage, RateLimited)
    else:
        assert isinstance(usage, CollectionError)
        assert not isinstance(usage, RateLimited)
