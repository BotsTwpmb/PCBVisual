import json
import os
from datetime import date
from types import SimpleNamespace

import pytest

from agent.codex_tasks import CodexTasks
from agent.common import Unavailable


def test_active_task_lifecycle_requires_open_session(tmp_path, monkeypatch):
    thread_id = "12345678-1234-1234-1234-123456789abc"
    sessions = tmp_path / "sessions"
    sessions.mkdir()
    path = sessions / f"rollout-2026-11-23T10-00-00-{thread_id}.jsonl"
    (tmp_path / "session_index.jsonl").write_text(json.dumps({"id": thread_id, "thread_name": "PCBvisual 状态屏"}) + "\n")
    files = [SimpleNamespace(path=str(path))]
    process = SimpleNamespace(info={"name": "codex", "uids": SimpleNamespace(real=os.getuid())}, open_files=lambda: files)
    monkeypatch.setattr("agent.codex_tasks.psutil.process_iter", lambda attrs: [process])
    monkeypatch.setattr("agent.codex_tasks.time.time", lambda: 120)
    running = CodexTasks(tmp_path)

    started = b'{"type":"event_msg","payload":{"type":"task_started","started_at":100}}\n'
    finished = b'{"type":"event_msg","payload":{"type":"task_complete","completed_at":115}}'
    long_message = json.dumps({"type": "response_item", "text": "x" * (70 * 1024)}).encode() + b"\n"
    path.write_bytes(started + long_message + finished)
    sample = running()
    assert sample["count"] == 1
    assert sample["activity_state"] == "running"
    assert sample["items"] == [{
        "title": "PCBvisual 状态屏", "elapsed_seconds": 20, "state": "running", "finished_ago_seconds": None,
    }]
    path.write_bytes(started + long_message + finished + b"\n")
    sample = running()
    assert sample["items"] == []
    assert sample["activity_state"] == "finished"
    assert sample["recent_items"] == [{
        "title": "PCBvisual 状态屏", "elapsed_seconds": 15, "state": "finished", "finished_ago_seconds": 5,
    }]
    path.write_bytes(started)
    assert running()["count"] == 1
    files.clear()
    assert running()["count"] == 0
    monkeypatch.setattr("agent.codex_tasks.psutil.process_iter", lambda attrs: [])
    with pytest.raises(Unavailable):
        running()


def test_waiting_until_async_question_answer_and_bounded_recent_completed_session(tmp_path, monkeypatch):
    thread_id = "12345678-1234-1234-1234-123456789abc"
    folder = tmp_path / "sessions" / date.fromtimestamp(900).strftime("%Y/%m/%d")
    folder.mkdir(parents=True)
    path = folder / f"rollout-1970-01-01T10-00-00-{thread_id}.jsonl"
    opened = [SimpleNamespace(path=str(path))]
    process = SimpleNamespace(info={"name": "codex", "uids": SimpleNamespace(real=os.getuid())}, open_files=lambda: opened)
    monkeypatch.setattr("agent.codex_tasks.psutil.process_iter", lambda attrs: [process])
    monkeypatch.setattr("agent.codex_tasks.time.time", lambda: 900)
    collector = CodexTasks(tmp_path)

    entries = [
        {"type": "session_meta", "payload": {"cwd": "/tmp/PCBvisual"}},
        {"type": "event_msg", "payload": {"type": "task_started", "started_at": 800}},
        {"type": "response_item", "payload": {"type": "function_call", "name": "request_user_input_async", "call_id": "call_123"}},
        {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "call_123", "output": 'Output:\n{"accepted":true}'}},
    ]
    def write():
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        os.utime(path, (899, 899))

    write()
    sample = collector()
    assert sample["waiting_count"] == 1
    assert sample["activity_state"] == "waiting"
    assert sample["items"][0]["state"] == "waiting"
    assert sample["items"][0]["title"] == "PCBvisual"
    entries.append({"type": "response_item", "payload": {"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "<send_user_message_question_reply>call_123</send_user_message_question_reply>"},
    ]}})
    write()
    assert collector()["items"][0]["state"] == "running"
    entries.append({"type": "event_msg", "payload": {"type": "task_complete", "completed_at": 880}})
    write()
    opened.clear()
    assert collector()["recent_items"][0]["finished_ago_seconds"] == 20
    monkeypatch.setattr("agent.codex_tasks.time.time", lambda: 1000)
    assert collector()["activity_state"] == "idle"
    monkeypatch.setattr("agent.codex_tasks.time.time", lambda: 2800)
    assert collector()["recent_items"] == []
