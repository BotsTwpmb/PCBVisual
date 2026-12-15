import fcntl
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import psutil

MAINTENANCE = {"--help", "-h", "--version", "-v", "auth", "models", "update", "doctor", "acp"}
SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def session_titles(root, identifiers):
    if not identifiers:
        return {}
    uri = (root / "conversation_summaries.db").as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=0.15)) as db:
            placeholders = ",".join("?" for _ in identifiers)
            rows = db.execute(
                f"SELECT conversation_id, title FROM conversation_summaries WHERE conversation_id IN ({placeholders})",
                tuple(identifiers),
            )
            return {key: " ".join(title.split())[:48] for key, title in rows if isinstance(title, str) and title.strip()}
    except sqlite3.Error:
        return {}


def cli_session(proc, argv, presence):
    for index, arg in enumerate(argv[:-1]):
        if arg == "--conversation" and SESSION_ID.fullmatch(argv[index + 1]):
            return argv[index + 1]
    for arg in argv[1:]:
        key = arg.removeprefix("--conversation=")
        if key != arg and SESSION_ID.fullmatch(key):
            return key
    try:
        opened = [Path(file.path) for file in proc.open_files()]
    except (psutil.Error, OSError):
        return None
    return next((p.stem for p in opened if p.parent == presence and SESSION_ID.fullmatch(p.stem)), None)


def collect_agy_tasks():
    gemini = Path.home() / ".gemini"
    cli = gemini / "antigravity-cli"
    desktop = gemini / "antigravity"
    processes = {}
    for proc in psutil.process_iter():
        try:
            info = proc.as_dict(attrs=["ppid", "uids", "name", "cmdline", "create_time", "status"])
        except (psutil.Error, OSError):
            continue
        processes[proc.pid] = (proc, info)
    rows = []
    cli_ids = []
    now = time.time()
    for proc, info in processes.values():
        argv = info["cmdline"] or []
        if info["uids"] is None or info["uids"].effective != os.geteuid() or info["status"] == psutil.STATUS_ZOMBIE:
            continue
        if not argv or "agy" not in (Path(argv[0]).name, info["name"]) or MAINTENANCE.intersection(argv[1:2]):
            continue
        parent = info["ppid"]
        while parent and parent in processes and parent != os.getpid() and processes[parent][1]["name"] != "CodexBarCLI":
            parent = processes[parent][1]["ppid"]
        if parent and parent in processes:
            continue
        try:
            workspace = Path(proc.cwd()).name
        except (psutil.Error, OSError):
            workspace = ""
        started = info["create_time"]
        workspace = re.sub(r"[\x00-\x1f\x7f]", " ", workspace).strip()[:42]
        rows.append({
            "pid": proc.pid, "title": f"CLI · {workspace}" if workspace else "Antigravity CLI",
            "state": "process", "elapsed_seconds": int(max(0, now - started)) if started else None,
        })
        cli_ids.append(cli_session(proc, argv, cli / "presence"))

    names = session_titles(cli, {key for key in cli_ids if key})
    for row, key in zip(rows, cli_ids):
        if key in names:
            row["title"] = names[key]

    desktop_ids = []
    for path in sorted((desktop / "presence").glob("*.lock")):
        if not SESSION_ID.fullmatch(path.stem):
            continue
        try:
            with path.open("rb") as file:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            desktop_ids.append(path.stem)
        except OSError:
            continue
    names = session_titles(desktop, desktop_ids)
    rows.extend({"title": names.get(key, "Antigravity Desktop"), "state": "open", "elapsed_seconds": None}
                for key in desktop_ids)
    return {"items": rows[:6], "count": len(rows)}
