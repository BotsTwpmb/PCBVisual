VERSION = 1

HARDWARE = dict(gpu_percent=None, gpu_power_w=None, cpu_power_w=None)
BATTERY = dict(battery_present=None, battery_percent=None, charging=None, on_ac_power=None)
DISK = dict(disk_percent=None, disk_used_gb=None, disk_free_gb=None, disk_total_gb=None)
WINDOW = dict(remaining_percent=None, reset_at=None)
CLAUDE_WINDOW = {**WINDOW, "reset_at_pacific": None}
TOKEN_USAGE = dict(status="unavailable", lifetime_tokens=None, daily=[], error=None)
LOCAL_TOKENS = dict(total_tokens=None, daily=[], partial=False, source=None, usd=None, cost_partial=False)

EMPTY = {
    "codex": dict(
        plan_type=None, five_hour=WINDOW, weekly=WINDOW, source=None, source_note=None,
        token_usage=TOKEN_USAGE,
    ),
    "deepseek": dict(currency=None, total_balance=None, is_available=None, balances=[]),
    "tasks": dict(items=[]),
    "codex_tasks": dict(items=[], recent_items=[], count=None, waiting_count=None, activity_state=None),
    "claude": dict(five_hour=CLAUDE_WINDOW, weekly=CLAUDE_WINDOW, sampled_at=None),
    "claude_tasks": dict(items=[], count=None),
    "claude_tokens": LOCAL_TOKENS,
    "agy_tasks": dict(items=[], count=None),
    "agy_tokens": LOCAL_TOKENS,
    "antigravity": dict(items=[], source=None, account_scoped=None),
    "system": dict(
        clocks=None,
        cpu_percent=None, memory_percent=None, memory_used_gb=None, memory_total_gb=None,
        upload_bytes_per_second=None, download_bytes_per_second=None,
        **HARDWARE, **BATTERY, **DISK, macmon_status="unavailable", macmon_error=None, battery_error=None,
    ),
    "codex_cost": dict(currency=None, sessions=None, daily=[]),
    "music": dict(
        title=None, artist=None, album=None, playback_rate=None,
        duration_seconds=None, elapsed_seconds=None, sampled_at=None,
        playback_state=None, position_source=None,
    ),
}
