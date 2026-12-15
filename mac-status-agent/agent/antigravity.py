import json
from pathlib import Path
from shutil import which

from .common import CollectionError, Unavailable, command_output, number

QUOTA_PREFIX = "antigravity-quota-summary-"
DISPLAY_WINDOWS = (
    ("gemini-5h", "Gemini 5-hour", 300),
    ("gemini-weekly", "Gemini weekly", 10080),
    ("3p-5h", "Claude/GPT 5-hour", 300),
    ("3p-weekly", "Claude/GPT weekly", 10080),
)


def parse_usage(data):
    if not isinstance(data, list):
        raise CollectionError("CodexBar 返回格式不符合预期")
    report = next((item for item in data if item.get("provider") == "antigravity"), {})
    usage = report.get("usage") or {}
    reported = {}
    for row in usage.get("extraRateWindows", []):
        key = row.get("id", "")
        if not key.startswith(QUOTA_PREFIX):
            continue
        bucket = key.removeprefix(QUOTA_PREFIX)
        if "argon" in bucket.split("-"):
            continue
        window = row.get("window", {})
        used = number(window.get("usedPercent"))
        remaining = None
        if window.get("usageKnown") is not False and used is not None and 0 <= used <= 100:
            remaining = round(100 - used, 2)
        title = row.get("title")
        if not isinstance(title, str) or not title.strip():
            continue
        reported[bucket] = {
            "title": title[:48], "remaining_percent": remaining,
            "window_minutes": number(window.get("windowMinutes")),
            "reset_at": window.get("resetsAt"),
        }
    if not any(row["remaining_percent"] is not None for row in reported.values()):
        raise Unavailable("CodexBar 未返回已测量的 Antigravity 额度")
    items = [
        reported.pop(key, {"title": title, "remaining_percent": None, "window_minutes": minutes, "reset_at": None})
        for key, title, minutes in DISPLAY_WINDOWS
    ]
    return {"items": items + list(reported.values())[:1], "source": "codexbar"}


def find_codexbar():
    cli = which("codexbar")
    if cli is None:
        for directory in (Path("/Applications"), Path.home() / "Applications"):
            helper = directory / "CodexBar.app" / "Contents" / "Helpers" / "CodexBarCLI"
            if helper.is_file():
                cli = str(helper)
                break
    if cli is None:
        raise Unavailable("未找到 CodexBar CLI")
    return cli


def collect_antigravity(config=None):
    cli = find_codexbar()
    account = (config or {}).get("account")
    selected = isinstance(account, str) and bool(account.strip())
    arguments = [cli, "usage", "--provider", "antigravity", "--format", "json", "--no-credits"]
    if selected:
        arguments += ["--source", "auto", "--account", account.strip()]
    else:
        arguments += ["--source", "cli"]
    output = command_output(arguments, timeout=30)
    return {**parse_usage(json.loads(output)), "account_scoped": selected}
