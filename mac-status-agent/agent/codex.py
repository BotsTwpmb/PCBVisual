import json
import os
import re
import selectors
import shutil
import subprocess
import tempfile
import time
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from .common import CollectionError, RateLimited, Unavailable, error_summary, get_json, number
from .schema import TOKEN_USAGE

URL = "https://chatgpt.com/backend-api/wham/usage"
CODEX_ROOT = Path.home() / ".codex"
PROXY_NOTE = "当前 Codex 使用自定义中转 provider，此处显示官方账号额度。"


def provider_note(root):
    try:
        with (root / "config.toml").open("rb") as file:
            config = tomllib.load(file)
    except FileNotFoundError:
        return None
    except (OSError, tomllib.TOMLDecodeError):
        return "无法读取当前 Codex provider 配置，此处尝试读取官方账号额度。"
    profile = config.get("profiles", {}).get(config.get("profile"), {})
    provider = profile.get("model_provider", config.get("model_provider", "openai"))
    if provider != "openai":
        return PROXY_NOTE
    for key, hosts in (
        ("openai_base_url", {"api.openai.com"}),
        ("chatgpt_base_url", {"chatgpt.com", "chat.openai.com"}),
    ):
        if value := profile.get(key, config.get(key)):
            try:
                endpoint = urlsplit(value)
                if endpoint.scheme != "https" or endpoint.hostname not in hosts:
                    return PROXY_NOTE
            except (TypeError, ValueError):
                return PROXY_NOTE
    return None


def plan_name(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}", value) else None


def usage_windows(windows):
    values = {}
    for expected, name in ((300, "five_hour"), (10080, "weekly")):
        candidates = [
            (abs(minutes - expected), used, reset)
            for minutes, used, reset in windows
            if number(minutes) is not None and abs(minutes - expected) <= expected * 0.05
            and number(used) is not None and number(reset) is not None and reset > 0
        ]
        remaining, reset_at = None, None
        for _, used, reset in sorted(candidates, key=lambda candidate: candidate[0]):
            try:
                reset_at = datetime.fromtimestamp(reset, timezone.utc).isoformat(timespec="seconds")
            except (ValueError, OverflowError, OSError):
                continue
            remaining = round(max(0, min(100, 100 - used)), 4)
            break
        values[name] = {"remaining_percent": remaining, "reset_at": reset_at}
    if all(window["reset_at"] is None for window in values.values()):
        raise Unavailable("官方响应没有可用的 5 小时或周额度窗口")
    return values


def parse_rate_limits(account, result):
    by_id = result.get("rateLimitsByLimitId") or {}
    limits = by_id.get("codex") or result.get("rateLimits") or {}
    windows = [
        (window.get("windowDurationMins"), window.get("usedPercent"), window.get("resetsAt"))
        for key in ("primary", "secondary")
        if isinstance(window := limits.get(key), dict)
    ]
    plan = plan_name((account.get("account") or {}).get("planType")) or plan_name(limits.get("planType"))
    return {**usage_windows(windows), "plan_type": plan}


def parse_wham(data):
    limits = data.get("rate_limit") or {}
    windows = []
    for key, default in (("primary_window", 300), ("secondary_window", 10080)):
        if not isinstance(window := limits.get(key), dict):
            continue
        duration = number(window.get("limit_window_seconds", default * 60))
        windows.append((duration / 60 if duration is not None else None,
                        window.get("used_percent"), window.get("reset_at")))
    return {**usage_windows(windows), "plan_type": plan_name(data.get("plan_type"))}


def parse_token_usage(data):
    def count(value):
        return value if type(value) is int and value >= 0 else None

    summary = data.get("summary")
    lifetime = count(summary.get("lifetimeTokens")) if isinstance(summary, dict) else None
    buckets = data.get("dailyUsageBuckets")
    by_day = {}
    if isinstance(buckets, list):
        for bucket in buckets:
            if not isinstance(bucket, dict):
                continue
            day, tokens = bucket.get("startDate"), count(bucket.get("tokens"))
            if tokens is None or not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                continue
            try:
                by_day[date.fromisoformat(day).toordinal()] = tokens
            except ValueError:
                continue

    end = max(by_day, default=0)
    daily = [
        {"date": date.fromordinal(day).isoformat(), "tokens": by_day.get(day)}
        for day in range(max(1, end - 6), end + 1)
    ]
    if lifetime is None and not daily:
        return {**TOKEN_USAGE, "error": "官方账号暂无 Token 用量数据"}
    return {**TOKEN_USAGE, "status": "ok", "lifetime_tokens": lifetime, "daily": daily}


def rpc_usage(root):
    codex = shutil.which("codex")
    if not codex:
        raise Unavailable("未找到 codex CLI")
    if not (root / "auth.json").is_file():
        raise Unavailable("未找到 Codex auth.json")
    # Keep Codex's startup artifacts in private temporary paths. The auth symlink,
    # its target, and the auth-store lock path cannot be written.
    with tempfile.TemporaryDirectory(prefix="mac-status-codex-") as directory:
        scratch = Path(directory).resolve()
        state = scratch / "state"
        state.mkdir()
        (scratch / "auth.json").symlink_to(root / "auth.json")
        state_path = json.dumps(str(state), ensure_ascii=False)
        skills_path = json.dumps(str(scratch / "skills"), ensure_ascii=False)
        installation_path = json.dumps(str(scratch / "installation_id"), ensure_ascii=False)
        policy = (
            "(version 1) (allow default) (deny file-write*) "
            f"(allow file-write* (subpath {state_path}) (subpath {skills_path}) "
            f"(literal {installation_path}))"
        )
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(("OPENAI_", "CODEX_", "DEEPSEEK_"))
        }
        env.update(HOME=str(scratch), CODEX_HOME=str(scratch), TMPDIR=str(scratch), RUST_LOG="off")
        command = [
            "/usr/bin/sandbox-exec", "-p", policy, codex, "app-server",
            "-c", 'cli_auth_credentials_store="file"',
            "-c", f"sqlite_home={state_path}",
        ]
        with subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            cwd=scratch, env=env,
        ) as process:
            try:
                account, limits, usage = read_rpc(process)
                sample = parse_rate_limits(account, limits)
                if isinstance(usage, Exception):
                    sample["token_usage"] = {**TOKEN_USAGE, "error": error_summary(usage)}
                    if isinstance(usage, RateLimited):
                        usage.partial_sample = {**sample, "source": "app_server"}
                        raise usage
                else:
                    sample["token_usage"] = parse_token_usage(usage)
                return sample
            finally:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    # Only reap the app-server child started for this read.
                    process.terminate()
                    try:
                        process.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        process.kill()


def read_rpc(process):
    deadline = time.monotonic() + 10
    incomplete = b""
    replies = {}

    def send(method, id=None, params=None):
        msg = {"method": method}
        if id is not None:
            msg["id"] = id
        if params is not None:
            msg["params"] = params
        process.stdin.write(json.dumps(msg).encode() + b"\n")
        process.stdin.flush()

    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)

        def wait_for(*ids, cutoff=deadline):
            nonlocal incomplete
            while not all(id in replies for id in ids):
                timeout = cutoff - time.monotonic()
                if timeout <= 0 or not selector.select(timeout):
                    if 3 in ids and 3 in replies:
                        result(3)
                    raise CollectionError("Codex app-server 响应超时")
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    raise CollectionError("Codex app-server 提前退出")
                *lines, incomplete = (incomplete + chunk).split(b"\n")
                if len(incomplete) > 1024 * 1024:
                    raise CollectionError("Codex app-server 消息超出预期大小")
                for line in lines:
                    try:
                        message = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(message, dict) and type(message.get("id")) is int:
                        if "result" in message or "error" in message:
                            replies[message["id"]] = message

        def result(id):
            reply = replies[id]
            error = reply.get("error")
            if error is not None:
                if re.search(r"\b429\b", json.dumps(error)) or "Too Many Requests" in str(error):
                    raise RateLimited("Codex app-server HTTP 429")
                query = "Token 用量查询" if id == 4 else "额度查询"
                raise CollectionError(f"Codex app-server 拒绝{query}")
            value = reply.get("result")
            if not isinstance(value, dict):
                raise CollectionError("Codex app-server 返回的响应格式不符合预期")
            return value

        send("initialize", 1, {"clientInfo": {"name": "mac-status-agent", "version": "1.0.0"}})
        wait_for(1)
        result(1)
        send("initialized")
        send("account/read", 2, {"refreshToken": False})
        send("account/rateLimits/read", 3)
        wait_for(2, 3)
        limits = result(3)
        account = result(2)
        try:
            send("account/usage/read", 4, {})
            wait_for(4, cutoff=time.monotonic() + 3)
            usage = result(4)
        except (CollectionError, OSError) as exc:
            # A token-usage error must not discard freshly collected quota.
            usage = exc
        return account, limits, usage


def wham_usage(root):
    try:
        with (root / "auth.json").open(encoding="utf-8") as file:
            auth = json.load(file)
    except FileNotFoundError:
        raise Unavailable("未找到 Codex auth.json") from None
    tokens = auth.get("tokens") or {}
    token = tokens.get("access_token")
    account = tokens.get("account_id") or auth.get("account_id")
    if not all(isinstance(value, str) and value for value in (token, account)):
        raise Unavailable("Codex auth.json 缺少官方账号凭据")
    return parse_wham(get_json(URL, {
        "Authorization": f"Bearer {token}", "chatgpt-account-id": account,
    }))


def collect_codex(root=CODEX_ROOT):
    note = provider_note(root)
    try:
        return {**rpc_usage(root), "source": "app_server", "source_note": note}
    except RateLimited as exc:
        # Avoid a second request to the throttled official account.
        exc.source_note = note
        raise
    except Exception:
        try:
            return {**wham_usage(root), "source": "wham", "source_note": note}
        except RateLimited as exc:
            exc.source_note = note
            raise
        except Unavailable as exc:
            return {"status": "unavailable", "error": str(exc), "updated_at": None, "source_note": note}
        except CollectionError as exc:
            return {"status": "unavailable" if note == PROXY_NOTE else "error",
                    "error": str(exc), "updated_at": None, "source_note": note}
