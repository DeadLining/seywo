"""Compact boundary hook: durable record, no work in the hook process."""

from seywo.archive import open_source

import io
import json
import os
from pathlib import Path
from unittest import skipUnless


from seywo import hook, inbox
from seywo.config import initialize, load_config
from seywo.dialogue_capture import records
from seywo.project_scope import source_belongs_to_project


def project(
    tmp_path, *, enabled=True, event="PreCompact", chat="chat-1", body="第一轮"
):
    config = initialize(tmp_path / "project")
    path = Path(config["config"])
    data = json.loads(path.read_text())
    data["hook"] = {"enabled": enabled}
    path.write_text(json.dumps(data))
    source = tmp_path / "rollout.jsonl"
    source.write_text(
        json.dumps(
            {
                "type": "session_meta",
                "payload": {"id": chat, "cwd": str(tmp_path / "project")},
            }
        )
        + "\n"
        + json.dumps(message(body))
        + "\n"
    )
    payload = {
        "hook_event_name": event,
        "session_id": chat,
        "cwd": str(tmp_path / "project"),
        "transcript_path": str(source),
    }
    return load_config(path), source, payload


def message(text, role="user"):
    return {
        "type": "response_item",
        "payload": {
            "type": "message",
            "role": role,
            "content": [{"type": "input_text", "text": text}],
        },
    }


def run(monkeypatch, payload, *, expected_output=None):
    spawned = []
    monkeypatch.setattr(hook.subprocess, "Popen", lambda *a, **k: spawned.append(a[0]))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    assert hook.main() == 0
    if expected_output is None:
        assert out.getvalue() == ""
    else:
        assert json.loads(out.getvalue()) == expected_output
    return spawned


def test_spawn_worker_isolates_python_and_loads_exact_package(tmp_path, monkeypatch):
    config, _, _ = project(tmp_path)
    from seywo.chat_settings import save
    save(config, 'chat-1', 'start')
    captured = {}
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "untrusted"))
    monkeypatch.setenv("PYTHONHOME", str(tmp_path / "untrusted"))

    def capture(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs

    monkeypatch.setattr(hook.subprocess, "Popen", capture)
    assert hook.spawn(Path(config["_path"]), "chat-1")

    package_src = str(Path(hook.__file__).resolve().parent.parent)
    env = captured["kwargs"]["env"]
    assert "PYTHONPATH" not in env and "PYTHONHOME" not in env
    command = captured["args"][0]
    assert command[:4] == [hook.sys.executable, "-IBS", "-Xutf8", "-c"]
    assert command[5:7] == [package_src, "seywo.maintain"]


def test_precompact_records_snapshot_and_spawns_worker(tmp_path, monkeypatch):
    config, source, payload = project(tmp_path)
    from seywo.chat_settings import save
    save(config, 'chat-1', 'start')
    spawned = run(monkeypatch, payload)
    items = inbox.pending(config, "chat-1")
    assert len(items) == 1 and items[0]["event"] == "PreCompact"
    snapshot = Path(items[0]["snapshot"])
    with open_source(snapshot) as saved, source.open("rb") as original:
        assert saved.read() == b"".join(records(original))
    assert spawned and spawned[0][-2:] == ["--chat", "chat-1"]


@skipUnless(os.name == "nt", "Windows extended-length paths")
def test_compact_accepts_windows_project_path_with_or_without_prefix(tmp_path, monkeypatch):
    root = tmp_path / "project"
    from seywo.windows_paths import extended_windows_path
    extended_root = Path(extended_windows_path(root))
    config_path = Path(initialize(extended_root, plugin_hook=True)["config"])
    config = load_config(config_path)
    assert config["project_root"] == str(extended_root)
    assert load_config(root / ".seywo" / "config.json")["project_root"] == str(extended_root)

    source = root / "source.jsonl"
    source.write_text(
        json.dumps({"type": "session_meta", "payload": {"id": "win-chat", "cwd": str(root)}})
        + "\n" + json.dumps(message("Windows project")) + "\n",
        encoding="utf-8",
    )
    payload = {"session_id": "win-chat", "cwd": str(root), "transcript_path": str(source)}
    for event in ("PreCompact", "PostCompact"):
        assert run(monkeypatch, {**payload, "hook_event_name": event})
    assert {item["event"] for item in inbox.pending(config, "win-chat")} == {"PreCompact", "PostCompact"}
    assert source_belongs_to_project(str(root), str(extended_root))
    assert source_belongs_to_project(str(extended_root), str(root))
    other = tmp_path / "other"
    other.mkdir()
    (other / ".git").mkdir()
    assert not source_belongs_to_project(str(other), str(extended_root))


def test_duplicate_delivery_coalesces_on_source_fingerprint(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path)
    run(monkeypatch, payload)
    run(monkeypatch, payload)
    assert len(inbox.pending(config)) == 1


def test_disabled_or_uninitialized_project_is_untouched(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path, enabled=False)
    assert run(monkeypatch, payload) == []
    assert inbox.pending(config) == []
    other = tmp_path / "other"
    other.mkdir()
    payload["cwd"] = str(other)
    assert run(monkeypatch, payload) == []


def test_session_start_starts_project_watcher_for_later_missed_compacts(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path, event="SessionStart")
    spawned = run(monkeypatch, payload)
    assert any(args[-1] == "--project-watch" for args in spawned)
    assert any("--chat" in args and "chat-1" in args for args in spawned)


def test_injection_events_emit_seywo_resume_context(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path, event="SessionStart")
    payload.pop("transcript_path")

    class FakeRetrieval:
        def __init__(self, store):
            pass

        def resume(self, **kwargs):
            return {
                "results": [
                    {
                        "kind": "chat_resume",
                        "focus": "主线焦点",
                        "goals": [{"title": "完成切换"}],
                        "open_questions": [],
                        "next_steps": [{"title": "重连验证"}],
                    }
                ]
            }

    monkeypatch.setattr(hook, "Retrieval", FakeRetrieval)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    assert hook.main() == 0
    result = json.loads(out.getvalue())
    assert result["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "主线焦点" in result["hookSpecificOutput"]["additionalContext"]
    assert "完成切换" in result["hookSpecificOutput"]["additionalContext"]


def test_other_events_and_bad_payload_exit_zero(tmp_path, monkeypatch):
    _, _, payload = project(tmp_path)
    payload["hook_event_name"] = "Stop"
    assert run(monkeypatch, payload) == []
    payload["session_id"] = "bad id"
    assert run(monkeypatch, payload) == []


def test_session_end_starts_only_deletion_reconciliation_without_recovery_work(tmp_path, monkeypatch):
    from seywo import chat_deletion

    config, _, payload = project(tmp_path, event='SessionEnd')
    monkeypatch.setattr(chat_deletion, 'available', lambda _: True)
    spawned = run(monkeypatch, payload)
    assert len(spawned) == 1
    assert spawned[0][6:] == ['seywo.chat_deletion', '--config', config['_path'], '--settle']
    assert not inbox.pending(config)


def test_session_end_uses_the_shared_terminal_recovery(tmp_path, monkeypatch):
    from seywo import chat_deletion
    config, source, payload = project(tmp_path, event='SessionEnd')
    monkeypatch.setattr(chat_deletion, 'available', lambda _: True)
    calls = []
    monkeypatch.setattr(hook, 'recover_current', lambda *args: calls.append(args) or True)
    spawned = run(monkeypatch, payload)
    assert calls == [(config, 'chat-1', str(source), 'SessionEnd')]
    assert any(args[6:] == ['seywo.chat_deletion', '--config', config['_path'], '--settle'] for args in spawned)
    assert not inbox.pending(config)


def test_postcompact_snapshots_its_own_segment(tmp_path, monkeypatch):
    config, source, payload = project(tmp_path, event="PostCompact")
    run(monkeypatch, payload)
    first = Path(inbox.pending(config)[0]["snapshot"])
    with open_source(first) as saved, source.open("rb") as original:
        captured = saved.read()
        assert captured == b"".join(records(original))
    # A later compact must never overwrite the segment a worker may still read.
    inbox.claim(config, inbox.pending(config)[0])
    run(monkeypatch, payload)
    second = Path(inbox.pending(config)[0]["snapshot"])
    # Exact content has one immutable manifest; a second boundary may share it.
    assert second == first
    with open_source(second) as saved:
        assert saved.read() == captured


def test_claim_then_record_writes_a_second_record(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path)
    run(monkeypatch, payload)
    claimed = inbox.claim(config, inbox.pending(config)[0])
    assert claimed["state"] == "claimed"
    run(monkeypatch, payload)
    items = inbox.pending(config)
    assert len(items) == 1 and items[0]["state"] == "pending"


def test_failed_record_is_retryable(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path)
    run(monkeypatch, payload)
    item = inbox.pending(config)[0]
    inbox.finish(config, item, state="failed", error="source_missing")
    fail = inbox.failed(config, "chat-1")
    assert fail[0]["error_code"] == "source_missing"
    inbox.retry(config, fail[0])
    assert len(inbox.pending(config)) == 1


def test_cli_hook_subcommand_uses_stdin(tmp_path, monkeypatch):
    from seywo.cli import main

    config, _, payload = project(tmp_path)
    monkeypatch.setattr(hook.subprocess, "Popen", lambda *a, **k: None)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    out = io.StringIO()
    monkeypatch.setattr("sys.stdout", out)
    assert main(["hook"]) == 0
    assert out.getvalue() == ""
    assert len(inbox.pending(config)) == 1


def test_forked_chat_uses_transcript_identity_not_payload_session_id(
    monkeypatch, tmp_path
):
    """Codex reports the *root* thread in session_id; the transcript's first
    record names the actual chat. Trusting the payload binds a fork's turns to
    its parent and never creates the child chat."""
    config, source, payload = project(tmp_path, chat="child")
    payload["session_id"] = "root"
    # The source already carries the child's identity; make the metadata explicit.
    lines = source.read_text().splitlines()
    record = json.loads(lines[0])
    record["payload"] = {
        "session_id": "root",
        "id": "child",
        "parent_thread_id": "root",
        "cwd": str(tmp_path / "project"),
    }
    source.write_text("\n".join([json.dumps(record), *lines[1:]]) + "\n")
    run(monkeypatch, payload)
    items = inbox.pending(config)
    assert [i["chat_id"] for i in items] == ["child"]


def test_hook_falls_back_to_payload_when_identity_is_unreadable(monkeypatch, tmp_path):
    config, source, payload = project(tmp_path)
    payload["session_id"] = "payload-chat"
    source.write_text("not json\n")
    run(monkeypatch, payload)
    assert [i["chat_id"] for i in inbox.pending(config)] == ["payload-chat"]


def test_stop_without_an_unfinished_compact_never_captures_or_starts_model_work(tmp_path, monkeypatch):
    config, _, payload = project(tmp_path, event='Stop')
    assert run(monkeypatch, payload) == []
    assert not inbox.pending(config, 'chat-1')
    assert not (inbox.root(config) / 'live').exists()


def test_default_off_keeps_boundary_without_model_worker(tmp_path,monkeypatch):
    config, _, payload=project(tmp_path)
    assert not run(monkeypatch,payload)
    assert len(inbox.pending(config,'chat-1'))==1
    from seywo import maintain
    monkeypatch.setattr(maintain,'run_chat',lambda *_: raise_unexpected())
    def raise_unexpected():
        raise AssertionError('closed chat must not run')
    assert maintain.main(['--config',config['_path'],'--chat','chat-1'])==0
