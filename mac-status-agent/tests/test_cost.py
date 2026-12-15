import json
import os
import time
from datetime import date, datetime, timezone

import pytest

from agent.common import Unavailable
from agent.cost import PRICES, CodexCost, load_prices, parse_session

DAY = date(2026, 11, 19)


def stamp(hour):
    # Midday UTC stays on the same calendar day in any UTC-11..UTC+11 zone.
    return datetime(2026, 11, 19, hour, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def usage(inp, cached, out):
    return {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
            "reasoning_output_tokens": 0, "total_tokens": inp + out}


def token_line(total, last, hour=12):
    return json.dumps({"timestamp": stamp(hour), "type": "event_msg", "payload": {
        "type": "token_count", "info": {"total_token_usage": usage(*total), "last_token_usage": usage(*last)},
    }})


def model_line(model):
    return json.dumps({"timestamp": stamp(11), "type": "turn_context", "payload": {"model": model}})


def test_cached_input_is_a_subset_and_replays_count_once():
    lines = [
        model_line("gpt-5-codex"),
        '{"type":"response_item","payload":{"content":"prompt text is ignored"}}',
        token_line((1_000_000, 800_000, 100_000), (1_000_000, 800_000, 100_000)),
        token_line((1_000_000, 800_000, 100_000), (1_000_000, 800_000, 100_000)),  # replay
        token_line((2_000_000, 1_600_000, 200_000), (1_000_000, 800_000, 100_000)),
    ]
    usd, tokens, unpriced = parse_session(lines, PRICES, DAY)[DAY]
    # Two requests: 200K fresh input, 800K cached, 100K output each.
    per_request = 0.2 * 1.25 + 0.8 * 0.125 + 0.1 * 10
    assert usd == pytest.approx(2 * per_request)
    assert tokens == 2_200_000
    assert unpriced == 0


def test_resumed_session_counts_only_its_own_first_request():
    lines = [model_line("gpt-5.2-codex"), token_line((9_000_000, 0, 900_000), (1000, 0, 100))]
    usd, tokens, _ = parse_session(lines, PRICES, DAY)[DAY]
    assert tokens == 1100
    assert usd == pytest.approx((1000 * 1.75 + 100 * 14) / 1e6)


def test_long_context_rates_and_unknown_models():
    long_request = (300_000, 0, 1000)
    lines = [model_line("openai/gpt-5.5-2026-04-01"), token_line(long_request, long_request)]
    usd, _, _ = parse_session(lines, PRICES, DAY)[DAY]
    assert usd == pytest.approx((300_000 * 10 + 1000 * 45) / 1e6)

    unknown = [model_line("mystery-model"), token_line((10, 0, 1), (10, 0, 1))]
    usd, tokens, unpriced = parse_session(unknown, PRICES, DAY)[DAY]
    assert (usd, tokens, unpriced) == (0, 11, 1)


def test_config_override_prices_a_model():
    prices = load_prices({"prices": {"mystery-model": {"input": 1, "cached": 0.1, "output": 2}}})
    lines = [model_line("mystery-model"), token_line((1_000_000, 0, 0), (1_000_000, 0, 0))]
    assert parse_session(lines, prices, DAY)[DAY][0] == pytest.approx(1)


@pytest.mark.parametrize(("model", "cost"), [
    ("gpt-6.2-sol", 0.97),
    ("gpt-6.2-astra", 3.88),
    ("codex-auto-review", 0),
])
def test_current_codex_models_are_priced(model, cost):
    sample = (300_000, 100_000, 10_000)
    usd, tokens, unpriced = parse_session([model_line(model), token_line(sample, sample)], PRICES, DAY)[DAY]
    assert usd == pytest.approx(cost)
    assert tokens == 310_000 and unpriced == 0


def test_collector_dedupes_archived_copies_and_reports_missing_logs(tmp_path):
    with pytest.raises(Unavailable):
        CodexCost(home=tmp_path, today=DAY)()

    body = "\n".join([model_line("gpt-5"), token_line((1_000_000, 0, 0), (1_000_000, 0, 0))])
    active = tmp_path / "sessions/2026/11/19/rollout-a.jsonl"
    archived = tmp_path / "archived_sessions/rollout-a.jsonl"
    for path in (active, archived):
        path.parent.mkdir(parents=True)
        path.write_text(body)
        os.utime(path, (time.time(), time.time()))
    result = CodexCost(home=tmp_path, today=DAY)()
    assert result["sessions"] == 1
    assert len(result["daily"]) == 30
    assert result["daily"][-1] == {"date": "2026-11-19", "usd": 1.25, "tokens": 1_000_000, "unpriced_requests": 0}
