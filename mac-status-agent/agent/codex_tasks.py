import json
import os
import re
import time
from datetime import date, datetime
from pathlib import Path

import psutil

from .common import Unavailable, number
from .cost import codex_home

STARTED = {"task_started", "turn_started"}
FINISHED = {"task_complete", "turn_completed", "turn_aborted"}
INPUT_TOOLS = {"request_user_input", "request_user_input_async"}
RECENT_SECONDS = 30 * 60
CALL_ID = re.compile(r"\bcall_[A-Za-z0-9_]+\b")
ACCEPTED = re.compile(r'"accepted"\s*:\s*true\b')


def reverse_lines(file):
    """Read newest complete lines first without loading the whole rollout."""
    file.seek(0, os.SEEK_END)
    offset = file.tell()
    carry = b""
    last_block = True
    while offset:
        size = min(offset, 64 * 1024)
        offset -= size
        file.seek(offset)
        lines = (file.read(size) + carry).split(b"\n")
        if last_block:
            lines.pop()  # An append may still be in progress.
            last_block = False
        carry = lines.pop(0) if offset else b""
        yield from reversed(lines)


def latest_turn(file):
    ended = None
    state = "running"
    pending = False
    results = {}
    answered = set()
    for line in reverse_lines(file):
        if not any(marker in line for marker in (
            b'"task_started"', b'"turn_started"', b'"task_complete"', b'"turn_completed"',
            b'"turn_aborted"', b'"request_user_input', b'"function_call_output"',
            b'<send_user_message_question_reply>',
        )):
            continue
        try:
            event = json.loads(line)
        except (ValueError, UnicodeError):
            continue
        payload = event.get("payload", {})
        kind, call = payload.get("type"), payload.get("call_id")
        if event.get("type") == "event_msg":
            if kind in FINISHED and ended is None:
                ended = number(payload.get("completed_at"))
                if ended is None:
                    stamp = event.get("timestamp", "")
                    try:
                        ended = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
                    except (TypeError, ValueError, AttributeError):
                        return None
                state = "stopped" if kind == "turn_aborted" else "finished"
            elif kind in STARTED:
                started = number(payload.get("started_at"))
                if started is not None:
                    return started, ended, "waiting" if pending and state != "stopped" else state
        elif event.get("type") == "response_item":
            if kind == "function_call_output" and call:
                results[call] = bool(ACCEPTED.search(str(payload.get("output", ""))))
            elif kind == "message" and payload.get("role") == "user":
                for item in payload.get("content", []):
                    message = item.get("text", "")
                    if "<send_user_message_question_reply>" in message:
                        answered.update(CALL_ID.findall(message))
            elif kind == "function_call" and payload.get("name") in INPUT_TOOLS and call not in answered:
                if call not in results or (payload["name"].endswith("_async") and results[call]):
                    pending = True
    return None


class CodexTasks:
    def __init__(self, home=None):
        self.home = home or codex_home()
        self.sessions = (self.home / "sessions").resolve()
        self.cache = {}

    def __call__(self):
        now = time.time()
        found_codex = False
        paths = set()
        for process in psutil.process_iter(["name", "uids"]):
            user = process.info["uids"]
            if process.info["name"] != "codex" or not user or user.real != os.getuid():
                continue
            try:
                files = process.open_files()
            except (psutil.Error, OSError):
                continue
            found_codex = True
            paths.update(path for item in files
                         if (path := Path(item.path)).suffix == ".jsonl"
                         and path.name.startswith("rollout-") and path.is_relative_to(self.sessions))
        open_paths = paths.copy()
        recent_cutoff = now - RECENT_SECONDS
        today = date.fromtimestamp(now)
        for day in {today, date.fromtimestamp(recent_cutoff)}:
            folder = self.sessions / day.strftime("%Y/%m/%d")
            for path in folder.glob("rollout-*.jsonl"):
                try:
                    if path.stat().st_mtime >= recent_cutoff:
                        paths.add(path)
                except (FileNotFoundError, PermissionError):
                    continue

        tasks = {}
        current = {}
        for path in paths:
            try:
                stat = path.stat()
                version = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
                cached = self.cache.get(path)
                if cached is None or cached[0] != version:
                    with path.open("rb") as file:
                        cached = (version, latest_turn(file))
                current[path] = cached
                if cached[1] is not None:
                    started, ended, state = cached[1]
                    if (ended is not None and ended >= recent_cutoff) or (
                        ended is None and path in open_paths
                    ):
                        tasks[path.stem[-36:]] = (started, ended, state, path)
            except (FileNotFoundError, PermissionError):
                continue
        self.cache = current
        if not found_codex and not tasks:
            raise Unavailable("未检测到可读取的本机 Codex 进程")
        titles = {}
        if tasks:
            try:
                with (self.home / "session_index.jsonl").open(encoding="utf-8", errors="replace") as file:
                    for line in file:
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        if entry.get("id") in tasks and isinstance(entry.get("thread_name"), str):
                            title = " ".join(entry["thread_name"].split())[:64]
                            if title:
                                titles[entry["id"]] = title
            except (FileNotFoundError, PermissionError):
                pass

        def row(thread_id, task):
            started, ended, state, path = task
            title = titles.get(thread_id)
            if not title:
                try:
                    with path.open("rb") as file:
                        cwd = json.loads(file.readline())["payload"]["cwd"]
                    title = Path(cwd).name[:64]
                except (OSError, ValueError, TypeError, KeyError):
                    pass
            return {
                "title": title or "Codex", "state": state,
                "elapsed_seconds": max(0, int((now if ended is None else ended) - started)),
                "finished_ago_seconds": max(0, int(now - ended)) if ended is not None else None,
            }

        active = [(key, task) for key, task in tasks.items() if task[2] in {"waiting", "running"}]
        active.sort(key=lambda item: (item[1][2] != "waiting", -item[1][0]))
        recent = [(key, task) for key, task in tasks.items() if task[2] in {"finished", "stopped"}]
        recent.sort(key=lambda item: -item[1][1])
        waiting = sum(task[2] == "waiting" for _, task in active)
        if waiting:
            activity = "waiting"
        elif active:
            activity = "running"
        elif any(task[2] == "finished" and now - task[1] < 120 for _, task in recent):
            activity = "finished"
        else:
            activity = "idle"
        return {
            "items": [row(*item) for item in active[:4]], "count": len(active),
            "waiting_count": waiting, "activity_state": activity,
            "recent_items": [row(*item) for item in recent[:2]],
        }
