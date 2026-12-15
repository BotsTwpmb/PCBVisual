import json
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

from agent.__main__ import Status, collect_periodically, make_handler
from agent.common import CollectionError, RateLimited
from agent.schema import EMPTY


def test_http_schema_and_isolated_failure_recovery():
    status = Status()
    stop = threading.Event()
    outage = threading.Event()
    outage.set()

    def account(data):
        if outage.is_set():
            raise CollectionError("无法连接官方接口")
        return data

    def wait_for(client, predicate):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            data = client()
            if predicate(data):
                return data
            time.sleep(0.02)
        raise AssertionError("status did not reach expected state")

    with ThreadingHTTPServer(("127.0.0.1", 0), make_handler(status, b"preview")) as server:
        address = f"http://127.0.0.1:{server.server_port}/api/status"

        def fetch():
            with urllib.request.urlopen(address, timeout=1) as reply:
                return json.load(reply)

        workers = [
            threading.Thread(
                target=collect_periodically, daemon=True,
                args=(stop, 0.025, collector, lambda data, name=name: status.publish(name, data), EMPTY[name]),
            )
            for name, collector in (
                ("system", lambda: {"cpu_percent": 12}),
                ("tasks", lambda: {"items": []}),
                ("codex", lambda: account({
                    "plan_type": "plus", "five_hour": {"remaining_percent": 83, "reset_at": None},
                })),
                ("deepseek", lambda: account({"currency": "CNY", "total_balance": 8.51})),
            )
        ]
        http = threading.Thread(target=server.serve_forever, daemon=True)
        http.start()
        try:
            for worker in workers:
                worker.start()
            def both_accounts(data, status):
                return all(data[name]["status"] == status for name in ("codex", "deepseek"))

            offline = wait_for(fetch, lambda s: both_accounts(s, "error") and s["system"]["status"] == "ok")
            assert set(offline) == {"schema_version", "updated_at", *EMPTY}
            assert offline["codex"]["five_hour"]["remaining_percent"] is None
            assert offline["tasks"]["status"] == "ok"
            assert offline["deepseek"]["total_balance"] is None
            outage.clear()
            online = wait_for(fetch, lambda s: both_accounts(s, "ok"))
            assert online["codex"]["five_hour"]["remaining_percent"] == 83
            assert online["deepseek"]["total_balance"] == 8.51
            outage.set()
            failed_again = wait_for(fetch, lambda s: both_accounts(s, "error"))
            assert failed_again["codex"]["five_hour"]["remaining_percent"] is None
            assert failed_again["deepseek"]["total_balance"] is None
            assert failed_again["system"]["updated_at"] > offline["system"]["updated_at"]
        finally:
            stop.set()
            server.shutdown()
            http.join()
            for worker in workers:
                worker.join()


def test_codex_429_backoff_doubles_caps_and_resets(monkeypatch):
    class Stop:
        def __init__(self):
            self.delays = []

        def is_set(self):
            return len(self.delays) == 5

        def wait(self, delay):
            self.delays.append(delay)

    def sample():
        if len(stop.delays) < 4:
            error = RateLimited("HTTP 429")
            if len(stop.delays) == 1:
                error.partial_sample = {"source": "app_server", "weekly": {"remaining_percent": 48}}
            raise error
        return {"source": "app_server"}

    stop = Stop()
    results = []
    monkeypatch.setattr("agent.__main__.time.monotonic", lambda: 0)
    collect_periodically(stop, 600, sample, results.append, EMPTY["codex"])
    assert stop.delays == [1200, 2400, 3600, 3600, 600]
    assert [entry["status"] for entry in results] == ["error", "ok", "error", "error", "ok"]
    assert results[1]["weekly"]["remaining_percent"] == 48
