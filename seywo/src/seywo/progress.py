"""Project projections over published, visible L1 evidence. Reads never initialize L2."""
import json
import re
import time
from datetime import date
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
            state = json.loads(row[0])
            state.setdefault('work_goals', {})
            return state
    return dict(version=0, revision=0, goal='', work_goals={}, processed=[], nodes={}, signal='',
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
    state.update(nodes={}, work_goals={}, processed=[], signal='', rebuild=True, retry=0, error='', updated=None)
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


# These are excerpt selection hints only. The model checks the actual meaning.
_FEEDBACK = re.compile(r'确认|否定|不同意|改成|不对|暂停|恢复|放弃|验收|取消|纠正|通过|同意|反馈|approve|reject|pause', re.I)
_TEST = re.compile(r'测试|验证|复测|实测|验收|跑分|pytest|passed|failed|benchmark|\btests?\b|测得|准确率|召回率|成功率|耗时|延迟', re.I)


def _excerpts(rows):
    buckets = {k: [] for k in progress_model.FIELDS}
    seen = set()
    for row in sorted(rows, key=lambda r: r['time']):
        key = row['role'], row['text']
        if key in seen:
            continue
        seen.add(key)
        if row['role'] == 'user':
            field = 'user_feedback' if _FEEDBACK.search(row['text']) else 'user_intent'
        else:
            field = 'verification' if _TEST.search(row['text']) else 'execution_result'
        buckets[field].append(row)
    for field, values in buckets.items():
        buckets[field] = progress_model._sample(values, 2)
    count = sum(map(len, buckets.values()))
    for values in buckets.values():
        for row in values:
            row['text'] = row['text'][:850 // count]
    return buckets


def _facts(store, *, excerpts=True):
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
        # Preserve the v1 fact key so an upgrade alone never invalidates a projection.
        def read(ref):
            return reader.read_source(chat, **dict(ref, end=min(ref['end'], ref['start'] + 850)))

        last = read(refs[-1])
        if not last.get('source_current') or not last.get('text'):
            continue
        data = {k: item.get(k) for k in ('type', 'scope', 'title', 'status', 'attribution')}
        data.update(time=max(times) or None, excerpt=last['text'], chat=digest(chat)[:10])
        key = digest(encode([chat, item['id'], data, refs]))
        del data['excerpt']
        if excerpts:
            rows = []
            for i, (ref, stamp) in enumerate(zip(refs, times)):
                source = last if i == len(refs)-1 else read(ref)
                if not source.get('source_current') or not source.get('text'):
                    break
                rows.append(dict(role=source['role'], text=source['text'], time=stamp, position=i))
            if len(rows) != len(refs):
                continue
            data.update(_excerpts(rows))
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
                owners.setdefault(key, {})[node.get('event_id', node['id'])] = node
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


def select_overview(nodes, work_goals, *, by_goal=None):
    """Both clients use this projection. Only dated business evidence drives recency."""
    goals = {g['id']: g for g in work_goals}
    retired = {edge['to'] for n in nodes if n['state'] not in ('rejected', 'superseded')
               for edge in n['links'] if edge['relation'] in ('replaces', 'refutes')}
    live = [n for n in nodes if n['id'] not in retired and n['state'] not in ('rejected', 'superseded')
            and n.get('evidence') and n.get('business_level') != 'execution']
    candidates = []
    blocked = set()
    for n in live:
        gid = n.get('work_goal_id')
        if n['kind'] == 'issue' and n['state'] != 'done':
            blocked.add(gid)
        event = n.get('event')
        if event is None:  # v1 has no way to distinguish partial results from plans.
            if n['lane'] != 'main' or n['state'] != 'done' or n['kind'] not in (
                    'decision', 'change', 'milestone', 'evaluation', 'issue'):
                continue
            n = dict(n, last_progress_at=n['time'])
        elif (event == 'none' or n['kind'] in ('goal', 'phase', 'direction')
              or (n['business_level'] == 'support' and event != 'unblocked')
              or ((n['kind'] == 'artifact' or n['lane'] == 'artifact' or event == 'delivery')
                  and not (event == 'delivery' and goals.get(gid, {}).get('delivery')))):
            continue
        if n.get('last_progress_at'):
            candidates.append(n)

    def importance(n):
        return n.get('event') in ('verification', 'decision', 'resolution', 'capability') or (
            'event' not in n and n['kind'] in ('milestone', 'decision', 'evaluation'))

    latest = {}
    for n in sorted(candidates, key=lambda n: (-n['last_progress_at'], n['id'])):
        latest.setdefault((n.get('work_goal_id'), ''.join(n['title'].casefold().split())), n)
    recent = sorted(latest.values(), key=lambda n: (
        -date.fromtimestamp(n['last_progress_at']).toordinal(), -importance(n), -n['last_progress_at'], n['id']))

    if by_goal is not None:
        for n in latest.values():  # Already newest first, before the global three-item limit.
            if n.get('work_goal_id') in goals:
                by_goal.setdefault(n['work_goal_id'], []).append(n['id'])

    if not goals:
        focus = [n for n in live if n['lane'] == 'main' and n['state'] in ('active', 'pending')
                 and n['kind'] in ('change', 'evaluation', 'issue', 'decision')
                 and n.get('business_level', 'outcome') == 'outcome' and n.get('event') != 'none']
        return sorted(focus, key=lambda n: (-(n.get('last_progress_at') or n['time'] or 0), n['id'])), recent[:3]

    focus = [g for g in work_goals if g['status'] in ('active', 'pending')]
    # Relative to the project, so reopening an inactive project preserves its ordering.
    newest = max([0] + [g.get('explicit_at') or 0 for g in work_goals]
                 + [n['last_progress_at'] for n in candidates])
    cutoff = newest - 14 * 86400
    def priority(g):
        explicit, stamp = g.get('explicit_at'), g.get('last_progress_at')
        if explicit and explicit >= cutoff:
            tier = 0
        elif stamp and stamp >= cutoff:
            tier = 1
        elif g['status'] == 'pending' or g['id'] in blocked:
            tier = 2
        else:
            tier = 3
        return tier, -(stamp or 0), g['id']
    return sorted(focus, key=priority), recent[:3]


def _with_evidence(record, facts):
    # Put the selected original passage first without mutating shared L1 evidence.
    primary = record.get('primary_source')
    evidence = []
    for key in record['sources']:
        item = facts[key]['evidence']
        if primary and key == primary[0]:
            refs = list(item['references'])
            refs.insert(0, refs.pop(primary[1]))
            evidence.insert(0, dict(item, references=refs))
        else:
            evidence.append(item)
    return {k: v for k, v in record.items() if k not in ('sources', 'primary_source', 'transition_source')} | dict(evidence=evidence)


def _history(db, state, facts):
    """Replay published claims only. A version's publish date is never an event clock."""
    if not state['version'] or not set(state['processed']) <= facts.keys():
        return []
    events, previous = {}, {}

    def append(row, goals, is_goal=False):
        if not row['sources'] or not set(row['sources']) <= facts.keys():
            return
        old = previous.get(row['id'])
        previous[row['id']] = row
        if is_goal:
            status = row['status']
            if old and (old['status'], old['title']) == (status, row['title']):
                return
            label = {'paused':'暂停', 'abandoned':'放弃', 'done':'完成'}.get(status)
            if not label:
                if not old:
                    label = '新目标'
                elif old['status'] in ('paused', 'abandoned', 'done'):
                    label = '恢复'
                elif old['title'] != row['title']:
                    label = '范围调整'
                else:
                    return
            primary = row.get('transition_source')
            if not primary and not old and label == '新目标':
                primary = row.get('primary_source')
            if not primary or primary[0] not in facts:
                return
            evidence = facts[primary[0]]['evidence']
            ref = evidence['references'][primary[1]]
            valid, stamp = event_time(db, evidence['chat_id'], ref)
            if not valid or not stamp:
                return
            row = dict(row, kind='work_goal', work_goal_id=row['id'], event=label,
                       detail='' if label == '新目标' else row['detail'],
                       sources=[primary[0]], primary_source=primary, links=[])
        else:
            event = row.get('event')
            if row['kind'] in ('goal', 'phase', 'direction') or row.get('business_level') == 'execution':
                return
            if event == 'none' and row['state'] not in ('rejected', 'superseded'):
                return
            if row['kind'] == 'artifact' or row['lane'] == 'artifact' or event == 'delivery':
                if event != 'delivery' or not goals.get(row.get('work_goal_id'), {}).get('delivery'):
                    return
            if not event and row['lane'] != 'main':
                return
            stamp = row.get('last_progress_at', row['time'])
            if event == 'none':
                stamp = row.get('transition_at')
            if old and all(old.get(k) == row.get(k) for k in (
                    'title', 'detail', 'state', 'event', 'verification_status', 'work_goal_id')):
                return
        item = _with_evidence(row, facts)
        key = digest(encode([row['id'], stamp, row.get('event'), row.get('state'), row.get('verification_status')]))[:24]
        events[key] = dict(item, occurred_at=stamp, event_id=key)

    # A rollback names its parent explicitly. Skip discarded branches and stream
    # the retained snapshots one at a time rather than holding every version.
    parents = dict(db.execute(
        "SELECT version, json_extract(body, '$.parent_version') FROM progress_versions WHERE version<=?",
        (state['version'],)))
    retained = set()
    version = state['version']
    while version in parents and version not in retained:
        retained.add(version)
        version = parents[version] or version-1
    for version in sorted(retained):
        body = json.loads(db.execute('SELECT body FROM progress_versions WHERE version=?', (version,)).fetchone()[0])
        if 'schema_version' not in body:
            body = dict(nodes=body)
        goals = body.get('work_goals', {})
        for row in body.get('intermediate', []):
            append(row, goals, 'status' in row)
        for row in goals.values():
            append(row, goals, True)
        for row in body['nodes'].values():
            append(row, goals)
    rows = list(events.values())
    _attach_artifacts(db, [r for r in rows if r['kind'] != 'work_goal'])
    return rows


def view(store, *, include_requests=False):
    with snapshot(store):
        state = _state(store.db)
        facts = _facts(store, excerpts=False)
        changed = set(state['processed']) != facts.keys() or state['rebuild']
        status = 'failed' if state['error'] else 'pending' if changed else 'ready' if facts else 'empty'
        nodes = []
        work_goals = []
        # Derived text may depend on earlier context beyond its direct citations.
        # Invalidate the entire projection on destructive edits, not on append.
        if set(state['processed']) <= facts.keys():
            work_goals = [_with_evidence(g, facts) for g in state['work_goals'].values()]
            nodes = [_with_evidence(n, facts) for n in state['nodes'].values()]
        _attach_artifacts(store.db, nodes)
        nodes.sort(key=lambda n: n['time'] or 0, reverse=True)
        previous = _previous(store.db, state) if not changed else None
        by_goal = {}
        focus, recent = select_overview(nodes, work_goals, by_goal=by_goal)
        if include_requests:
            for g in work_goals:
                g['progress_ids'] = by_goal.get(g['id'], [])
        extra = dict(work_goals=work_goals, current_focus=focus, recent_progress=recent,
                     schema_version=state.get('schema_version', 1))
        if include_requests:
            extra['history'] = _history(store.db, state, facts)
            extra['project_key'] = digest(str(store.config['_path']))[:20]
        if include_requests and not changed:
            extra['uncited_requests'] = _uncited_requests(facts, state['nodes'] | state['work_goals'])
        return dict(**extra, state=status, version=state['version'], revision=state['revision'],
                    previous_version=previous[0] if previous else None,
                    goal=state['goal'], updated=state['updated'], nodes=nodes, error=state['error'],
                    chats=len({f['evidence']['chat_id'] for f in facts.values()}), model_calls=0)


def query(store, mode, node_id=None, offset=0, limit=12, max_bytes=8192):
    result = view(store)
    nodes = result.pop('nodes')
    result.pop('model_calls')
    work_goals = result.pop('work_goals')
    for field in ('current_focus', 'recent_progress'):
        selected = result.pop(field)
        if mode == 'overview':
            keys = ('id', 'title', 'status', 'state', 'verification_status', 'last_progress_at',
                    'work_goal_id', 'business_level', 'event', 'detail')
            result[field] = [{k: n[k] for k in keys if k in n} for n in selected[:3]]
    if mode == 'evidence':
        node = next((n for n in nodes + work_goals if n['id'] == node_id), None)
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
            if not previous or not set(state['processed']) <= _facts(store, excerpts=False).keys():
                raise ValueError('progress_rollback_unavailable')
            body = json.loads(previous['body'])
            if 'schema_version' not in body:
                body = dict(nodes=body, work_goals={}, schema_version=1)
            body.pop('intermediate', None)
            body.pop('parent_version', None)
            state.update(**body, version=state['version']+1, updated=time.time())
            store.db.execute('INSERT INTO progress_versions VALUES(?,?)',
                             (state['version'], encode(dict(body, parent_version=previous['version']))))
        elif action == 'rebuild':
            state['rebuild'] = True
        elif action != 'retry':
            raise ValueError('unknown_progress_action')
        if action != 'retry':
            state.pop('draft', None)
        state.update(retry=0, failures=0, error='', user_requested=action!='rollback')
        _save(store.db, state)
        return {'revision': state['revision'], 'model_calls': 0}


def due(config):
    if not config.get('hook', {}).get('enabled') or (Path(config['_path']).parent / 'disabled').exists():
        return False
    with Store(config, read_only=True) as store, snapshot(store):
        state = _state(store.db)
        if state['retry'] > time.time() or (not state['rebuild'] and state['signal'] == _signal(store.db)):
            return False
        from .chat_settings import enabled
        return state.get('user_requested', False) or any(
            enabled(config, row[0]) for row in store.db.execute('SELECT chat_id FROM narrative_heads'))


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
        work_goals = {} if reset else dict(state['work_goals'])
        incoming = sorted((f for k, f in facts.items() if reset or k not in processed),
                          key=lambda f: (f['input']['time'] or 0, f['key']))
        intermediate = []
        draft = state.pop('draft', None)
        if draft and draft['signal'] == signal and 'work_goals' in draft:
            work_goals = draft['work_goals']
            intermediate = draft.get('intermediate', [])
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
                before_goals = dict(work_goals)
                batch = incoming[position:position+batch_size]
                try:
                    progress_model.apply(candidate, batch, state['goal'], complete, facts=facts, work_goals=work_goals)
                except ValueError as exc:
                    # A model can compress a dense chunk into more than the bounded
                    # 16-row output. Halving preserves every fact and lets later
                    # chunks continue instead of failing the whole rebuild.
                    if str(exc) != 'invalid_progress_changes' or len(batch) == 1:
                        raise
                    batch_size = len(batch) // 2
                    continue
                count += len(batch)
                position += len(batch)
                if position < len(incoming):
                    intermediate.extend(n for k, n in candidate.items() if n != nodes.get(k))
                    intermediate.extend(g for k, g in work_goals.items() if g != before_goals.get(k))
                    state['draft'] = dict(signal=signal, count=count, nodes=candidate, work_goals=dict(work_goals),
                                          intermediate=list(intermediate))
                    with Store(config) as store, store._transaction():
                        if _signal(store.db) != signal or _state(store.db)['revision'] != state['revision']:
                            return 'stale'
                        _save(store.db, state)
                nodes = candidate
        except Exception as exc:
            state['failures'] += 1
            state.update(error=f'{type(exc).__name__}:{exc}', retry=time.time() + min(3600, 30 * 2 ** min(7, state['failures'])))
        else:
            state.pop('draft', None)
            state.pop('user_requested', None)
            state['schema_version'] = 2
            if nodes != state['nodes'] or work_goals != state['work_goals']:
                state.update(nodes=nodes, work_goals=work_goals, version=state['version'] + 1, updated=time.time())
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
                db.execute('INSERT OR IGNORE INTO progress_versions VALUES(?,?)', (state['version'], encode(dict(
                    schema_version=2, nodes=nodes, work_goals=work_goals, intermediate=intermediate))))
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
