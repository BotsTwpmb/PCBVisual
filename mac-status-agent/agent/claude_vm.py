import json
import math
import re
import shlex
import subprocess
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .common import Unavailable, command_output, number
from .schema import CLAUDE_WINDOW

PACIFIC = ZoneInfo("America/Los_Angeles")

GUEST_TASKS = r'''
import json
import os
import subprocess
from pathlib import Path

rows = []
sessions = Path.home() / '.claude' / 'sessions'
processes = subprocess.check_output(['/bin/ps', '-axo', 'pid=,uid=,comm='], text=True)
for line in processes.splitlines():
    pid, uid, command = line.strip().split(maxsplit=2)
    if int(uid) != os.getuid() or Path(command).name != 'claude':
        continue
    try:
        session = json.loads((sessions / (pid + '.json')).read_text())
        if session.get('pid') != int(pid):
            session = {}
    except (OSError, ValueError):
        session = {}
    name = session.get('name')
    cwd = session.get('cwd')
    rows.append({
        'pid': int(pid), 'title': name[:48] if isinstance(name, str) and name else
            Path(cwd).name[:48] if isinstance(cwd, str) else 'Claude Code',
        'status': session.get('status'), 'started': session.get('startedAt'),
    })
print(json.dumps(rows))
'''


def guest_command(vm, command, timeout):
    try:
        return command_output([
            "/usr/local/bin/prlctl", "exec", vm, "--current-user", "/bin/sh", "-c", shlex.quote(command),
        ], timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise Unavailable("无法读取 Parallels 来宾系统") from None


def parse_tasks(rows, now):
    states = {"busy": "running", "waiting": "waiting", "idle": "idle"}
    result = []
    for row in rows:
        if not isinstance(row.get("pid"), int) or row["pid"] <= 0:
            continue
        title = row.get("title")
        title = re.sub(r"[\x00-\x1f\x7f]", " ", title).strip() if isinstance(title, str) else ""
        started = number(row.get("started"))
        result.append({
            "pid": row["pid"], "title": title[:48] or "Claude Code",
            "state": states.get(row.get("status"), "process"),
            "elapsed_seconds": int(now - started / 1000) if started and 0 < started / 1000 <= now else None,
        })
    priority = {"waiting": 0, "running": 1, "process": 2, "idle": 3}
    result.sort(key=lambda row: (priority[row["state"]], row["pid"]))
    return {"items": result[:6], "count": len(result)}


def collect_claude_tasks(vm):
    command = "/usr/bin/python3 -c " + shlex.quote(GUEST_TASKS)
    return parse_tasks(json.loads(guest_command(vm, command, timeout=4)), time.time())


def parse_quota(sample, now):
    result = {"five_hour": dict(CLAUDE_WINDOW), "weekly": dict(CLAUDE_WINDOW)}
    fetched = number(sample.get("sampled_at"))
    if fetched is None or not 0 < fetched <= now + 60:
        raise Unavailable("等待 Claude Code 原生状态栏的新读数")
    stale = now - fetched > 900
    for source, key in (("five_hour", "five_hour"), ("seven_day", "weekly")):
        window = sample.get(source) or {}
        used = number(window.get("used_percentage"))
        reset = number(window.get("resets_at"))
        if used is None or not 0 <= used <= 100:
            continue
        if reset is None and stale or reset is not None and reset <= now:
            continue
        try:
            instant = datetime.fromtimestamp(math.floor(reset), timezone.utc) if reset else None
        except (OSError, ValueError, OverflowError):
            instant = None
        result[key] = {
            "remaining_percent": round(100 - used, 2),
            "reset_at": instant.isoformat() if instant else None,
            "reset_at_pacific": instant.astimezone(PACIFIC).strftime("%m-%d %H:%M %Z") if instant else None,
        }
    if all(window["remaining_percent"] is None for window in result.values()):
        raise Unavailable("虚拟机未返回 Claude 订阅额度")
    return {**result, "status": "stale" if stale else "ok",
            "sampled_at": datetime.fromtimestamp(fetched, timezone.utc).isoformat(timespec="seconds")}


def collect_claude_quota(vm):
    command = '/bin/cat "$HOME/.local/share/pcbvisual/claude-quota.json" 2>/dev/null || printf "{}"'
    return parse_quota(json.loads(guest_command(vm, command, timeout=4)), time.time())
