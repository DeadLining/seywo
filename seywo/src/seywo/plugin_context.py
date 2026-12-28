"""Codex request identity -> exact, read-only workspace catalog lookup.

The desktop attaches thread_id/threadId to MCP calls. It does not include the
workspace in MCP Apps hostContext. Never infer identity from recency, process
cwd, another project's Seywo state, or an inherited CODEX_THREAD_ID.
"""
from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
from uuid import UUID

from .sqlite_paths import sqlite_uri


def host_thread_id(context):
    try:
        meta = context.request_context.meta
    except (AttributeError, ValueError):
        return None
    values = [getattr(meta, key, None) for key in ('thread_id', 'threadId')]
    values = [value for value in values if value is not None]
    if not values or any(value != values[0] for value in values):
        return None
    value = values[0]
    if not isinstance(value, str):
        return None
    try:
        return value if str(UUID(value)) == value else None
    except ValueError:
        return None


def catalog_home(*, plugin_root=None):
    """Locate this host's catalog even when Codex filters CODEX_HOME from MCP.

    PLUGIN_DATA is supplied by Codex and retains the configured installation
    root. Only the verified agent-plugins layout is recognized; no search.
    """
    if value := os.environ.get('CODEX_HOME'):
        return Path(value)
    data = Path(os.environ.get('PLUGIN_DATA', ''))
    if (data.is_absolute() and len(data.parents) >= 4
            and [parent.name for parent in list(data.parents)[:3]] == ['agent-plugins', 'data', 'plugins']):
        return data.parents[3]
    # Codex's compatible plugin loader resolves cwd but does not inject the
    # Agent Plugins environment. The entrypoint supplies its own exact root.
    root = Path(plugin_root if plugin_root is not None else os.environ.get('PLUGIN_ROOT', ''))
    if (root.is_absolute() and len(root.parents) >= 5
            and root.parents[2].name == 'cache' and root.parents[3].name == 'plugins'):
        return root.parents[4]
    return Path.home() / '.codex'


def _open_catalog(home=None):
    directory = Path(home) if home is not None else catalog_home()
    # Schema version, not modification time. Never fall back to an older catalog
    # when the active schema exists but lacks this exact thread.
    catalogs = [(int(match[1]), path) for path in directory.glob('state_*.sqlite')
                if (match := re.fullmatch(r'state_(\d+)\.sqlite', path.name))]
    if not catalogs:
        raise FileNotFoundError('Codex catalog unavailable')
    path = max(catalogs, key=lambda item: item[0])[1]
    return closing(sqlite3.connect(sqlite_uri(path.resolve(), mode='ro'), uri=True, timeout=1))


def host_chat_titles(chat_ids):
    """Resolve just the admitted page of chat IDs against the live host catalog."""
    if not chat_ids:
        return {}
    placeholders = ','.join('?' for _ in chat_ids)
    try:
        with _open_catalog() as db:
            rows = db.execute(f'SELECT id, name, title FROM threads WHERE id IN ({placeholders})', chat_ids)
            return {chat: (name or '').strip() or (title or '').strip() for chat, name, title in rows}
    except (sqlite3.Error, OSError):
        return {}


def _catalog_path(context, column, *, home=None):
    thread = host_thread_id(context)
    if thread is None:
        return None
    try:
        with _open_catalog(home) as db:
            row = db.execute(f'SELECT {column} FROM threads WHERE id=?', (thread,)).fetchone()
    except (sqlite3.Error, OSError):
        return None
    if row is None or not isinstance(row[0], str):
        return None
    root = Path(row[0])
    return root if root.is_absolute() else None


def host_workspace(context, *, home=None):
    path = _catalog_path(context, 'cwd', home=home)
    return path if path and path.is_dir() else None


def host_transcript(context):
    path = _catalog_path(context, 'rollout_path')
    return path if path and path.is_file() else None


def current_chat(store, context):
    """Physical host identity is a Chat only after exact local admission checks."""
    identity = host_thread_id(context)
    if identity is None or not store.db.execute('SELECT 1 FROM chats WHERE id=?', (identity,)).fetchone():
        return identity, None
    from .admission import NonHumanSource
    try:
        store.require_human_chat(identity)
    except NonHumanSource:
        return identity, None
    return identity, identity


def project_threads(store, selected=None, *, excluded=None):
    """Picker metadata only. Never import a transcript while listing a project."""
    import json
    from .maintenance_status import CHAT
    from .forks import parent_id
    from .admission import require_human, NonHumanSource

    root = str(Path(store.config['project_root']).resolve())
    try:
        with _open_catalog() as db:
            db.row_factory = sqlite3.Row
            columns = {r[1] for r in db.execute('PRAGMA table_info(threads)')}
            if not {'id', 'cwd'} <= columns:
                return {}
            timestamps = ('recency_at_ms', 'recency_at', 'updated_at_ms', 'updated_at',
                          'created_at_ms', 'created_at')
            fields = ('id', 'name', 'title', 'rollout_path', 'source', 'thread_source',
                      'parent_thread_id', 'forked_from_id', 'forked_from') + timestamps
            projection = ','.join(f for f in fields if f in columns)
            sql = f'SELECT {projection} FROM threads WHERE cwd=?'
            args = (root,)
            if selected is not None:
                sql += ' AND id=?'
                args += (selected,)
            rows = [dict(r) for r in db.execute(sql, args)]
    except (sqlite3.Error, OSError):
        return {}
    deleted = ({r[0] for r in store.db.execute('SELECT chat_id FROM tombstones')}
               if selected is None else {selected} if store.chat_deleted(selected) else set())
    result = {}
    for row in rows:
        chat = row['id']
        if not isinstance(chat, str) or not CHAT.fullmatch(chat) or chat in deleted:
            continue
        source = row.get('source')
        try:
            if row.get('thread_source') not in (None, '', 'user'):
                raise NonHumanSource('internal_thread')
            if isinstance(source, str) and source.lstrip().startswith('{'):
                source = json.loads(source)
            require_human({'source': source})
        except ValueError:
            if excluded is not None:
                excluded.add(chat)
            continue
        stamp = next((int(row[key] * (1 if key.endswith('_ms') else 1000))
                      for key in timestamps if isinstance(row.get(key), (int, float)) and row[key] > 0), 0)
        result[chat] = dict(title=(row.get('name') or '').strip() or (row.get('title') or '').strip(),
                            activity=stamp, path=row.get('rollout_path'), parent=parent_id(row))
    return result
