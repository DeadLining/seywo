import json
from pathlib import Path

import pytest

from seywo import artifacts, inbox, maintain
from seywo.compact_model import schema_for
from seywo.config import initialize, load_config
from seywo.store import Store
from test_compact_maintain import CompactTransport
from test_s2 import message


def test_artifacts_across_compact_history_and_user_edits(tmp_path, monkeypatch):
    config = load_config(Path(initialize(tmp_path)["config"]))
    config["hook"] = {"enabled": True, "pipeline": "seywo-compact-v1"}

    class Model(CompactTransport):
        def complete_compact(self, **kwargs):
            result = super().complete_compact(**kwargs)
            assert kwargs["payload"]["artifact_candidates"] == [
                [0, "交付文件.md"],
                [0, "debug.png"],
            ]
            assert "artifact_indexes" in schema_for(kwargs["payload"])["required"]
            result["output"]["artifact_indexes"] = [0]
            return result

    model = Model()
    monkeypatch.setattr(maintain, "Transport", lambda *a, **kw: model)
    monkeypatch.setattr(
        maintain,
        "read_provider",
        lambda *_: {
            "endpoint": "http://example.invalid/responses",
            "model": model.model,
            "_api_key": "fixture",
            "timeout": 5,
            "max_output_tokens": 1200,
        },
    )

    def compact(chat):
        source = tmp_path / f"{chat}.jsonl"
        records = [
            {"type": "session_meta", "payload": {"cwd": str(tmp_path), "id": chat}},
            {"type": "turn_context", "payload": {"turn_id": "t", "root_turn_id": "t"}},
            message("给我整理好的文档"),
            message(
                "已交付：[报告](交付文件.md)。检查截图：[截图](debug.png)。",
                "assistant",
            ),
        ]
        source.write_text("".join(json.dumps(r) + "\n" for r in records))
        inbox.record(config, chat, "PreCompact", str(source))
        assert maintain.run_chat(config, chat)["state"] == "done"

    compact("a")
    compact("b")
    assert model.calls == 2
    with Store(config) as store:

        def listing(chat=None):
            return artifacts.listing(store, chat, offset=0, limit=10)

        (only,) = listing()["items"]
        key = only["id"]
        assert only["name"] == "交付文件.md"
        assert artifacts.detail(store, "a", key)["available"] is False
        file = tmp_path / "交付文件.md"
        file.write_text("test")
        assert artifacts.detail(store, "a", key)["quote"] == "给我整理好的文档"
        artifacts.edit(store, "a", key, "remove")
        assert listing("a")["total"] == 0 and listing()["total"] == 1
        artifacts.edit(store, "b", key, "remove_project")
        assert listing()["total"] == 0 and file.exists()
    compact("c")
    with Store(config) as store:
        assert listing()["total"] == 0
        choices = artifacts.history(store, "a", 0, 30)["items"]
        doc = next(r for r in choices if r["id"] == key)
        with pytest.raises(ValueError, match="artifact_source_changed"):
            artifacts.edit(store, "b", key, "add", doc["event_id"], doc["snapshot_id"])
        artifacts.edit(store, "a", key, "add", doc["event_id"], doc["snapshot_id"])
        assert listing()["total"] == 1 and listing("a")["total"] == 1
        debug = next(r for r in choices if r["name"] == "debug.png")
        artifacts.edit(
            store, "a", debug["id"], "add", debug["event_id"], debug["snapshot_id"]
        )
        assert listing("a")["total"] == 2
        store.delete_chat("a")
        assert listing()["total"] == 1


def test_source_policy_and_unknown_model_indexes(tmp_path, monkeypatch):
    monkeypatch.setattr(artifacts, "catalog_home", lambda: tmp_path / ".codex")
    config = {"project_root": str(tmp_path / "project")}
    viz = tmp_path / ".codex/visualizations/2026/12/04/chat/file.html"
    assert artifacts._path(config, "chat", str(viz)) == viz
    assert artifacts._path(config, "other", str(viz)) is None
    for path in [
        "../secret.md",
        ".seywo/config.json",
        "https://example.test/pic.png",
        "//share/report.md",
    ]:
        assert artifacts._path(config, "chat", path) is None
    assert artifacts.selection(
        {"changes": [], "artifact_indexes": [True, 1, 1, -1, 99]}, 2
    ) == ({"changes": []}, {1})
    assert "artifact_indexes" not in schema_for({})["properties"]
