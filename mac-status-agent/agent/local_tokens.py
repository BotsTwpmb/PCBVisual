import json
import shlex
import subprocess
import time
from datetime import date
from pathlib import Path

from .antigravity import find_codexbar
from .claude_vm import guest_command
from .common import CollectionError, Unavailable, command_output, number


def parse_agy_tokens(payload):
    entry = next((row for row in payload if row.get("provider") == "antigravity"), {}) if isinstance(payload, list) else {}
    partial = entry.get("historyCoverageIsEstablished") is not True
    if entry.get("historyDays") != 7 or entry.get("reportingPeriod") != "rolling:7":
        raise Unavailable("CodexBar 没有返回最近七天 AGY Token 记录")
    totals_row = entry.get("totals") or {}
    totals = totals_row.get("totalTokens")
    daily = {}
    for row in entry.get("daily") or []:
        day, count = row.get("date"), row.get("totalTokens")
        if not isinstance(day, str) or type(count) is not int or count < 0 or day in daily:
            raise CollectionError("AGY Token 日汇总格式异常")
        try:
            if date.fromisoformat(day).isoformat() != day:
                raise ValueError
        except ValueError:
            raise CollectionError("AGY Token 日期格式异常") from None
        daily[day] = count
    if type(totals) is not int or totals < 0 or (partial and not daily):
        raise Unavailable("AGY Token 历史暂不可用")
    if totals != sum(daily.values()):
        raise CollectionError("AGY Token 总数与日汇总不一致")
    usd = number(totals_row.get("totalCost")) if entry.get("currencyCode") == "USD" else None
    coverage = totals_row.get("coverage") or {}
    cost_partial = partial or coverage.get("unpriced") != 0 or coverage.get("unmetered") != 0
    return {"total_tokens": totals, "daily": [{"date": day, "tokens": daily[day]} for day in sorted(daily)],
            "partial": partial, "source": "codexbar_local", "usd": round(usd, 4) if usd is not None and usd >= 0 else None,
            "cost_partial": cost_partial}


def collect_agy_tokens():
    cli = find_codexbar()
    try:
        output = command_output([
            "/usr/bin/sandbox-exec", "-p", "(version 1) (allow default) (deny network*) (deny file-write*)",
            cli, "cost", "--provider", "antigravity", "--days", "7", "--format", "json", "--refresh",
        ], timeout=45)
    except subprocess.CalledProcessError:
        raise Unavailable("CodexBar 未能只读扫描 AGY Token 历史") from None
    return parse_agy_tokens(json.loads(output))


def collect_claude_tokens(vm):
    source = Path(__file__).with_name("claude_tokens.py").read_text(encoding="utf-8")
    command = "/usr/bin/python3 -c " + shlex.quote(source)
    try:
        output = guest_command(vm, command, timeout=40)
    except Unavailable:
        time.sleep(0.75)
        output = guest_command(vm, command, timeout=40)
    data = json.loads(output)
    if data.get("total_tokens") is None:
        raise Unavailable("虚拟机近七天没有可汇总的 Claude Code Token 记录")
    return {**data, "source": "parallels_native_logs"}
