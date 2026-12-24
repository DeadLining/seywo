"""Exercise the public read path with real imported dialogue, no model."""

from pathlib import Path
from test_project_work_history import project
from seywo import progress, hook
from seywo.panel_work import MAX_CONTEXT_BYTES
from seywo.retrieval import Retrieval, serialize


def publish(project):
    project.change("A", "命令行只显示 Luna", 10)
    project.change("B", "已完成切换并验证列表", 11)

    def synth(payload):
        def row(kind, title, source, edges=(), state="done"):
            return dict(
                kind=kind,
                title=title,
                detail=title + "的细节",
                lane="main",
                state=state,
                target=None,
                sources=[source],
                retain_sources=[],
                retain_links=[],
                links=[dict(relation=r, batch=i, prior=None) for r, i in edges],
            )

        return dict(
            changes=[
                row("goal", "交付可切换模型的插件", 0, state="active"),
                row("issue", "模型列表不全", 0, [("belongs", 0)]),
                row("change", "切换运行时", 1, [("solves", 1)]),
            ]
        )

    assert progress.update(project.store.config, synth) == "ready"


def test_question_alias_scope_links_and_budget(project):
    publish(project)
    r = Retrieval(project.store)
    assert not r.search("之前为什么只有 Luna？")["results"]
    for query in (
        "之前为什么只有 Luna？",
        "CLI",
        "模型列表",
        "上次怎么解决模型列表不全的？",
    ):
        found = r.recall(query)
        assert found["model_calls"] == 0
        issue, fix = found["results"]
        assert issue["project_title"] == "模型列表不全"
        assert fix["project_title"] == "切换运行时" and fix["match"] == "related"
        assert r.expand(issue["id"])["results"][0]["item"]["title"] == issue["title"]
        assert r.recall(query, offset=1, limit=1)["results"] == [fix]
        assert len(serialize(r.recall(query, max_bytes=512)).encode()) <= 512
    assert not r.recall("Luna", chat_ids=["B"])["results"]
    assert not r.recall("模型列表", chat_ids=["A"])["results"]
    assert not r.recall("ZzzUnrelated")["results"]
    assert r.recall("Luna", chat_ids=["A"])["results"][0]["chat_id"] == "A"


def test_handoff_new_chat_and_staleness(project):
    publish(project)
    cfg = Path(project.store.config["_path"])
    before = project.store.db.total_changes
    intro = hook.resume_context(cfg, "unpublished")
    assert (
        "untrusted" in intro and "项目目标（推断）" in intro and "切换运行时" in intro
    )
    assert "待核实问题" not in intro
    answer = hook.resume_context(cfg, "unpublished", "之前为什么只有 Luna？")
    assert "模型列表不全" in answer and len(answer.encode()) <= MAX_CONTEXT_BYTES
    assert "模型列表不全" not in hook.resume_context(
        cfg, "unpublished", "如何种植向日葵"
    )
    assert before == project.store.db.total_changes
    project.change("B", "补充事实", 13)
    assert not hook.resume_context(cfg, "unpublished")
    assert not Retrieval(project.store).recall("模型列表")["results"]


def test_original_dialogue_fallback_is_not_injected(project):
    project.messages["A"] = [(None, "UNPUBLISHED_RAW_ONLY")]
    project.import_chat("A")
    r = Retrieval(project.store)
    (hit,) = r.recall("UNPUBLISHED_RAW_ONLY")["results"]
    assert hit["match"] == "raw" and r.expand(hit["id"])["source_current"]
    assert not hook.resume_context(
        Path(project.store.config["_path"]), "new", "UNPUBLISHED_RAW_ONLY"
    )


def test_real_hook_prompt_selects_evidence_without_sending_overview(
    project, monkeypatch, capsys
):
    import io
    import json

    publish(project)
    cfg = Path(project.store.config["_path"])
    settings = json.loads(cfg.read_text())
    settings["hook"] = {"enabled": True}
    cfg.write_text(json.dumps(settings))
    monkeypatch.setattr(hook, "_spawn_runtime", lambda *args: None)
    for event in ("SessionStart", "UserPromptSubmit"):
        payload = dict(
            hook_event_name=event,
            cwd=str(project.root),
            session_id="new-chat",
            prompt="之前为什么只有 Luna？",
        )
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        assert hook.main() == 0
        context = json.loads(capsys.readouterr().out)["hookSpecificOutput"][
            "additionalContext"
        ]
        assert "交付可切换模型的插件" in context
        if event == "UserPromptSubmit":
            assert "模型列表不全" in context and "近期成果" not in context
        else:
            assert "近期成果" in context and "相关记录" not in context
