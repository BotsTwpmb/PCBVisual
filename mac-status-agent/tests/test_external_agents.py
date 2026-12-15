import fcntl
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.agy_tasks import collect_agy_tasks
from agent.claude_vm import parse_quota, parse_tasks
from agent.common import Unavailable


def test_claude_quota_independent_windows_and_no_expired_values():
    sample = {
        "sampled_at": 1000,
        "five_hour": {"used_percentage": 23.5, "resets_at": 1500},
        "seven_day": {"used_percentage": 41.2, "resets_at": 2000},
    }
    result = parse_quota(sample, 1100)
    assert result["five_hour"] == {"remaining_percent": 76.5, "reset_at": "1970-01-01T00:25:00+00:00",
                                   "reset_at_pacific": "12-31 16:25 PST"}
    assert result["weekly"]["remaining_percent"] == 58.8
    assert parse_quota(sample, 1500)["five_hour"]["remaining_percent"] is None
    cached = parse_quota(sample, 1901)
    assert cached["status"] == "stale" and cached["weekly"]["remaining_percent"] == 58.8
    assert cached["sampled_at"] == "1970-01-01T00:16:40+00:00"
    with pytest.raises(Unavailable):
        parse_quota(sample, 2000)


@pytest.mark.parametrize(("utc", "pacific"), [
    ("2026-12-03T05:00:00+00:00", "12-02 21:00 PST"),
    ("2026-07-03T05:00:00+00:00", "07-02 22:00 PDT"),
    ("2026-03-08T09:59:00+00:00", "03-08 01:59 PST"),
    ("2026-03-08T10:00:00+00:00", "03-08 03:00 PDT"),
])
def test_claude_reset_uses_los_angeles_at_the_reset_instant(utc, pacific):
    reset = datetime.fromisoformat(utc).timestamp()
    now = reset - 60
    result = parse_quota({"sampled_at": now, "seven_day": {"used_percentage": 25, "resets_at": reset}}, now)
    assert result["weekly"] == {"remaining_percent": 75, "reset_at": utc, "reset_at_pacific": pacific}


def test_statusline_only_saves_quota_and_forwards_original_input(tmp_path):
    source = Path(__file__).resolve().parents[1] / "guest" / "claude-statusline.py"
    script = tmp_path / source.name
    script.write_bytes(source.read_bytes())
    payload = json.dumps({
        "rate_limits": {
            "five_hour": {"used_percentage": 40, "resets_at": 5000000000, "extra": "ignore"},
            "seven_day": {"used_percentage": "invalid"},
        },
        "transcript_path": "/private/omitted",
        "session_id": "omitted",
    })
    result = subprocess.run([sys.executable, str(script), "/bin/cat"], input=payload,
                            text=True, capture_output=True, check=True)
    assert result.stdout == payload
    sample = json.loads((tmp_path / "claude-quota.json").read_text())
    assert set(sample) == {"sampled_at", "five_hour"}
    assert sample["five_hour"] == {"used_percentage": 40, "resets_at": 5000000000}


def test_claude_task_state_order_and_no_guessed_status():
    rows = [
        {"pid": 1, "title": "Idle", "status": "idle"},
        {"pid": 2, "title": "Working\nnow", "status": "busy", "started": 100000},
        {"pid": 3, "status": "waiting"},
        {"pid": 4, "status": "unknown"},
    ]
    tasks = parse_tasks(rows, 120)
    assert tasks["count"] == 4
    assert [row["state"] for row in tasks["items"]] == ["waiting", "running", "process", "idle"]
    assert tasks["items"][1] == {"pid": 2, "title": "Working now", "state": "running", "elapsed_seconds": 20}


def test_agy_counts_user_processes_and_held_desktop_locks(monkeypatch, tmp_path):
    presence = tmp_path / ".gemini" / "antigravity" / "presence"
    presence.mkdir(parents=True)
    inactive = presence / "00000000-0000-0000-0000-000000000001.lock"
    inactive.touch()
    active = presence / "00000002-0000-0000-0000-000000000001.lock"
    active.touch()
    cli_id = "00000003-0000-0000-0000-000000000001"
    (tmp_path / ".gemini" / "antigravity-cli").mkdir()
    for root, session_id, title in (
        (presence.parent, active.stem, "Native desktop title"),
        (tmp_path / ".gemini" / "antigravity-cli", cli_id, "Native CLI title"),
    ):
        with sqlite3.connect(root / "conversation_summaries.db") as db:
            db.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, title TEXT, preview TEXT)")
            db.execute("INSERT INTO conversation_summaries VALUES (?, ?, 'do not display')", (session_id, title))
    monkeypatch.setattr("agent.agy_tasks.Path.home", lambda: tmp_path)
    monkeypatch.setattr("agent.agy_tasks.os.geteuid", lambda: 501)
    monkeypatch.setattr("agent.agy_tasks.os.getpid", lambda: 10)

    def proc(pid, parent, name, *argv):
        return SimpleNamespace(pid=pid, as_dict=lambda **kwargs: {"ppid": parent, "name": name,
            "uids": SimpleNamespace(effective=501), "cmdline": list(argv), "create_time": None, "status": "running"},
            cwd=lambda: "/private/workspace")

    processes = [proc(10, 0, "agent"), proc(11, 10, "agy", "agy", "--print"),
                 proc(12, 0, "agy", "agy", "--conversation=" + cli_id, "--print", "do not display"),
                 proc(13, 0, "agy", "agy", "update")]
    monkeypatch.setattr("agent.agy_tasks.psutil.process_iter", lambda: processes)
    with active.open("rb") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        sample = collect_agy_tasks()
    assert sample["count"] == 2
    assert [(row["state"], row["title"]) for row in sample["items"]] == [
        ("process", "Native CLI title"), ("open", "Native desktop title"),
    ]
