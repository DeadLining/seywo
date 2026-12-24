"""Project projections over published, visible L1 evidence. Reads never initialize L2."""
import json
import time
from pathlib import Path

from . import progress_model, work_memory, token_usage
from .panel_work import event_time
from .retrieval import Retrieval, identity, page, snapshot
from .runtime_platform import FileLease
from .store import Store, digest, encode


def _state(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='progress_head'").fetchone():
        row = db.execute('SELECT body FROM progress_head WHERE id=1').fetchone()
        if row:
            return json.loads(row[0])
    return dict(version=0, revision=0, goal='', processed=[], nodes={}, signal='',
                failures=0, retry=0, error='', rebuild=False, updated=None)


def _save(db, state):
    db.execute('CREATE TABLE IF NOT EXISTS progress_head(id INTEGER PRIMARY KEY,body TEXT NOT NULL)')
    state['revision'] += 1
    db.execute('INSERT OR REPLACE INTO progress_head VALUES(1,?)', (encode(state),))


def _previous(db, state):
    if state['version'] < 2 or state['rebuild'] or state['signal'] != _signal(db):
        return None
    return db.execute('SELECT version,body FROM progress_versions WHERE version<? ORDER BY version DESC LIMIT 1',
                      (state['version'],)).fetchone()


def invalidate(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='progress_head'").fetchone():
        return
    state = _state(db)
    state.update(nodes={}, processed=[], signal='', rebuild=True, retry=0, error='', updated=None)
    state.pop('draft', None)
    _save(db, state)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='progress_versions'").fetchone():
        db.execute('DELETE FROM progress_versions')


def _signal(db):
    # A level-triggered queue: even a lost worker notification survives restart.
    inputs = [list(map(tuple, db.execute(q))) for q in (
        'SELECT chat_id,version,override_revision FROM narrative_heads ORDER BY chat_id',
        'SELECT id,head_snapshot FROM source_segments ORDER BY id')]
    if work_memory.exists(db):
        inputs.append(list(map(tuple, db.execute('SELECT id,status FROM work_memories ORDER BY id'))))
    return digest(encode(inputs)) if any(inputs) else ''


def _items(reader):
    chats = reader.scope()
    for head, doc in reader._documents(chats):
        chat = head['chat_id']
        for item in doc['items']:
            if not item.get('hidden'):
                yield chat, item, identity('n', chat, head['version'], item['id'])
    for m in work_memory.list_rows(reader.db, chats) if chats else ():
        if m['status'] == 'active' and m['scope'] == 'project':
            yield m['chat_id'], dict(m, evidence=[m], type=m['kind'], attribution='manual'), None


def _facts(store):
    reader = Retrieval(store)
    result = {}
    for chat, item, oid in _items(reader):
        refs, times = [], []
        for ref in item['evidence']:
            if ref.get('relation', 'supports') != 'supports':
                continue
            valid, stamp = event_time(store.db, chat, ref)
            if not valid:
                refs = []
                break
            refs.append({k: ref[k] for k in ('event_id', 'snapshot_id', 'start', 'end')})
            times.append(stamp or 0)
        if not refs:
            continue
        ref = refs[-1]
        source = reader.read_source(chat, **dict(ref, end=min(ref['end'], ref['start'] + 850)))
        if not source.get('source_current') or not source.get('text'):
            continue
        data = {k: item.get(k) for k in ('type', 'scope', 'title', 'status', 'attribution')}
        data.update(time=max(times) or None, excerpt=source['text'], chat=digest(chat)[:10])
        key = digest(encode([chat, item['id'], data, refs]))
        result[key] = dict(key=key, input=data, evidence=dict(chat_id=chat, object_id=oid,
                           title=item['title'], references=refs))
    return result


def _attach_artifacts(db, nodes):
    """Only visible files backed by an exact evidence event in the same snapshot."""
    from . import artifacts
    if not artifacts._exists(db):
        return
    owners = {}
    for node in nodes:
        for evidence in node['evidence']:
            for ref in evidence['references']:
                key = evidence['chat_id'], ref['event_id'], ref['snapshot_id']
                owners.setdefault(key, {})[node['id']] = node
    for chat, event, snap, key, path in db.execute(
            """SELECT chat,event,snapshot,id,path FROM artifact_refs
               WHERE visible=1 AND id NOT IN (SELECT id FROM artifact_hidden)
               ORDER BY path,id"""):
        for node in owners.get((chat, event, snap), {}).values():
            node.setdefault('files', []).append(dict(id=key, chat_id=chat, name=Path(path).name))


def _uncited_requests(facts, nodes):
    cited = {k for node in nodes.values() for k in node['sources']}
    return [fact['evidence'] for key, fact in sorted(facts.items(),
            key=lambda item: item[1]['input']['time'] or 0, reverse=True)
            if key not in cited and fact['input']['type'] in ('goal', 'next_step')
            and fact['input']['attribution'] == 'user_statement'
            and fact['input']['status'] == 'open']


def view(store, *, include_requests=False):
    with snapshot(store):
        state = _state(store.db)
        facts = _facts(store)
        changed = set(state['processed']) != facts.keys() or state['rebuild']
        status = 'failed' if state['error'] else 'pending' if changed else 'ready' if facts else 'empty'
        nodes = []
        # Derived text may depend on earlier context beyond its direct citations.
        # Invalidate the entire projection on destructive edits, not on append.
        if set(state['processed']) <= facts.keys():
            for n in state['nodes'].values():
                nodes.append({**{k: v for k, v in n.items() if k != 'sources'},
                              'evidence': [facts[k]['evidence'] for k in n['sources']]})
        _attach_artifacts(store.db, nodes)
        nodes.sort(key=lambda n: n['time'] or 0, reverse=True)
        previous = _previous(store.db, state) if not changed else None
        extra = {}
        if include_requests and not changed:
            extra['uncited_requests'] = _uncited_requests(facts, state['nodes'])
        return dict(**extra, state=status, version=state['version'], revision=state['revision'],
                    previous_version=previous[0] if previous else None,
                    goal=state['goal'], updated=state['updated'], nodes=nodes, error=state['error'],
                    chats=len({f['evidence']['chat_id'] for f in facts.values()}), model_calls=0)


def query(store, mode, node_id=None, offset=0, limit=12, max_bytes=8192):
    result = view(store)
    nodes = result.pop('nodes')
    result.pop('model_calls')
    if mode == 'evidence':
        node = next((n for n in nodes if n['id'] == node_id), None)
        if not node:
            raise ValueError('unknown_progress_node')
        rows = [dict(chat_id=e['chat_id'], object_id=e['object_id'], **ref)
                for e in node['evidence'] for ref in e['references']]
    else:
        if mode == 'overview':
            nodes = [n for n in nodes if n['lane'] == 'main' and n['state'] not in ('superseded','rejected')]
            nodes.sort(key=lambda n: ('goal','phase','issue','direction','decision','evaluation',
                                      'milestone','change','artifact').index(n['kind']))
        elif mode == 'timeline':
            nodes = [n for n in nodes if n['kind'] in ('phase','milestone')]
        elif mode == 'decisions':
            nodes = [n for n in nodes if n['kind'] == 'decision']
        rows = [{k: v for k, v in node.items() if k != 'evidence'} for node in nodes]
    return page(rows, offset=offset, limit=limit, max_bytes=max_bytes, **result)


def edit(store, revision, action, goal=''):
    with store._transaction():
        state = _state(store.db)
        if state['revision'] != revision:
            raise ValueError('progress_revision_conflict')
        if action in ('lock', 'unlock'):
            goal = work_memory.text(goal.strip(), 'goal', 240) if action == 'lock' else ''
            store.db.execute('CREATE TABLE IF NOT EXISTS progress_goals(revision INTEGER PRIMARY KEY, goal TEXT, changed REAL)')
            store.db.execute('INSERT INTO progress_goals VALUES(?,?,?)', (revision, goal, time.time()))
            state.update(goal=goal, rebuild=True, goal_changed=True)
        elif action == 'rollback':
            previous = _previous(store.db, state)
            if not previous or not set(state['processed']) <= _facts(store).keys():
                raise ValueError('progress_rollback_unavailable')
            state.update(nodes=json.loads(previous['body']), version=state['version']+1, updated=time.time())
            store.db.execute('INSERT INTO progress_versions VALUES(?,?)', (state['version'], previous['body']))
        elif action == 'rebuild':
            state['rebuild'] = True
        elif action != 'retry':
            raise ValueError('unknown_progress_action')
        if action != 'retry':
            state.pop('draft', None)
        state.update(retry=0, failures=0, error='')
        _save(store.db, state)
        return {'revision': state['revision'], 'model_calls': 0}


def due(config):
    if not config.get('hook', {}).get('enabled') or (Path(config['_path']).parent / 'disabled').exists():
        return False
    with Store(config, read_only=True) as store, snapshot(store):
        state = _state(store.db)
        return state['retry'] <= time.time() and (state['rebuild'] or state['signal'] != _signal(store.db))


def _provider(config):
    from .settings import read_provider
    from .codex_transport import CodexTransport
    from .transport import Transport
    provider = read_provider(config)
    args = dict(model=provider['model'], timeout=max(provider['timeout'], 420))
    if provider.get('backend') == 'codex':
        effort = provider['reasoning_effort']
        return CodexTransport(**args, reasoning_effort='low' if effort == 'none' else effort)
    if not provider.get('_api_key'):
        raise ValueError('missing_provider_credential')
    return Transport(provider['endpoint'], provider['_api_key'], **args)


def update(config, complete=None):
    with FileLease(Path(config['_path']).parent / 'progress.lock') as lease:
        if not lease.acquire(blocking=False):
            return 'busy'
        with Store(config, read_only=True) as store, snapshot(store):
            state = _state(store.db)
            signal = _signal(store.db)
            if state['signal'] == signal and not state['rebuild']:
                return 'idle'
            facts = _facts(store)
        processed = set(state['processed'])
        invalid = not processed <= facts.keys()
        reset = state['rebuild'] or invalid
        nodes = {} if reset else dict(state['nodes'])
        incoming = sorted((f for k, f in facts.items() if reset or k not in processed),
                          key=lambda f: (f['input']['time'] or 0, f['key']))
        draft = state.pop('draft', None)
        if draft and draft['signal'] == signal:
            nodes = draft['nodes']
            incoming = incoming[draft['count']:]
            count = draft['count']
        else:
            count = 0
        transport = None
        def execute(payload):
            nonlocal transport
            if transport is None:
                transport = _provider(config)
            result = transport.complete_progress(payload)
            with Store(config) as usage:
                token_usage.record(usage.db, None, result)
            if result.get('finish') != 'complete':
                raise ValueError('progress_provider_failed')
            return result['output']
        try:
            complete = complete or execute
            position = 0
            batch_size = 16
            while position < len(incoming):
                candidate = dict(nodes)
                batch = incoming[position:position+batch_size]
                try:
                    progress_model.apply(candidate, batch, state['goal'], complete, facts=facts)
                except ValueError as exc:
                    # A model can compress a dense chunk into more than the bounded
                    # 16-row output. Halving preserves every fact and lets later
                    # chunks continue instead of failing the whole rebuild.
                    if str(exc) != 'invalid_progress_changes' or len(batch) == 1:
                        raise
                    batch_size = len(batch) // 2
                    continue
                nodes = candidate
                count += len(batch)
                position += len(batch)
                if position < len(incoming):
                    state['draft'] = dict(signal=signal, count=count, nodes=nodes)
                    with Store(config) as store, store._transaction():
                        if _signal(store.db) != signal or _state(store.db)['revision'] != state['revision']:
                            return 'stale'
                        _save(store.db, state)
        except Exception as exc:
            state['failures'] += 1
            state.update(error=f'{type(exc).__name__}:{exc}', retry=time.time() + min(3600, 30 * 2 ** min(7, state['failures'])))
        else:
            state.pop('draft', None)
            if nodes != state['nodes']:
                state.update(nodes=nodes, version=state['version'] + 1, updated=time.time())
            state.update(signal=signal, processed=sorted(facts), failures=0, retry=0, error='', rebuild=False)
        finally:
            if transport and hasattr(transport, 'close'):
                transport.close()
        # No database transaction or chat maintenance lock spans inference.
        with Store(config) as store, store._transaction():
            db = store.db
            if _signal(db) != signal or _state(db)['revision'] != state['revision']:
                return 'stale'
            db.execute('CREATE TABLE IF NOT EXISTS progress_versions(version INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            if invalid or (state.get('goal_changed') and not state['error']):
                db.execute('DELETE FROM progress_versions')
            if not state['error']:
                state.pop('goal_changed', None)
            if state['version'] and not state['error']:
                db.execute('INSERT OR IGNORE INTO progress_versions VALUES(?,?)', (state['version'], encode(nodes)))
            _save(db, state)
        return 'failed' if state['error'] else 'ready'


if __name__ == '__main__':
    import argparse
    from .config import load_config
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', required=True, type=Path)
    config = load_config(parser.parse_args().config)
    if due(config):
        update(config)
