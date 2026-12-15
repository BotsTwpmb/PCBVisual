"""Read native Claude Code Token counts. This file also runs as-is in the VM."""

import json
import os
from datetime import datetime, time, timedelta
from pathlib import Path

COUNTERS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
# Anthropic standard API list price per million: input, 5m write, 1h write, read, output.
RATES = {
    "claude-opus-5-5": (4, 5, 8, .20, 20),
    "claude-sonnet-5-5": (2, 2.5, 4, .10, 10),
    "claude-haiku-5-5": (.10, .125, .20, .01, .50),
    "claude-opus-4-8": (5, 6.25, 10, .50, 25),
    "claude-opus-4-7": (5, 6.25, 10, .50, 25),
    "claude-opus-4-6": (5, 6.25, 10, .50, 25),
    "claude-sonnet-4-6": (3, 3.75, 6, .30, 15),
}


def request_usd(model, counts, usage):
    uncached, writes, reads, output = counts
    rate = RATES.get(model) if isinstance(model, str) else None
    if rate is None or usage.get("speed") not in (None, "standard", "fast") or usage.get("inference_geo") not in (None, "global", "us"):
        return None
    if model == "claude-haiku-5-5" and uncached + writes + reads > 100_000:
        rate = (.50, .625, 1, .05, 2.5)
    speed = 1
    if usage.get("speed") == "fast":
        if model != "claude-opus-5-5":
            return None
        speed = 2
    short = long = 0
    if writes:
        split = usage.get("cache_creation")
        if not isinstance(split, dict):
            return None
        short, long = (split.get(key, 0) for key in ("ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"))
        if any(type(value) is not int or value < 0 for value in (short, long)) or short + long != writes:
            return None
    locality = 1.1 if usage.get("inference_geo") == "us" else 1
    return sum(count * price for count, price in zip((uncached, short, long, reads, output), rate)) * speed * locality / 1e6


def scan(projects, today):
    since = today - timedelta(days=6)
    cutoff = datetime.combine(since, time.min).timestamp()
    events = {}
    partial = False
    for path in projects.rglob("*.jsonl"):
        try:
            if path.is_symlink() or path.stat().st_mtime < cutoff:
                continue
            with path.open("rb") as file:
                for line in file:
                    if b'"assistant"' not in line or b'"usage"' not in line:
                        continue
                    try:
                        entry = json.loads(line)
                    except (ValueError, UnicodeError):
                        partial |= line.endswith(b"\n")
                        continue
                    if not isinstance(entry, dict) or entry.get("type") != "assistant":
                        continue
                    message = entry.get("message")
                    usage = message.get("usage") if isinstance(message, dict) else None
                    if not isinstance(usage, dict) or message.get("model") == "<synthetic>":
                        continue
                    try:
                        stamp = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
                        if stamp.utcoffset() is None:
                            raise ValueError("timestamp has no offset")
                        day = stamp.astimezone().date()
                    except (AttributeError, KeyError, ValueError, OverflowError):
                        partial = True
                        continue
                    if not since <= day <= today:
                        continue
                    identifier = message.get("id")
                    request = entry.get("requestId") or entry.get("request_id")
                    session = entry.get("sessionId") or entry.get("session_id")
                    scope = request or session
                    counts = [usage.get(key, 0) if key.startswith("cache_") else usage.get(key) for key in COUNTERS]
                    if any(type(value) is not int or value < 0 for value in counts) or not all(
                        isinstance(value, str) and value.strip() for value in (identifier, scope)
                    ):
                        partial = True
                        continue
                    key = (bool(request), scope, identifier)
                    candidate = (not entry.get("isSidechain", False), stamp, sum(counts), day)
                    previous = events.get(key)
                    # Replayed chunks carry cumulative usage. Keep the newest complete chunk.
                    if previous is None or candidate >= previous[:4]:
                        events[key] = (*candidate, request_usd(message.get("model"), counts, usage))
        except OSError:
            partial = True

    if not events:
        return {"total_tokens": None, "daily": [], "partial": partial, "usd": None, "cost_partial": partial}
    totals = {}
    priced = []
    unpriced = 0
    for _, _, count, day, usd in events.values():
        totals[day] = totals.get(day, 0) + count
        if usd is None:
            unpriced += 1
        else:
            priced.append(usd)
    daily = [
        {"date": day.isoformat(), "tokens": totals.get(day, None if partial else 0)}
        for day in (since + timedelta(days=index) for index in range(7))
    ]
    return {"total_tokens": sum(totals.values()), "daily": daily, "partial": partial,
            "usd": round(sum(priced), 4) if priced else None, "cost_partial": partial or bool(unpriced)}


if __name__ == "__main__":
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser()
    print(json.dumps(scan(root / "projects", datetime.now().date())))
