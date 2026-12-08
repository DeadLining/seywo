"""Local deliverable references. The model can select only offered link indexes."""

import base64
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote

from .plugin_context import catalog_home

# Match Markdown links (including image embeds, angle targets and one level of parentheses).
LINK = re.compile(
    r"\[[^\]\n]{0,240}\]\(\s*(?:<([^<>\n]{1,1500})>|((?:[^()\n]|\([^()\n]{0,180}\)){1,1500}?))\s*\)"
)
MAX_OFFERED = 16
FORMATS = set(
    "png jpg jpeg webp gif pdf md txt csv tsv docx xlsx pptx html htm json zip svg py js ts css yaml yml toml ipynb tex mp4 mov mp3 wav".split()
)
OPENABLE = set(
    "png jpg jpeg webp gif pdf txt md docx xlsx pptx csv html htm mp4 mov mp3 wav".split()
)
PROMPT = "\nartifact_candidates=[轮次,文件名]。artifact_indexes 只选用户明确索要、助手已交付的文件序号（从0开始）。参考、排查、测试佐证和不确定项不选。"


def _path(config, chat, raw):
    raw = unquote(raw)
    if (
        not raw
        or any(ord(c) < 32 for c in raw)
        or raw.startswith(("~", "//", "\\\\"))
        or "://" in raw
        or ":" in raw[2:]
    ):
        return None
    path = Path(raw)
    if path.suffix.lower()[1:] not in FORMATS or ".." in path.parts:
        return None
    root = Path(config["project_root"]).resolve()
    try:
        path = (root / path).resolve()
        if path.is_relative_to(root) and not any(
            p.startswith(".") for p in path.relative_to(root).parts
        ):
            return path
        # Codex conversation previews are kept outside the repository, by date and exact chat.
        relative = path.relative_to((catalog_home() / "visualizations").resolve())
        if (
            len(relative.parts) >= 5
            and relative.parts[3] == chat
            and all(p.isdecimal() for p in relative.parts[:3])
            and not any(p.startswith(".") for p in relative.parts[4:])
        ):
            return path
    except (ValueError, OSError, RuntimeError):
        pass
    return None


def candidates(config, chat, turns):
    found = []
    for turn, packet in enumerate(turns):
        seen = set()
        for source in packet["sources"]:
            if source["role"] != "assistant":
                continue
            for match in LINK.finditer(source["text"]):
                path = _path(config, chat, match[1] or match[2])
                if path is None or path in seen:
                    continue
                seen.add(path)
                found.append(
                    (turn, str(path), source["event_id"], source["snapshot_id"])
                )
    return found


def selection(output, size):
    # Artifact classification is optional enrichment. A malformed answer must
    # never prevent a valid narrative from publishing or trigger another call.
    if not isinstance(output, dict) or not size:
        return output, set()
    core = dict(output)
    indexes = core.pop("artifact_indexes", [])
    return core, {i for i in indexes if type(i) is int and 0 <= i < size} if isinstance(
        indexes, list
    ) else set()


def _exists(db):
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='artifact_refs' AND type='table'"
    ).fetchone()


def _id(path):
    return hashlib.sha256(os.fsencode(os.path.normcase(path))).hexdigest()


def save(db, chat, rows, selected):
    if not selected:
        return
    db.execute("CREATE TABLE IF NOT EXISTS artifact_hidden(id TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS artifact_refs (
        chat TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE, id TEXT NOT NULL,
        path TEXT NOT NULL, event TEXT NOT NULL, snapshot TEXT NOT NULL, visible INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(chat,id))""")
    for i, (_, path, event, snap) in enumerate(rows):
        if i not in selected:
            continue
        db.execute(
            """INSERT INTO artifact_refs(chat,id,path,event,snapshot) VALUES(?,?,?,?,?) ON CONFLICT(chat,id)
            DO UPDATE SET event=excluded.event,snapshot=excluded.snapshot""",
            (chat, _id(path), path, event, snap),
        )


def listing(store, chat, *, offset, limit):
    if offset < 0 or not 1 <= limit <= 50:
        raise ValueError("invalid_artifact_page")
    if not _exists(store.db):
        return {"items": [], "total": 0}
    where = "visible=1 AND id NOT IN (SELECT id FROM artifact_hidden)" + (
        " AND chat=?" if chat else ""
    )
    args = (chat,) if chat else ()
    total = store.db.execute(
        f"SELECT count(DISTINCT id) FROM artifact_refs WHERE {where}", args
    ).fetchone()[0]
    rows = store.db.execute(
        f"""SELECT id, min(chat) AS owner, path FROM artifact_refs WHERE {where}
        GROUP BY id ORDER BY path,id LIMIT ? OFFSET ?""",
        (*args, limit, offset),
    )
    return {
        "items": [
            dict(id=r["id"], chat_id=r["owner"], name=Path(r["path"]).name)
            for r in rows
        ],
        "total": total,
    }


def history(store, chat, offset, limit):
    """Page past indexed assistant messages only when the user opens the picker."""
    if offset < 0 or not 1 <= limit <= 50:
        raise ValueError("invalid_artifact_page")
    where = "kind='message' AND role='assistant' AND (channel IS NULL OR channel='final') AND state NOT IN ('excluded_mechanical','unavailable') AND coalesce(reason,'') NOT IN ('host_envelope_needs_adapter','compact_summary_mirror')"
    if chat:
        where += " AND chat_id=?"
    # Page by source occurrences; even a page with no links has a continuation.
    rows = store.db.execute(
        f"""SELECT chat_id,event_id,snapshot_id,safe_text FROM current_sources WHERE {where}
        ORDER BY row_id DESC LIMIT ? OFFSET ?""",
        (*((chat,) if chat else ()), limit + 1, offset),
    ).fetchall()
    items = {}
    for r in rows[:limit]:
        store.require_human_chat(r["chat_id"])
        source = dict(
            role="assistant",
            text=r["safe_text"],
            event_id=r["event_id"],
            snapshot_id=r["snapshot_id"],
        )
        for _, path, event, snap in candidates(
            store.config, r["chat_id"], [{"sources": [source]}]
        ):
            key = _id(path)
            if (
                _exists(store.db)
                and store.db.execute(
                    "SELECT 1 FROM artifact_refs WHERE chat=? AND id=? AND visible=1 AND id NOT IN (SELECT id FROM artifact_hidden)",
                    (r["chat_id"], key),
                ).fetchone()
            ):
                continue
            items.setdefault(
                (r["chat_id"], key),
                dict(
                    id=key,
                    name=Path(path).name,
                    chat_id=r["chat_id"],
                    event_id=event,
                    snapshot_id=snap,
                ),
            )
    return {
        "items": list(items.values()),
        "next": offset + limit if len(rows) > limit else None,
    }


def edit(store, chat, key, action, event=None, snap=None):
    store.require_human_chat(chat)
    with store._transaction():
        if action == "add":
            row = store.db.execute(
                """SELECT safe_text FROM current_sources WHERE chat_id=? AND event_id=? AND snapshot_id=?
                AND kind='message' AND role='assistant' AND (channel IS NULL OR channel='final')
                AND state NOT IN ('excluded_mechanical','unavailable') AND coalesce(reason,'') NOT IN ('host_envelope_needs_adapter','compact_summary_mirror')""",
                (chat, event, snap),
            ).fetchone()
            if row:
                source = dict(
                    role="assistant", text=row[0], event_id=event, snapshot_id=snap
                )
                matches = [
                    r
                    for r in candidates(store.config, chat, [{"sources": [source]}])
                    if _id(r[1]) == key
                ]
                if matches:
                    save(store.db, chat, matches, {0})
                    store.db.execute("DELETE FROM artifact_hidden WHERE id=?", (key,))
                    store.db.execute(
                        "UPDATE artifact_refs SET visible=1 WHERE chat=? AND id=?",
                        (chat, key),
                    )
                    return {"saved": True}
            raise ValueError("artifact_source_changed")
        if not _exists(store.db):
            raise ValueError("unknown_artifact")
        row = store.db.execute(
            "SELECT * FROM artifact_refs WHERE chat=? AND id=? AND visible=1 AND id NOT IN (SELECT id FROM artifact_hidden)",
            (chat, key),
        ).fetchone()
        if row is None:
            raise ValueError("unknown_artifact")
        if action in ("remove", "remove_project"):
            if action == "remove_project":
                store.db.execute(
                    "INSERT OR IGNORE INTO artifact_hidden VALUES(?)", (key,)
                )
                store.db.execute(
                    "UPDATE artifact_refs SET visible=0 WHERE id=?", (key,)
                )
            else:
                store.db.execute(
                    "UPDATE artifact_refs SET visible=0 WHERE chat=? AND id=?",
                    (chat, key),
                )
            return {"saved": True}
        path = _path(store.config, chat, row["path"])
        if path is None or str(path) != row["path"] or not path.is_file():
            return {"opened": False, "message": "文件已移动或删除"}
        # Only open passive file types in their native viewer. Reveal other files
        # in their containing folder, so a file reference cannot execute code.
        reveal = path.suffix.lower()[1:] not in OPENABLE
        if sys.platform == "darwin":
            subprocess.Popen(["open", *(["-R"] if reveal else []), str(path)])
        elif os.name == "nt":
            if reveal:
                subprocess.Popen(["explorer.exe", "/select,", str(path)])
            else:
                os.startfile(path)
        else:
            subprocess.Popen(["xdg-open", str(path.parent if reveal else path)])
        return {"opened": True, "revealed": reveal}


def detail(store, chat, key, *, preview=False):
    store.require_human_chat(chat)
    if not _exists(store.db):
        raise ValueError("unknown_artifact")
    row = store.db.execute(
        "SELECT path,event,snapshot FROM artifact_refs WHERE chat=? AND id=? AND visible=1 AND id NOT IN (SELECT id FROM artifact_hidden)",
        (chat, key),
    ).fetchone()
    if not row:
        raise ValueError("unknown_artifact")
    # Recover the original request from the same native turn, without copying it into the index.
    quote = store.db.execute(
        """SELECT substr(u.safe_text,1,240) FROM current_sources a
        JOIN current_sources u ON u.chat_id=a.chat_id AND u.turn_id=a.turn_id
        WHERE a.chat_id=? AND a.event_id=? AND u.role='user' AND u.kind='message'
        AND u.state='projected' ORDER BY u.record_no DESC LIMIT 1""",
        (chat, row["event"]),
    ).fetchone()
    path = _path(store.config, chat, row["path"])
    suffix = Path(row["path"]).suffix.lower()[1:]
    available = bool(path and str(path) == row["path"] and path.is_file())
    result = {
        "name": Path(row["path"]).name,
        "available": available,
        "quote": quote[0] if quote else "",
        "reveal": suffix not in OPENABLE,
    }
    if preview and available:
        # Return a bounded, transient preview only on click. No binary data in SQLite or the model input.
        try:
            if (
                suffix in {"png", "jpg", "jpeg", "webp", "gif"}
                and path.stat().st_size <= 96 * 1024
            ):
                with path.open("rb") as stream:
                    raw = stream.read(96 * 1024 + 1)
                if len(raw) <= 96 * 1024:
                    mime = "jpeg" if suffix == "jpg" else suffix
                    result["image"] = f"data:image/{mime};base64," + base64.b64encode(
                        raw
                    ).decode("ascii")
            elif suffix in {
                "md",
                "txt",
                "csv",
                "tsv",
                "json",
                "py",
                "js",
                "ts",
                "css",
                "yaml",
                "yml",
                "toml",
                "tex",
            }:
                with path.open("rb") as stream:
                    sample = stream.read(8193)
                result["text"] = sample[:8192].decode("utf-8", errors="replace") + (
                    "…" if len(sample) > 8192 else ""
                )
        except OSError:
            result["available"] = False
    return result
