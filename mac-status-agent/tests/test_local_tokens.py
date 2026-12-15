import json
from datetime import date, datetime, time, timedelta

import pytest

from agent.claude_tokens import request_usd, scan
from agent.common import CollectionError, Unavailable
from agent.local_tokens import parse_agy_tokens


def test_claude_deduplicates_streams_and_sums_cache(tmp_path):
    today = date.today()
    local = datetime.combine(today, time(12)).astimezone()

    def event(request, output, second=0, sidechain=False):
        return {"type": "assistant", "requestId": request, "isSidechain": sidechain,
                "timestamp": (local + timedelta(seconds=second)).isoformat(),
                "message": {"id": "msg_1", "usage": {"input_tokens": 11, "output_tokens": output,
                    "cache_creation_input_tokens": 17, "cache_read_input_tokens": 100}}}

    entries = [event("req_1", 2), event("req_1", 40, 1), event("req_2", 4)]
    (tmp_path / "session.jsonl").write_text("\n".join(map(json.dumps, entries)) + "\n")
    (tmp_path / "mirror.jsonl").write_text(json.dumps(event("req_1", 999, 9, sidechain=True)))
    usage = scan(tmp_path, today)
    assert usage["partial"] is False
    assert usage["total_tokens"] == 300
    assert usage["daily"][-1] == {"date": today.isoformat(), "tokens": 300}


def test_claude_never_publishes_unknown_history_as_zero(tmp_path):
    today = date.today()
    assert scan(tmp_path, today)["total_tokens"] is None
    row = {"type": "assistant", "timestamp": datetime.now().astimezone().isoformat(),
           "message": {"usage": {"input_tokens": 0, "output_tokens": 0}}}
    (tmp_path / "session.jsonl").write_text(json.dumps(row))
    assert scan(tmp_path, today) == {"total_tokens": None, "daily": [], "partial": True,
                                    "usd": None, "cost_partial": True}


def test_claude_estimates_each_cache_tier_and_long_haiku():
    usage = {"cache_creation": {"ephemeral_5m_input_tokens": 1_000_000, "ephemeral_1h_input_tokens": 2_000_000}}
    assert request_usd("claude-opus-5-5", (1_000_000, 3_000_000, 1_000_000, 1_000_000), usage) == pytest.approx(45.2)
    assert request_usd("claude-haiku-5-5", (100_000, 0, 0, 0), {}) == pytest.approx(.01)
    assert request_usd("claude-haiku-5-5", (100_000, 0, 10_000, 0), {}) == pytest.approx(.0505)
    assert request_usd("claude-opus-5-5", (0, 10, 0, 0), {}) is None
    assert request_usd("unknown", (100_000, 0, 0, 0), {}) is None


def test_agy_partial_report_preserves_measured_daily_totals():
    report = {"provider": "antigravity", "historyDays": 7, "reportingPeriod": "rolling:7", "currencyCode": "USD",
              "historyCoverageIsEstablished": False, "totals": {"totalTokens": 51, "totalCost": 3.25},
              "daily": [{"date": "2026-12-02", "totalTokens": 31}, {"date": "2026-12-01", "totalTokens": 20}]}
    assert parse_agy_tokens([report]) == {"total_tokens": 51, "partial": True, "source": "codexbar_local", "usd": 3.25, "cost_partial": True,
        "daily": [{"date": "2026-12-01", "tokens": 20}, {"date": "2026-12-02", "tokens": 31}]}
    with pytest.raises(CollectionError):
        parse_agy_tokens([{**report, "totals": {"totalTokens": 50}}])
    with pytest.raises(Unavailable):
        parse_agy_tokens([{**report, "daily": [], "totals": {"totalTokens": 0}}])
