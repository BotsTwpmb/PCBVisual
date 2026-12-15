import errno
import json
import signal
import threading
import time
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .agy_tasks import collect_agy_tasks
from .antigravity import collect_antigravity
from .claude_vm import collect_claude_quota, collect_claude_tasks
from .codex import collect_codex
from .codex_tasks import CodexTasks
from .common import RateLimited, Unavailable, error_summary, utc_now
from .cost import CodexCost
from .deepseek import collect_deepseek
from .local_tokens import collect_agy_tokens, collect_claude_tokens
from .music import Music
from .schema import DISK, EMPTY, HARDWARE, VERSION
from .system import Macmon, System, disk_usage
from .tasks import Tasks

ROOT = Path(__file__).resolve().parent.parent


class Status:
    def __init__(self):
        self.lock = threading.Lock()
        self.modules = {
            name: {**empty, "status": "unavailable", "updated_at": None, "error": "等待采集"}
            for name, empty in EMPTY.items()
        }
        self.updated_at = utc_now()

    def publish(self, name, data):
        with self.lock:
            self.modules[name] = data
            self.updated_at = utc_now()

    def snapshot(self):
        with self.lock:
            return {"schema_version": VERSION, "updated_at": self.updated_at, **self.modules}


def collect_periodically(stop, interval, collector, publish, empty):
    retry_interval = interval
    while not stop.is_set():
        started = time.monotonic()
        try:
            data = collector()
            sample = {**empty, "status": "ok", "error": None, "updated_at": utc_now(), **data}
        except RateLimited as exc:
            retry_interval = min(retry_interval * 2, 3600)
            if exc.partial_sample:
                sample = {**empty, "status": "ok", "error": None, "updated_at": utc_now(), **exc.partial_sample}
            else:
                sample = {**empty, "status": "error", "error": error_summary(exc), "updated_at": None}
            if exc.source_note:
                sample["source_note"] = exc.source_note
        except Exception as exc:
            retry_interval = interval
            status = "unavailable" if isinstance(exc, Unavailable) else "error"
            sample = {**empty, "status": status, "error": error_summary(exc), "updated_at": None}
        else:
            retry_interval = interval
        publish(sample)
        stop.wait(max(0, retry_interval - (time.monotonic() - started)))


def make_handler(status, page):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/":
                body, kind = page, "text/html; charset=utf-8"
            elif path == "/api/status":
                body = json.dumps(
                    status.snapshot(), ensure_ascii=False, allow_nan=False, separators=(",", ":")
                ).encode("utf-8")
                kind = "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


def main():
    with (ROOT / "config.toml").open("rb") as file:
        settings = tomllib.load(file)
    config = settings["server"]
    vm = settings.get("claude", {}).get("vm", "macOS")
    status = Status()
    stop = threading.Event()
    system = System()
    hardware = {}
    disk = DISK

    def hardware_sample(sample):
        nonlocal hardware
        if sample["status"] == "error":
            hardware = {**HARDWARE, "macmon_status": "error", "macmon_error": sample["error"]}
        else:
            hardware = {key: sample[key] for key in (*HARDWARE, "macmon_status", "macmon_error")}

    def system_sample():
        return {**system(), **hardware, **disk}

    def disk_sample(sample):
        nonlocal disk
        disk = {key: sample[key] for key in DISK}

    workers = [
        (1, Macmon(), hardware_sample, {}),
        (30, disk_usage, disk_sample, DISK),
        (1, system_sample, lambda data: status.publish("system", data), EMPTY["system"]),
    ]
    for name, interval, collector in (
        ("tasks", 2, Tasks()),
        ("codex_tasks", 2, CodexTasks()),
        ("claude_tasks", 5, lambda: collect_claude_tasks(vm)),
        ("claude", 15, lambda: collect_claude_quota(vm)),
        ("claude_tokens", 300, lambda: collect_claude_tokens(vm)),
        ("agy_tasks", 2, collect_agy_tasks),
        ("agy_tokens", 300, collect_agy_tokens),
        ("music", 2, Music()),
        ("codex", 600, collect_codex),
        ("deepseek", 300, lambda: collect_deepseek(ROOT)),
        ("codex_cost", 300, CodexCost(settings.get("codex_cost"))),
        ("antigravity", 300, lambda: collect_antigravity(settings.get("antigravity"))),
    ):
        workers.append((interval, collector, lambda data, name=name: status.publish(name, data), EMPTY[name]))
    threads = [
        threading.Thread(target=collect_periodically, args=(stop, *worker), daemon=True)
        for worker in workers
    ]

    def terminate(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, terminate)
    page = (ROOT / "preview.html").read_bytes()
    address = (config["host"], config["port"])
    url = f"http://{address[0]}:{address[1]}"
    try:
        server = ThreadingHTTPServer(address, make_handler(status, page))
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        raise SystemExit(
            f"{url} 的端口已被占用。已有预览可直接打开，如需重启，请先停止原实例。"
        ) from None
    with server:
        for thread in threads:
            thread.start()
        print(f"Mac 状态屏 {url}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            stop.set()


if __name__ == "__main__":
    main()
