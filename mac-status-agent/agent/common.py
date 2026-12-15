import json
import math
import os
import subprocess
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class CollectionError(Exception):
    """A collector-authored message safe to expose to the preview."""


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def command_output(argv, timeout):
    env = {key: value for key, value in os.environ.items() if key != "DEEPSEEK_API_KEY"}
    result = subprocess.run(
        argv, check=True, timeout=timeout, capture_output=True, text=True, encoding="utf-8", env=env,
    )
    return result.stdout


def error_summary(exc):
    if isinstance(exc, CollectionError):
        return str(exc)
    if isinstance(exc, subprocess.TimeoutExpired):
        return "采集命令超时"
    if isinstance(exc, FileNotFoundError):
        return "采集命令或文件不存在"
    # Native exceptions may include command arguments, URLs or response data.
    return type(exc).__name__


class Unavailable(CollectionError):
    """A prerequisite or data source is unavailable."""


class RateLimited(CollectionError):
    """The Codex collector must back off before retrying."""

    source_note = None
    partial_sample = None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        # Never forward account credentials to any redirected endpoint.
        return None


def get_json(url, headers):
    opener = build_opener(NoRedirect())
    request = Request(url, headers={"Accept": "application/json", **headers})
    try:
        with opener.open(request, timeout=8) as reply:
            body = reply.read(262145)
    except HTTPError as exc:
        if exc.code == 429:
            raise RateLimited("官方接口 HTTP 429") from None
        raise CollectionError(f"官方接口 HTTP {exc.code}") from None
    except (URLError, TimeoutError):
        raise CollectionError("无法连接官方接口或请求超时") from None
    if len(body) > 262144:
        raise CollectionError("官方接口的响应超出预期大小")
    data = json.loads(body)
    if not isinstance(data, dict):
        raise CollectionError("官方接口返回的 JSON 格式不符合预期")
    return data
