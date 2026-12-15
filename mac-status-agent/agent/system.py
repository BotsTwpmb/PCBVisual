import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import psutil

from .common import CollectionError, command_output, error_summary, number
from .schema import BATTERY, DISK, HARDWARE


UTC_PLUS_8 = timezone(timedelta(hours=8))
PACIFIC = ZoneInfo("America/Los_Angeles")


MACOS_DISK_CAPACITY = """
ObjC.import('Foundation');
const volume = $.NSURL.fileURLWithPathIsDirectory('/', true);
const keys = [$.NSURLVolumeTotalCapacityKey, $.NSURLVolumeAvailableCapacityForImportantUsageKey];
const values = volume.resourceValuesForKeysError($(keys), null);
keys.map(key => ObjC.unwrap(values.objectForKey(key))).join(' ');
"""


def clock_times(instant):
    utc = instant.astimezone(timezone.utc)
    beijing = instant.astimezone(UTC_PLUS_8)
    pacific = instant.astimezone(PACIFIC)
    return {
        "sampled_at": utc.isoformat(timespec="seconds"),
        "utc": utc.strftime("%H:%M:%S"),
        "utc_plus_8": beijing.strftime("%H:%M:%S"),
        "utc_plus_8_date": beijing.date().isoformat(),
        "pacific": pacific.strftime("%H:%M:%S"),
        "pacific_date": pacific.date().isoformat(),
        "pacific_zone": pacific.tzname(),
    }


def parse_battery(output):
    source = re.search(r"Now drawing from '(AC|Battery) Power'", output)
    if not source:
        raise CollectionError("无法解析 pmset 电源来源")
    on_ac = source[1] == "AC"
    lines = [line for line in output.splitlines() if "InternalBattery" in line]
    if not lines:
        return dict(battery_present=False, battery_percent=None, charging=False, on_ac_power=on_ac)
    charge = re.search(r"(\d{1,3})%;\s*([^;]+);", lines[0])
    if not charge or int(charge[1]) > 100:
        raise CollectionError("无法解析 pmset 电池读数")
    return dict(
        battery_present=True, battery_percent=int(charge[1]),
        charging=charge[2].strip().lower() == "charging", on_ac_power=on_ac,
    )


def parse_macmon(data):
    active = number(data.get("gpu_active_ratio"))
    if active is None:
        # Older macmon releases emit [frequency MHz, residency ratio].
        legacy = data.get("gpu_usage")
        if isinstance(legacy, list) and len(legacy) >= 2:
            active = number(legacy[-1])
    in_vm = (data.get("soc") or {}).get("vm") is True
    if in_vm:
        active = None

    def watts(key):
        value = number(data.get(key))
        return value if value is not None and value > 0 and not in_vm else None

    return dict(
        gpu_percent=round(active * 100, 2) if active is not None and 0 <= active <= 1 else None,
        cpu_power_w=watts("cpu_power"), gpu_power_w=watts("gpu_power"),
    )


class Macmon:
    def __init__(self):
        self.readings = {}

    def __call__(self):
        try:
            output = command_output(["macmon", "pipe", "-s", "1"], timeout=4)
            sample = parse_macmon(json.loads(output))
        except FileNotFoundError:
            self.readings.clear()
            return {**HARDWARE, "macmon_status": "unavailable", "macmon_error": "未安装 macmon"}
        except Exception as exc:
            self.readings.clear()
            return {**HARDWARE, "macmon_status": "error", "macmon_error": error_summary(exc)}
        for key in ("cpu_power_w", "gpu_power_w"):
            value = sample[key]
            previous, repeat = self.readings.get(key, (None, 0))
            repeat = repeat + 1 if value == previous and value is not None else 1
            self.readings[key] = (value, repeat)
            if repeat >= 5:
                sample[key] = None
        available = all(value is not None for value in sample.values())
        return {
            **sample, "macmon_status": "ok" if available else "unavailable",
            "macmon_error": None if available else "部分硬件计数器不可读或读数冻结",
        }


def network_rates(previous, current):
    if previous is None or current is None or current[0] <= previous[0]:
        return None, None
    elapsed = current[0] - previous[0]
    return tuple(
        round((after - before) / elapsed, 2) if after >= before else None
        for before, after in zip(previous[1:], current[1:])
    )


def disk_usage():
    try:
        if sys.platform == "darwin":
            output = command_output(["/usr/bin/osascript", "-l", "JavaScript", "-e", MACOS_DISK_CAPACITY], timeout=3)
            total, available = map(int, output.split())
        else:
            stats = psutil.disk_usage("/")
            total, available = stats.total, stats.free
    except (OSError, ValueError, subprocess.SubprocessError):
        return dict(DISK)
    if total <= 0 or not 0 <= available <= total:
        return dict(DISK)
    used = total - available
    return dict(
        disk_percent=round(100 * used / total, 1),
        disk_used_gb=round(used / 10**9, 2),
        disk_free_gb=round(available / 10**9, 2),
        disk_total_gb=round(total / 10**9, 2),
    )


class System:
    def __init__(self):
        self.previous = None
        self.first = True

    def __call__(self):
        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        counters = psutil.net_io_counters(nowrap=False)
        current = (time.monotonic(), counters.bytes_sent, counters.bytes_recv) if counters else None
        upload, download = network_rates(self.previous, current)
        self.previous = current

        sample = dict(
            clocks=clock_times(datetime.now(timezone.utc)),
            cpu_percent=None if self.first else cpu, memory_percent=memory.percent,
            memory_used_gb=round((memory.total - memory.available) / 10**9, 2),
            memory_total_gb=round(memory.total / 10**9, 2),
            upload_bytes_per_second=upload, download_bytes_per_second=download,
        )
        self.first = False
        try:
            battery = parse_battery(command_output(["/usr/bin/pmset", "-g", "batt"], timeout=0.65))
            return {**sample, **battery}
        except Exception as exc:
            return {**sample, **BATTERY, "battery_error": error_summary(exc)}
