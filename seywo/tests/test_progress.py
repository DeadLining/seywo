import pytest

from test_project_work_history import project, DONE, REVIEW
from test_compact_boundaries import configured, native_turn, write_source, message
from seywo import progress, maintain, watcher
from seywo.store import Store
from seywo.retrieval import Retrieval


def model(payload):
    retain_sources = list(range(payload['prior'][0]['source_count'])) if payload['prior'] else []
    retain_links = list(range(payload['prior'][0]['link_count'])) if payload['prior'] else []
    return {'changes': [dict(target=0 if payload['prior'] else None,
        kind='decision', lane='main', title='保留基线', detail='误报减少，但漏判增加',
        state='active', sources=list(range(len(payload['incoming']))), retain_sources=retain_sources,
        retain_links=retain_links, links=[])]}


def test_project_rebuild_append_idempotent_and_delete(project):
    store = project.store
    project.change('A', DONE, 10)
    assert progress.view(store)['state'] == 'pending'
    progress.update(store.config, model)
    first = progress.view(store)
    assert first['version'] == 1
    project.change('B', REVIEW, 11)
    def incremental(payload):
        assert len(payload['incoming']) == 1
        return model(payload)
    progress.update(store.config, incremental)
    progress.update(store.config, lambda _: pytest.fail('duplicate request'))
    with Store(store.config, read_only=True) as reader:
        result = progress.view(reader)
        assert result['version'] == 2
        assert result['nodes'][0]['id'] == first['nodes'][0]['id']
        assert {e['chat_id'] for e in result['nodes'][0]['evidence']} == {'A', 'B'}
    store._delete_chats(['B'])
    assert not progress.view(store)['nodes']
    progress.update(store.config, model)
    assert len(progress.view(store)['nodes'][0]['evidence']) == 1


def test_reject_bad_sources_and_stale_writes(project):
    store = project.store
    project.change('A', DONE, 10)
    def stale(payload):
        project.change('B', REVIEW, 11)
        return model(payload)
    progress.update(store.config, stale)
    assert not progress.view(store)['nodes']
    progress.update(store.config, model)
    project.change('C', DONE, 12)
    def bad(payload):
        out = model(payload)
        out['changes'][0]['sources'] = [99]
        return out
    progress.update(store.config, bad)
    result = progress.view(store)
    assert result['state'] == 'failed' and result['version'] == 1
    assert result['nodes'][0]['title'] == '保留基线'
    progress.update(store.config, lambda _: {'changes': []})
    assert progress.view(store)['version'] == 1
    assert progress.view(store)['state'] == 'ready'


def test_idle_tail_requires_terminal_and_does_not_replay(tmp_path, monkeypatch):
    config, transport = configured(tmp_path, monkeypatch)
    rows = native_turn(tmp_path)
    path = write_source(tmp_path, rows)
    assert not watcher.capture_idle(config, 'live-chat', path)
    rows += [message('完成核验', 'assistant'),
             {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}}]
    path = write_source(tmp_path, rows)
    assert watcher.capture_idle(config, 'live-chat', path)
    assert maintain.run_chat(config, 'live-chat')['calls'] == 1
    assert not watcher.capture_idle(config, 'live-chat', path)
    assert len(transport.payloads) == 1


def test_draft_survives_restart_and_never_publishes_a_prefix(project):
    store = project.store
    for i in range(17):
        project.change('A', f'第{i}轮评测', i + 1)
    outgoing = 0
    calls = []
    def flaky(payload):
        calls.append(len(payload['incoming']))
        if len(calls) == 2:
            raise TimeoutError()
        return model(payload)
    assert progress.update(store.config, flaky) == 'failed'
    assert progress.view(store)['nodes'] == []
    assert progress.update(store.config, flaky) == 'ready'
    assert calls == [16, 1, 1]
    assert len(progress.view(store)['nodes'][0]['evidence']) == 17


def test_goal_lock_rollback_and_evidence(project):
    store = project.store
    project.change('A', DONE, 10)
    progress.edit(store, 0, 'lock', '识别散打视频')
    with pytest.raises(ValueError, match='conflict'):
        progress.edit(store, 0, 'unlock')
    def synth(payload):
        assert payload['locked_goal'] == '识别散打视频'
        assert payload['goal_context'] == {}
        out = model(payload)
        if payload['prior']:
            out['changes'][0]['title'] = '继续对照'
        return out
    progress.update(store.config, synth)
    project.change('B', REVIEW, 11)
    progress.update(store.config, synth)
    now = progress.query(store, 'decisions')
    assert now['results'][0]['title'] == '继续对照'
    assert now['previous_version'] == 1
    evidence = progress.query(store, 'evidence', now['results'][0]['id'])
    for ref in evidence['results']:
        ref.pop('object_id')
        assert Retrieval(store).read_source(**ref)['source_current']
    progress.edit(store, now['revision'], 'rollback')
    assert progress.view(store)['nodes'][0]['title'] == '保留基线'
    assert progress.view(store)['version'] == 3
    project.change('B', '更新评测', 12, target=0)
    assert not progress.view(store)['nodes']
    with pytest.raises(ValueError, match='unavailable'):
        progress.edit(store, progress.view(store)['revision'], 'rollback')


def test_worker_transport_and_usage(project, monkeypatch):
    from seywo import token_usage
    store = project.store
    project.change('A', DONE, 10)
    class Provider:
        def complete_progress(self, payload):
            return {'output':model(payload), 'finish':'complete', 'usage':{'input_tokens':10,'output_tokens':20}}
    monkeypatch.setattr(progress, '_provider', lambda _: Provider())
    assert progress.update(store.config) == 'ready'
    assert token_usage.totals(store.db, 'A')['project']['total'] == 30
    assert token_usage.totals(store.db, 'A')['chat']['total'] == 0


def test_progress_worker_lifts_none_to_low_without_changing_compaction(project, monkeypatch):
    from seywo import codex_transport, progress as progress_module, settings
    from seywo.codex_transport import CodexTransport

    monkeypatch.setenv('CODEX_HOME', str(project.store.config['_path'].replace('.seywo/config.json', 'codex-home')))
    settings.use_codex(model='deepseek-v4.1-flash', reasoning_effort='none')
    calls = []
    original = CodexTransport._execute
    monkeypatch.setattr(CodexTransport, '_execute', lambda *args, **kwargs: (
        calls.append(kwargs) or original(*args, **kwargs)))
    monkeypatch.setattr(codex_transport, 'list_models', lambda **kw: {'models': [
        {'model': 'deepseek-v4.1-flash', 'reasoning_efforts': ['low', 'high'],
         'default_reasoning_effort': 'low'}], 'error': None})
    provider = progress_module._provider(project.store.config)
    provider.probe()
    assert provider.reasoning_effort == 'low'


def test_target_can_evolve_kind_without_changing_identity(project):
    store = project.store
    project.change('A', DONE, 10)
    assert progress.update(store.config, model) == 'ready'
    first = progress.view(store)['nodes'][0]
    project.change('A', REVIEW, 11)
    def evolve(payload):
        out = model(payload)
        out['changes'][0]['kind'] = 'change'
        out['changes'][0]['title'] = '基线继续修正'
        return out
    assert progress.update(store.config, evolve) == 'ready'
    now = progress.view(store)['nodes'][0]
    assert now['id'] == first['id']
    assert now['kind'] == 'change'
    assert len(now['evidence']) == 2


def test_old_sources_and_links_require_explicit_retention(project):
    store = project.store
    project.change('A', DONE, 10)
    def pair(payload):
        return {'changes': [
            dict(target=None, kind='decision', lane='main', title='保留基线',
                 detail='误报减少，但漏判增加', state='active', sources=[0],
                 retain_sources=[], retain_links=[], links=[{'prior': None, 'batch': 1, 'relation': 'documents'}]),
            dict(target=None, kind='artifact', lane='artifact', title='证据包',
                 detail='独立证据', state='done', sources=[0], retain_sources=[], retain_links=[], links=[]),
        ]}
    assert progress.update(store.config, pair) == 'ready'
    nodes = progress.view(store)['nodes']
    baseline = next(n for n in nodes if n['kind'] == 'decision')
    artifact = next(n for n in nodes if n['kind'] == 'artifact')
    assert len(baseline['evidence']) == 1
    assert baseline['links'] == [{'relation': 'documents', 'to': artifact['id']}]

    project.change('B', REVIEW, 11)
    def replace(payload):
        return {'changes': [dict(target=0, kind='decision', lane='main', title='保留基线',
                 detail='误报减少，但漏判增加', state='active', sources=[0],
                 retain_sources=[], retain_links=[], links=[])]}
    assert progress.update(store.config, replace) == 'ready'
    baseline = next(n for n in progress.view(store)['nodes'] if n['id'] == baseline['id'])
    assert len(baseline['evidence']) == 1
    assert baseline['links'] == []

    project.change('C', DONE, 12)
    def keep_sources(payload):
        out = replace(payload)
        out['changes'][0]['retain_sources'] = [0]
        return out
    assert progress.update(store.config, keep_sources) == 'ready'
    baseline = next(n for n in progress.view(store)['nodes'] if n['id'] == baseline['id'])
    assert len(baseline['evidence']) == 2

    project.change('D', DONE, 13)
    def relink(payload):
        return {'changes': [
            dict(target=0, kind='decision', lane='main', title='保留基线',
                 detail='误报减少，但漏判增加', state='active', sources=[0],
                 retain_sources=[0], retain_links=[], links=[{'prior': None, 'batch': 1, 'relation': 'documents'}]),
            dict(target=None, kind='artifact', lane='artifact', title='证据包二',
                 detail='更新后的独立证据', state='done', sources=[0],
                 retain_sources=[], retain_links=[], links=[]),
        ]}
    assert progress.update(store.config, relink) == 'ready'
    nodes = progress.view(store)['nodes']
    baseline = next(n for n in nodes if n['id'] == baseline['id'])
    artifact2 = next(n for n in nodes if n['title'] == '证据包二')
    assert baseline['links'] == [{'relation': 'documents', 'to': artifact2['id']}]

    project.change('E', DONE, 14)
    def keep_link(payload):
        return {'changes': [dict(target=0, kind='decision', lane='main', title='保留基线',
                 detail='误报减少，但漏判增加', state='active', sources=[0],
                 retain_sources=[0], retain_links=[0], links=[])]}
    assert progress.update(store.config, keep_link) == 'ready'
    baseline = next(n for n in progress.view(store)['nodes'] if n['id'] == baseline['id'])
    assert baseline['links'] == [{'relation': 'documents', 'to': artifact2['id']}]


def test_invalid_retention_index_is_rejected(project):
    store = project.store
    project.change('A', DONE, 10)
    assert progress.update(store.config, model) == 'ready'
    project.change('B', REVIEW, 11)
    def invalid(payload):
        out = model(payload)
        out['changes'][0]['retain_sources'] = [99]
        return out
    assert progress.update(store.config, invalid) == 'failed'
    assert progress.view(store)['nodes'][0]['title'] == '保留基线'


def test_same_batch_links_use_row_indexes(project):
    store = project.store
    project.change('A', DONE, 10)
    def linked(payload):
        out = model(payload)
        out['changes'].extend([
            dict(target=None, kind='phase', lane='main', title='阶段二', detail='下一阶段',
                 state='active', sources=[0], retain_sources=[], retain_links=[], links=[{'prior': None, 'batch': 0, 'relation': 'belongs'}]),
            dict(target=None, kind='change', lane='main', title='当前改动', detail='直接验证',
                 state='done', sources=[0], retain_sources=[], retain_links=[], links=[{'prior': None, 'batch': 1, 'relation': 'verifies'}]),
        ])
        return out
    assert progress.update(store.config, linked) == 'ready'
    result = progress.view(store)
    assert len(result['nodes']) == 3
    assert any(edge['relation'] == 'verifies' for n in result['nodes'] for edge in n['links'])


def test_invalid_link_cannot_be_published(project):
    project.change('A', DONE, 10)
    def malformed(payload):
        result = model(payload)
        result['changes'][0]['links'] = [{'prior':-1,'batch':None,'relation':'verifies'}]
        return result
    assert progress.update(project.store.config, malformed) == 'failed'
    assert not progress.view(project.store)['nodes']


def test_self_link_cannot_be_published(project):
    project.change('A', DONE, 10)
    def self_link(payload):
        result = model(payload)
        result['changes'][0]['links'] = [{'prior':None,'batch':0,'relation':'solves'}]
        return result
    assert progress.update(project.store.config, self_link) == 'failed'
    assert progress.view(project.store)['nodes'] == []


def test_link_must_choose_exactly_one_scope(project):
    project.change('A', DONE, 10)
    def ambiguous(payload):
        result = model(payload)
        result['changes'][0]['links'] = [{'prior':0,'batch':0,'relation':'solves'}]
        return result
    assert progress.update(project.store.config, ambiguous) == 'failed'
    assert progress.view(project.store)['nodes'] == []


def test_invalid_model_batch_is_retried_before_publish(project):
    project.change('A', DONE, 10)
    calls = []
    def retry(payload):
        calls.append(len(payload['incoming']))
        if len(calls) == 1:
            return {'changes': 'not-a-list'}
        return model(payload)
    assert progress.update(project.store.config, retry) == 'ready'
    assert calls == [1, 1]
    assert len(progress.view(project.store)['nodes']) == 1


def test_oversized_model_output_splits_dense_batch(project, monkeypatch):
    import seywo.progress_model as progress_model
    def no_retry(nodes, batch, goal, complete, *, attempts=3):
        return progress_model._apply(nodes, [], batch, complete({'incoming': batch}))
    real_apply = progress_model.apply
    monkeypatch.setattr(progress_model, 'apply', lambda nodes, batch, goal, complete, **kw: real_apply(nodes, batch, goal, complete, **kw, attempts=1))
    store = project.store
    for i in range(17):
        project.change('A', f'第{i}轮评测', i + 1)
    outgoing = 0
    calls = []
    def dense(payload):
        nonlocal outgoing
        assert outgoing < 4
        size = len(payload['incoming'])
        calls.append(size)
        rows = [dict(target=None, kind='evaluation', lane='main', state='done',
                     title=f'评测 {payload["incoming"][i]["title"]}',
                     detail=payload['incoming'][i]['title'], sources=[i], retain_sources=[], retain_links=[], links=[])
                for i in range(size)]
        if size == 16:
            outgoing += 1
            rows.append(dict(rows[-1]))
        return {'changes': rows}
    assert progress.update(store.config, dense) == 'ready'
    assert calls == [16, 8, 8, 1]
    assert len(progress.view(store)['nodes']) == 17


def test_goal_context_bounds_intent_and_history():
    def intent(i, **overrides):
        row = dict(type='goal', title=str(i), status='active', attribution='user_statement',
                   time=i, scope='chat', chat=str(i % 3), excerpt='private')
        return dict(input={**row, **overrides})
    facts = {i: intent(i) for i in range(40)}
    facts.update(manual=intent(40, attribution='manual', scope='project'),
                 retired=intent(41, status='superseded'), guess=intent(42, attribution='assistant'))
    nodes = {i: dict(id=str(i), time=i, kind='phase', state='done', title=str(i)) for i in range(10)}
    context = progress.progress_model.goal_context(facts, nodes)
    assert context['intent'][0] == dict(scope='project', title='40')
    assert len(context['intent']) == 24
    assert all(set(row) == {'scope', 'title'} for row in context['intent'])
    assert {r['title'] for r in context['intent']} & {'0', '39', '41', '42'} == {'0', '39'}
    assert [r['title'] for r in context['history']] == ['0', '4', '9']


def test_goal_context_is_background_only(project):
    store = project.store
    project.change('A', DONE, 10)
    assert progress.update(store.config, model) == 'ready'
    project.change('B', REVIEW, 11)
    requests = []
    def append(payload):
        requests.append(payload)
        return model(payload)
    assert progress.update(store.config, append) == 'ready'
    assert len(requests) == 1
    assert len(requests[0]['incoming']) == 1
    assert requests[0]['goal_context']['history'] == [
        dict(kind='decision', state='active', title='保留基线')]


def test_goal_replay_uses_prior_evidence_indices():
    old = dict(kind='goal', title='长期目标', detail='说明', id='g', lane='main',
               time=1, state='active', links=[], sources=['first', 'second'])
    batch = [dict(key='second', input=dict(excerpt='证据'))]
    def replay(payload):
        assert payload['prior'][0]['sources'] == [dict(index=1, excerpt='证据')]
        return {'changes': []}
    progress.progress_model.apply({'g': old}, batch, '', replay)


def test_files_require_visible_matching_chat_event_and_snapshot(project):
    from seywo import artifacts
    store = project.store
    project.change('A', DONE, 10)
    progress.update(store.config, model)
    ref = progress.view(store)['nodes'][0]['evidence'][0]['references'][0]
    artifacts.save(store.db, 'A', [(0, 'dir/demo.txt', ref['event_id'], ref['snapshot_id']),
                                   (0, 'other.txt', ref['event_id'], 'stale')], {0, 1})
    file, = progress.view(store)['nodes'][0]['files']
    assert file == dict(chat_id='A', id=artifacts._id('dir/demo.txt'), name='demo.txt')
    store.db.execute('INSERT INTO artifact_hidden VALUES(?)', (file['id'],))
    assert 'files' not in progress.view(store)['nodes'][0]


def test_reject_duplicate_goal_and_respect_lock(project):
    project.change('A', DONE, 10)
    def duplicate(payload):
        out = model(payload)
        node = out['changes'][0]
        node.update(kind='goal', title='交付识别工具')
        out['changes'].append(dict(node, title='交付分析平台'))
        return out
    store = project.store
    assert progress.update(store.config, duplicate) == 'failed'
    assert not progress.view(store)['nodes']
    progress.edit(store, progress.view(store)['revision'], 'lock', '交付识别工具')
    assert progress.update(store.config, duplicate) == 'failed'
    assert 'locked_goal' in progress.view(store)['error']


def test_old_issue_is_available_for_reopen_and_retains_evidence():
    old = dict(kind='issue', title='压缩漏收', detail='已修复', id='old', lane='main',
               time=1, state='done', links=[], sources=['first'])
    nodes = {str(i): dict(old, id=str(i), title=f'测试{i}', time=10+i) for i in range(60)}
    nodes['old'] = old
    batch = [dict(key='new', input=dict(title='压缩漏收复发', time=100))]
    def reopen(payload):
        assert len(payload['prior']) == 48
        assert payload['prior'][0]['title'] == old['title']
        result = model(payload)
        result['changes'][0].update(kind='issue', title=old['title'], detail='复发')
        return result
    progress.progress_model.apply(nodes, batch, '', reopen)
    assert len(nodes) == 61
    assert nodes['old']['state'] == 'active'
    assert nodes['old']['sources'] == ['first', 'new']


def test_uncited_open_requests_are_not_project_tasks():
    def fact(title, **overrides):
        row = dict(type='goal', status='open', attribution='user_statement', time=1)
        return dict(input={**row, **overrides}, evidence=dict(title=title))
    facts = {'a': fact('已引用'), 'b': fact('待核对'), 'c': fact('已归档', status='resolved'),
             'd': fact('建议', attribution='assistant'), 'e': fact('问题', type='question')}
    assert progress._uncited_requests(facts, {'n': dict(sources=['a'])}) == [dict(title='待核对')]
