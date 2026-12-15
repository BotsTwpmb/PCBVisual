import os
import re
import time
from pathlib import PurePath

import psutil

TASK_PATTERN = re.compile(
    r"(?:^|[/\s_.-])(?:codex|python\d*(?:\.\d+)?|node|deno|train(?:ing)?|script)"
    r"(?:$|[/\s_.-])|训练|脚本",
    re.IGNORECASE,
)
SYSTEM_PATHS = ("/System/", "/usr/libexec/", "/usr/sbin/", "/sbin/", "/Library/Apple/")


def is_user_task(name, argv, sustained_cpu):
    if not argv or not name or argv[0].startswith(SYSTEM_PATHS):
        return False
    return sustained_cpu or bool(TASK_PATTERN.search(" ".join((name, *argv))))


class Tasks:
    def __init__(self):
        self.samples = {}
        self.pid = os.getpid()
        self.uid = os.geteuid()

    def __call__(self):
        processes = list(psutil.process_iter(
            ["pid", "ppid", "uids", "name", "cmdline", "create_time", "status"]
        ))
        parents = {proc.pid: proc.info["ppid"] for proc in processes}
        now = time.time()
        previous, self.samples = self.samples, {}
        rows = []

        for proc in processes:
            info = proc.info
            if info["uids"] is None or info["uids"].effective != self.uid:
                continue
            if info["create_time"] is None or info["status"] == psutil.STATUS_ZOMBIE:
                continue
            ancestor = proc.pid
            while ancestor and ancestor != self.pid:
                ancestor = parents.get(ancestor)
            if ancestor == self.pid:
                continue
            argv = info["cmdline"]
            name = info["name"]
            if not argv or not name or argv[0].startswith(SYSTEM_PATHS):
                continue

            identity = (proc.pid, info["create_time"])
            tracked, last_cpu = previous.get(identity, (proc, None))
            try:
                measured = tracked.cpu_percent()
                cpu = measured if identity in previous else None
                self.samples[identity] = (tracked, cpu)
                busy = cpu is not None and last_cpu is not None and min(cpu, last_cpu) > 5
                if is_user_task(name, argv, busy):
                    # Command arguments can contain credentials. Expose the process name only.
                    summary = re.sub(r"[\x00-\x1f\x7f]", "", PurePath(name).name)[:40]
                    rows.append({
                        "pid": proc.pid, "command": summary, "cpu_percent": cpu,
                        "runtime_seconds": int(max(0, now - info["create_time"])),
                        "memory_percent": round(tracked.memory_percent(), 2),
                    })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        rows.sort(key=lambda row: (-(row["cpu_percent"] or 0), row["pid"]))
        return {"items": rows[:6]}
