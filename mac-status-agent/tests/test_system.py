import json
import subprocess
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.common import CollectionError
from agent.system import Macmon, clock_times, disk_usage, network_rates, parse_battery, parse_macmon

FIXTURES = Path(__file__).with_name("fixtures")


@pytest.mark.parametrize(("utc", "beijing", "pacific", "zone"), [
    ("2026-01-01T00:00:00+00:00", "2026-01-01T08:00:00", "2025-12-31T16:00:00", "PST"),
    ("2026-07-01T16:00:00+00:00", "2026-07-02T00:00:00", "2026-07-01T09:00:00", "PDT"),
    ("2026-03-08T09:59:59+00:00", "2026-03-08T17:59:59", "2026-03-08T01:59:59", "PST"),
    ("2026-03-08T10:00:00+00:00", "2026-03-08T18:00:00", "2026-03-08T03:00:00", "PDT"),
    ("2026-11-01T08:59:59+00:00", "2026-11-01T16:59:59", "2026-11-01T01:59:59", "PDT"),
    ("2026-11-01T09:00:00+00:00", "2026-11-01T17:00:00", "2026-11-01T01:00:00", "PST"),
])
def test_clock_times_uses_local_dates_and_pacific_daylight_saving(utc, beijing, pacific, zone):
    assert clock_times(datetime.fromisoformat(utc)) == {
        "sampled_at": utc, "utc": utc[11:19],
        "utc_plus_8": beijing[11:], "utc_plus_8_date": beijing[:10],
        "pacific": pacific[11:], "pacific_date": pacific[:10], "pacific_zone": zone,
    }


def test_pmset_battery_and_desktop():
    ac = "Now drawing from 'AC Power'\n"
    assert parse_battery(ac) == {
        "battery_present": False, "battery_percent": None, "charging": False, "on_ac_power": True,
    }
    battery = "-InternalBattery-0 (id=42)\t80%; AC attached; not charging present: true\n"
    assert parse_battery(ac + battery)["charging"] is False
    assert parse_battery(ac + battery.replace("AC attached", "charging"))["charging"] is True
    assert parse_battery(ac + battery)["battery_percent"] == 80
    with pytest.raises(CollectionError):
        parse_battery("garbled")


def test_macmon_fixture_and_missing_values():
    sample = json.loads((FIXTURES / "macmon.json").read_text())
    assert parse_macmon(sample) == {"gpu_percent": 25, "cpu_power_w": 1.6, "gpu_power_w": 0.12}
    assert parse_macmon({"gpu_usage": [888, 0.0], "cpu_power": 0}) == {
        "gpu_percent": 0, "cpu_power_w": None, "gpu_power_w": None,
    }
    assert parse_macmon({"gpu_active_ratio": 0, "soc": {"vm": True}})["gpu_percent"] is None


def test_macmon_discards_frozen_watts(monkeypatch):
    monkeypatch.setattr("agent.system.command_output", lambda *_args, **_kw: '{"cpu_power": 1}')
    macmon = Macmon()
    for _ in range(4):
        assert macmon()["cpu_power_w"] == 1
    assert macmon()["cpu_power_w"] is None


def test_network_uses_measured_interval_and_handles_reset():
    assert network_rates(None, (10, 20, 30)) == (None, None)
    assert network_rates((10, 20, 30), (12, 40, 70)) == (10, 20)
    assert network_rates((10, 20, 30), (12, 15, 70)) == (None, 20)


def test_disk_usage_counts_macos_reclaimable_capacity(monkeypatch):
    monkeypatch.setattr("agent.system.sys.platform", "darwin")

    def usage(argv, timeout):
        assert argv[:4] == ["/usr/bin/osascript", "-l", "JavaScript", "-e"]
        assert "NSURLVolumeAvailableCapacityForImportantUsageKey" in argv[-1]
        return "494384795648 109805000001\n"

    monkeypatch.setattr("agent.system.command_output", usage)
    assert disk_usage() == dict(disk_percent=77.8, disk_used_gb=384.58, disk_free_gb=109.81, disk_total_gb=494.38)


@pytest.mark.parametrize("output", ["494384795648", "494384795648 -1", "494384795648 500000000000", "0 0"])
def test_disk_usage_rejects_invalid_capacity(monkeypatch, output):
    monkeypatch.setattr("agent.system.sys.platform", "darwin")
    monkeypatch.setattr("agent.system.command_output", lambda *args, **kwargs: output)
    assert all(value is None for value in disk_usage().values())


def test_disk_usage_unavailable_when_macos_command_times_out(monkeypatch):
    monkeypatch.setattr("agent.system.sys.platform", "darwin")

    def unavailable(argv, timeout):
        raise subprocess.TimeoutExpired(argv, timeout)

    monkeypatch.setattr("agent.system.command_output", unavailable)
    assert all(value is None for value in disk_usage().values())


def test_disk_usage_uses_psutil_on_other_platforms(monkeypatch):
    monkeypatch.setattr("agent.system.sys.platform", "linux")

    def usage(path):
        assert path == "/"
        return SimpleNamespace(total=500 * 10**9, used=390 * 10**9, free=60 * 10**9)

    monkeypatch.setattr("agent.system.psutil.disk_usage", usage)
    assert disk_usage() == dict(disk_percent=88.0, disk_used_gb=440.0, disk_free_gb=60.0, disk_total_gb=500.0)

    def unavailable(path):
        raise OSError("sample unavailable")

    monkeypatch.setattr("agent.system.psutil.disk_usage", unavailable)
    assert all(value is None for value in disk_usage().values())
