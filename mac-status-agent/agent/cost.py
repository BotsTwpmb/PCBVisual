"""Estimate Codex API-equivalent spend from local session logs.

Reads ~/.codex/sessions/**/*.jsonl and ~/.codex/archived_sessions/*.jsonl
(or the same folders under $CODEX_HOME). Only token_count, turn_context and
session_meta lines are parsed; prompts and responses are never read into the
result. Pricing follows the CodexBar local-log method: cached input is a
subset of input, reasoning is a subset of output, and a request above 272K
input tokens uses the long-context rates.
"""

import json
import os
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from .common import Unavailable, number

WINDOW_DAYS = 30
LONG_CONTEXT = 272_000

# USD per 1M tokens: (input, cached input, output), optional long-context rates.
# Source: CodexBar bundled table (docs/model-pricing.md). Override in config.toml.
PRICES = {
    "gpt-5": (1.25, 0.125, 10),
    "gpt-5-codex": (1.25, 0.125, 10),
    "gpt-5-mini": (0.25, 0.025, 2),
    "gpt-5-nano": (0.05, 0.005, 0.4),
    "gpt-5-pro": (15, 15, 120),
    "gpt-5.1": (1.25, 0.125, 10),
    "gpt-5.1-codex": (1.25, 0.125, 10),
    "gpt-5.1-codex-max": (1.25, 0.125, 10),
    "gpt-5.1-codex-mini": (0.25, 0.025, 2),
    "gpt-5.2": (1.75, 0.175, 14),
    "gpt-5.2-codex": (1.75, 0.175, 14),
    "gpt-5.2-pro": (21, 21, 168),
    "gpt-5.3-codex": (1.75, 0.175, 14),
    "gpt-5.3-codex-spark": (0, 0, 0),
    "gpt-5.4": (2.5, 0.25, 15, (5, 0.5, 22.5)),
    "gpt-5.4-mini": (0.75, 0.075, 4.5),
    "gpt-5.4-nano": (0.2, 0.02, 1.25),
    "gpt-5.4-pro": (30, 30, 180, (60, 60, 270)),
    "gpt-5.5": (5, 0.5, 30, (10, 1, 45)),
    "gpt-5.5-pro": (30, 30, 180, (60, 60, 270)),
    "gpt-5.5-cyber": (12.5, 1.25, 75),
    "gpt-5.6-sol": (4, 0.4, 20, (8, 0.8, 30)),
    "gpt-5.6-terra": (2, 0.2, 12, (4, 0.4, 18)),
    "gpt-5.6-luna": (0.2, 0.02, 1.2, (0.4, 0.04, 1.8)),
    "gpt-5.6-cyber": (12.5, 1.25, 75),
    "gpt-6-astra": (10, 1, 50, (20, 2, 75)),
    "gpt-6-sol": (2, 0.2, 10, (4, 0.4, 15)),
    "gpt-6-luna": (0.1, 0.01, 0.5, (0.2, 0.02, 0.75)),
    "gpt-6.1-sol": (2, 0.1, 10, (4, 0.2, 15)),
    "gpt-6.1-terra": (1, 0.05, 5, (2, 0.1, 7.5)),
    "gpt-6.2-sol": (2, 0.1, 10, (4, 0.2, 15)),
    "gpt-6.2-astra": (8, 0.4, 40, (16, 0.8, 60)),
    "codex-auto-review": (0, 0, 0),  # Free for ChatGPT-signed-in Codex.
}
ALIASES = {"gpt-5.6": "gpt-5.6-sol"}
FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens")
MARKERS = ('"token_count"', '"turn_context"')


def codex_home():
    custom = os.environ.get("CODEX_HOME", "").strip()
    return Path(custom).expanduser() if custom else Path.home() / ".codex"


def normalize_model(name, prices):
    if not isinstance(name, str) or not name.strip():
        return None
    model = name.strip().lower().removeprefix("openai/")
    model = ALIASES.get(model, model)
    if model not in prices:
        base = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model)
        if base in prices:
            model = base
    return model


def load_prices(config):
    """Bundled prices plus [codex_cost.prices."model"] overrides from config.toml."""
    prices = dict(PRICES)
    overrides = (config or {}).get("prices", {})
    for model, rate in overrides.items() if isinstance(overrides, dict) else ():
        if not isinstance(rate, dict):
            continue
        values = [number(rate.get(key)) for key in ("input", "cached", "output")]
        if all(value is not None and value >= 0 for value in values):
            prices[model.strip().lower()] = tuple(values)
    return prices


def request_cost(model, usage, request_input, prices):
    rate = prices.get(model)
    if rate is None:
        return None
    if len(rate) > 3 and request_input > LONG_CONTEXT:
        rate = rate[3]
    total_input, cached, output = usage
    cached = min(cached, total_input)
    return ((total_input - cached) * rate[0] + cached * rate[1] + output * rate[2]) / 1e6


def usage_tuple(value):
    if not isinstance(value, dict):
        return None
    parts = [number(value.get(key)) or 0 for key in FIELDS]
    return tuple(max(0, int(part)) for part in parts)


def local_day(stamp):
    if not isinstance(stamp, str):
        return None
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment.astimezone() if moment.tzinfo else moment).date()


def parse_session(lines, prices, since):
    """Return {date: [usd, tokens, unpriced_requests]} for one rollout file.

    Counts deltas of the cumulative total so repeated or replayed events are
    not counted twice. The first event only counts its own request, so a
    resumed or forked session does not re-count inherited history.
    """
    days = {}
    model = None
    previous = None
    for line in lines:
        if not any(marker in line for marker in MARKERS):
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        payload = entry.get("payload") if isinstance(entry, dict) else None
        if not isinstance(payload, dict):
            continue
        if entry.get("type") == "turn_context":
            model = normalize_model(payload.get("model"), prices) or model
            continue
        if payload.get("type") != "token_count" or not isinstance(payload.get("info"), dict):
            continue
        info = payload["info"]
        total = usage_tuple(info.get("total_token_usage"))
        last = usage_tuple(info.get("last_token_usage"))
        if total is None and last is None:
            continue
        if total is not None and total == previous:
            continue  # exact replay of an already counted snapshot
        if previous is None or total is None:
            delta = last or total
        else:
            delta = tuple(now - before for now, before in zip(total, previous))
            if any(part < 0 for part in delta):
                delta = last or (0, 0, 0)  # counters reset; trust the per-request figure
        if total is not None:
            previous = total
        day = local_day(entry.get("timestamp"))
        if day is None or day < since or not any(delta):
            continue
        request_input = last[0] if last else delta[0]
        cost = request_cost(model, delta, request_input, prices)
        bucket = days.setdefault(day, [0.0, 0, 0])
        bucket[1] += delta[0] + delta[2]
        if cost is None:
            bucket[2] += 1
        else:
            bucket[0] += cost
    return days


class CodexCost:
    """Collector with a per-file cache keyed by (mtime, size)."""

    def __init__(self, config=None, home=None, today=None):
        self.prices = load_prices(config)
        self.home = home
        self.today = today
        self.cache = {}

    def files(self, since):
        root = self.home or codex_home()
        sessions, archived = root / "sessions", root / "archived_sessions"
        if not sessions.is_dir() and not archived.is_dir():
            raise Unavailable("这台 Mac 没有 Codex 会话日志")
        cutoff = datetime.combine(since, datetime.min.time()).timestamp()
        seen = {}
        for folder, pattern in ((sessions, "**/*.jsonl"), (archived, "*.jsonl")):
            if not folder.is_dir():
                continue
            for path in folder.glob(pattern):
                try:
                    stat = path.stat()
                except OSError:
                    continue
                # An active and an archived copy of one rollout count once.
                if stat.st_mtime >= cutoff and path.name not in seen:
                    seen[path.name] = (path, stat)
        return seen.values()

    def __call__(self):
        today = self.today or date.today()
        since = today - timedelta(days=WINDOW_DAYS - 1)
        totals = {}
        live = set()
        for path, stat in self.files(since):
            key = (stat.st_mtime_ns, stat.st_size)
            cached = self.cache.get(path)
            if cached is None or cached[0] != key or cached[2] != since:
                with path.open(encoding="utf-8", errors="replace") as handle:
                    cached = (key, parse_session(handle, self.prices, since), since)
                self.cache[path] = cached
            live.add(path)
            for day, (usd, tokens, unpriced) in cached[1].items():
                bucket = totals.setdefault(day, [0.0, 0, 0])
                bucket[0] += usd
                bucket[1] += tokens
                bucket[2] += unpriced
        for stale in set(self.cache) - live:
            del self.cache[stale]
        daily = []
        for offset in range(WINDOW_DAYS):
            day = since + timedelta(days=offset)
            usd, tokens, unpriced = totals.get(day, (0.0, 0, 0))
            daily.append({
                "date": day.isoformat(), "usd": round(usd, 4), "tokens": tokens,
                "unpriced_requests": unpriced,
            })
        return {"currency": "USD", "sessions": len(live), "daily": daily}
