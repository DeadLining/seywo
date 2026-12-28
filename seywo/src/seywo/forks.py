"""Human fork provenance. A session id, similar title or text alone is not a link."""
from pathlib import Path

from .admission import require_human, transcript_meta


def parent_id(meta):
    base = meta.get('history_base')
    for value in (meta.get('forked_from_id'), meta.get('parent_thread_id'), meta.get('forked_from'),
                  base.get('thread_id') if isinstance(base, dict) else None):
        if isinstance(value, str) and 0 < len(value) <= 256 and value != meta.get('id'):
            return value
    return None


def record_parent(db, chat, meta):
    # Captured sources may be pruned after publication. Preserve only the id,
    # never a foreign transcript path or any text from the parent.
    parent = parent_id(meta)
    if not parent:
        return
    db.execute('CREATE TABLE IF NOT EXISTS chat_forks('
               'chat_id TEXT PRIMARY KEY REFERENCES chats(id) ON DELETE CASCADE, parent_id TEXT NOT NULL)')
    db.execute('INSERT OR IGNORE INTO chat_forks VALUES(?,?)', (chat, parent))


def parent_for(store, chat, entry):
    if store.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chat_forks'").fetchone():
        row = store.db.execute('SELECT parent_id FROM chat_forks WHERE chat_id=?', (chat,)).fetchone()
        if row:
            return row[0]
    if entry.get('parent'):
        return entry['parent']
    path = entry.get('path')
    if not path:
        row = store.db.execute('SELECT transcript FROM compact_streams WHERE chat_id=? LIMIT 1', (chat,)).fetchone()
        path = row[0] if row else None
    if path and Path(path).is_absolute():
        meta = transcript_meta(path)
        if meta and meta.get('id') == chat:
            return parent_id(meta)
    return None


def group_order(ids, links, times):
    """Break malformed cycles, then visit families by newest descendant before paging."""
    parents = {c: p for c, p in links.items() if p in ids and p != c}
    seen = set()
    for chat in ids:
        path = {}
        while chat in parents and chat not in seen:
            if chat in path:
                for node in list(path)[path[chat]:]:
                    del parents[node]
                break
            path[chat] = len(path)
            chat = parents[chat]
        seen.update(path)
    children = {}
    for chat in ids:
        children.setdefault(parents.get(chat), []).append(chat)
    recent = times.copy()
    stack = list(children.get(None, []))
    order = []
    while stack:
        chat = stack.pop()
        order.append(chat)
        stack.extend(children.get(chat, []))
    for chat in reversed(order):
        if chat in parents:
            parent = parents[chat]
            recent[parent] = max(recent[parent], recent[chat])
    for group in children.values():
        group.sort(key=lambda c: (-recent[c], c))
    stack = list(reversed(children.get(None, [])))
    order = []
    while stack:
        chat = stack.pop()
        order.append(chat)
        stack.extend(reversed(children.get(chat, [])))
    return order, parents, children


def _live_messages(store, parent, path):
    """Read only local signatures when the parent's dialogue isn't indexed yet."""
    from .dialogue_capture import _CHUNK, _OversizedRecord
    if not path or not Path(path).is_absolute():
        return
    meta = transcript_meta(path)
    if not meta or meta.get('id') != parent:
        return
    require_human(meta)
    store._require_source_owner(meta)
    turn = None
    fields = {'type': True, 'timestamp': True, 'payload': {'type': True, 'turn_id': True, 'role': True}}
    with Path(path).open('rb') as handle:
        while first := handle.readline(_CHUNK):
            row, _, sha, complete = _OversizedRecord(handle, first).record(fields)
            if not complete or not isinstance(row, dict):
                return
            payload = row.get('payload')
            if not isinstance(payload, dict):
                continue
            if row.get('type') == 'turn_context' or payload.get('type') == 'task_started':
                turn = payload.get('turn_id')
            if payload.get('type') == 'message' and payload.get('role') in ('user', 'assistant'):
                yield (turn or row.get('timestamp'), sha)


def inherited_prefix(store, chat):
    """Only suppress a contiguous copied prefix with matching occurrence and original bytes."""
    from .plugin_context import project_threads
    entry = project_threads(store, chat).get(chat, {})
    parent = parent_for(store, chat, entry)
    if not parent or store.chat_deleted(parent):
        return None
    sql = ("SELECT ordinal,record_no,turn_id,occurred_at,raw_sha256 FROM current_sources "
           "WHERE chat_id=? AND kind='message' AND role IN ('user','assistant') ORDER BY ordinal,record_no")
    def signature(row):
        return row['turn_id'] or row['occurred_at'], row['raw_sha256']

    def match(original):
        end = None
        for child, key in zip(store.db.execute(sql, (chat,)), original):
            if not key[0] or signature(child) != key:
                break
            end = (child['ordinal'], child['record_no'])
        return end

    end = None
    try:
        source = project_threads(store, parent).get(parent, {})
        if parent_for(store, parent, source) == chat:
            return None
        if store.has_admitted_source(parent):
            store.require_human_chat(parent)
            end = match(signature(r) for r in store.db.execute(sql, (parent,)))
        # The parent can be switched off with only an older prefix indexed.
        if source.get('path'):
            live = match(_live_messages(store, parent, source['path']))
            if live and (not end or live > end):
                end = live
    except (OSError, ValueError):
        # Only verified matches can be skipped.
        pass
    return end
