import json
from pathlib import Path

import pytest

from agent.antigravity import collect_antigravity, parse_usage
from agent.common import Unavailable


def test_quota_summary_preserves_cadence_and_model_buckets():
    report = json.loads(Path(__file__).with_name("fixtures").joinpath("antigravity.json").read_text())
    assert parse_usage(report) == {
        "source": "codexbar",
        "items": [
            {"title": "Gemini 5-hour", "remaining_percent": 74.65, "window_minutes": 300, "reset_at": "2030-02-01T02:30:00Z"},
            {"title": "Gemini weekly", "remaining_percent": None, "window_minutes": 10080, "reset_at": None},
            {"title": "Claude/GPT 5-hour", "remaining_percent": None, "window_minutes": 300, "reset_at": None},
            {"title": "Claude/GPT weekly", "remaining_percent": 0, "window_minutes": 10080, "reset_at": None},
        ],
    }
    with pytest.raises(Unavailable):
        parse_usage([{"provider": "antigravity", "usage": {"primary": {"usedPercent": 0}}}])


def test_selected_codexbar_account_is_passed_without_exposing_label(monkeypatch):
    sample = Path(__file__).with_name("fixtures").joinpath("antigravity.json").read_text()
    monkeypatch.setattr("agent.antigravity.which", lambda name: "/tmp/codexbar")

    def command(argv, timeout):
        assert argv[-4:] == ["--source", "auto", "--account", "desktop"]
        return sample

    monkeypatch.setattr("agent.antigravity.command_output", command)
    result = collect_antigravity({"account": "desktop"})
    assert result["account_scoped"] is True
    assert "desktop" not in json.dumps(result)
