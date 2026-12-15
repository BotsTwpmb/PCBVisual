#!/usr/bin/env python3
"""Save the quota fields Claude Code already provides to its status line."""
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def save_quota(payload, directory):
    limits = json.loads(payload).get("rate_limits") or {}
    sample = {}
    for key in ("five_hour", "seven_day"):
        window = limits.get(key) or {}
        used = window.get("used_percentage")
        if type(used) not in (int, float) or not 0 <= used <= 100:
            continue
        reset = window.get("resets_at")
        entry = {"used_percentage": used}
        if type(reset) in (int, float) and math.isfinite(reset) and reset > 0:
            entry["resets_at"] = reset
        sample[key] = entry
    if not sample:
        return
    sample["sampled_at"] = time.time()
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as temp:
        try:
            json.dump(sample, temp)
            temp.close()
            os.replace(temp.name, directory / "claude-quota.json")
        finally:
            Path(temp.name).unlink(missing_ok=True)


def main():
    payload = sys.stdin.buffer.read()
    try:
        save_quota(payload, Path(__file__).resolve().parent)
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if len(sys.argv) > 1 and sys.argv[1]:
        return subprocess.run(["/bin/sh", "-c", sys.argv[1]], input=payload).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
