"""Replay the award matching example through real JSONL, snapshots and project versions."""
import json

import pytest

from test_project_work_history import project as project, stamp, epoch
from seywo import progress, progress_model
from seywo.retrieval import Retrieval
from seywo.compact_pipeline import apply_compact
from seywo.narrative import Narrative
from seywo.store import encode
from seywo.understanding import Understanding

TITLE = '优化奖项匹配 Skill'


def replay(project):
    messages = [('user', '我们现在要优化奖项匹配 Skill'), ('user', '确认先筛选候选奖项，再按需读取画像'),
                ('assistant', '日志显示主模型调用占可见耗时的大部分'), ('assistant', '已生成新版.zip')]
    path = project.root / 'A.jsonl'
    rows = [dict(type='session_meta', payload=dict(id='A', cwd=str(project.root)))]
    for day, (role, value) in enumerate(messages, 1):
        rows.append(dict(timestamp=stamp(day), type='response_item', payload=dict(
            type='message', role=role, content=[dict(type='input_text' if role=='user' else 'output_text', text=value)])))
    path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    project.store.import_source(path, 'A', 0)
    refs = [dict(row, start=0, end=len(row['safe_text'])) for row in project.store.db.execute(
        "SELECT event_id,snapshot_id,safe_text,role FROM current_sources WHERE kind='message' ORDER BY record_no")]
    assert len(refs) == 4
    narrative = Narrative(project.store)
    change = dict(operation='new', turn_indexes=[0], title='新版.zip', attribution='inference',
                  type='action', open=True, target_index=None, merge_indexes=[])
    output = dict(changes=[change], segments=[dict(action='continue', title='推荐', anchor_index=None,
                  turn_indexes=[0])], current=dict(goal_index=None, priority_indexes=[]))
    doc, _, _ = apply_compact(narrative._body('A', 0), output, [dict(turn_id='task', sources=refs)], [], 'task')
    with project.store.db:
        narrative._write('A', 1, 0, doc, encode(Understanding(project.store)._heads('A')),
                         task_id='task', origin='compact')


def goal(**kw):
    return dict(dict(target=None, title=TITLE, status='active', sources=[0], explicit=True, delivery=False,
                     detail='预筛选方案已确定，实施情况及实际效果待验证。'), **kw)


def change(**kw):
    return dict(dict(target=None, kind='decision', state='done', title='确定候选奖项预筛选方案',
                     lane='main', detail='按需读取画像', sources=[0], retain_sources=[], retain_links=[],
                     links=[], work_goal_prior=None, work_goal_batch=0, business_level='outcome',
                     verification_status='pending', progress_ref=1, event='decision'), **kw)


@pytest.mark.parametrize('locked', ['', '建设学生服务平台'])
def test_award_replay(project, locked):
    replay(project)
    store = project.store
    if locked:
        progress.edit(store, 0, 'lock', locked)

    def synth(payload):
        assert payload['locked_goal'] == locked
        row = payload['incoming'][0]
        assert TITLE in row['user_intent'][0]['text']
        assert '确认' in row['user_feedback'][0]['text']
        assert '.zip' in row['execution_result'][-1]['text']
        return dict(work_goals=[goal()], changes=[change(), change(
            kind='issue', title='定位推荐耗时', state='active', event='finding', progress_ref=2)])

    assert progress.update(store.config, synth) == 'ready'
    data = progress.view(store)
    assert data['goal'] == locked
    assert [g['title'] for g in data['current_focus']] == [TITLE]
    assert [n['title'] for n in data['recent_progress']] == ['定位推荐耗时', '确定候选奖项预筛选方案']
    assert data['current_focus'][0]['last_progress_at'] == epoch(3)
    panel = progress.view(store, include_requests=True)
    assert panel['current_focus'][0]['progress_ids'] == [n['id'] for n in data['recent_progress']]
    assert panel['project_key']
    overview = progress.query(store, 'overview')
    assert overview['current_focus'][0]['title'] == TITLE
    gid = overview['current_focus'][0]['id']
    ref = progress.query(store, 'evidence', gid)['results'][0]
    ref.pop('object_id')
    assert TITLE in Retrieval(store).read_source(**ref)['text']
    progress.edit(store, data['revision'], 'rebuild')
    assert progress.update(store.config, lambda _: dict(work_goals=[goal()], changes=[change(progress_ref=99)])) == 'failed'
    assert progress.view(store)['current_focus'] == data['current_focus']
    assert progress.view(store)['goal'] == locked
    assert progress.update(store.config, synth) == 'ready'


def apply_batch(nodes, goals, day, message, *, user=False, updates=(), changes=(), inspect=None):
    row = dict(role='user' if user else 'assistant', text=message, time=epoch(day))
    data = dict(title=message, time=epoch(day), **progress._excerpts([row]))
    fact = dict(key=str(day), input=data)
    def model(payload):
        if inspect:
            inspect(payload)
        return dict(work_goals=list(updates), changes=list(changes))
    progress_model.apply(nodes, [fact], '项目总目标', model, work_goals=goals, attempts=1)


def overview(nodes, goals):
    return progress.select_overview([dict(n, evidence=[{}]) for n in nodes.values()], list(goals.values()))


@pytest.mark.parametrize('name,operation', [(TITLE, '打包 zip'), ('调整海报设计方向', '导出效果图')])
def test_repeat_exports_and_goal_reuse(name, operation):
    nodes, goals = {}, {}
    apply_batch(nodes, goals, 1, name, user=True, updates=[goal(title=name)],
                changes=[change(progress_ref=0, title='确定方案')])
    gid, = goals
    for i in range(2, 7):
        apply_batch(nodes, goals, i, operation, changes=[change(
            kind='artifact', lane='artifact', title=operation+str(i), event='none', progress_ref=None,
            business_level='execution', verification_status='not_required', work_goal_prior=0, work_goal_batch=None)])
    focus, recent = overview(nodes, goals)
    assert len(nodes) == 6 and len(recent) == len(focus) == 1
    assert focus[0]['last_progress_at'] == recent[0]['last_progress_at'] == epoch(1)
    def check(payload):
        assert payload['existing_work_goals'][0]['title'] == name
        assert payload['goal_context'] == {}
    apply_batch(nodes, goals, 7, '继续'+name, user=True, updates=[goal(title=name)], inspect=check)
    assert list(goals) == [gid]
    assert goals[gid]['sources'] == ['1', '7']


def test_parallel_pause_resume_and_abandon():
    nodes, goals = {}, {}
    apply_batch(nodes, goals, 1, TITLE, user=True, updates=[goal()])
    apply_batch(nodes, goals, 2, '扩展学生档案', user=True, updates=[goal(title='扩展学生档案')])
    assert len(overview(nodes, goals)[0]) == 2
    for day, status in enumerate(['paused', 'active', 'abandoned'], 3):
        apply_batch(nodes, goals, day, TITLE, user=True, updates=[goal(target=0, status=status, explicit=False)])
        assert {g['title'] for g in overview(nodes, goals)[0]} == (
            {TITLE, '扩展学生档案'} if status == 'active' else {'扩展学生档案'})


def test_delivery_requires_explicit_goal():
    nodes, goals = {}, {}
    name = '向客户交付安装包'
    apply_batch(nodes, goals, 1, name, user=True, updates=[goal(title=name, delivery=True)])
    package = change(kind='artifact', lane='artifact', title='安装包已生成，待发送', event='delivery',
                     work_goal_prior=0, work_goal_batch=None, progress_ref=0)
    apply_batch(nodes, goals, 2, '已打包', changes=[package])
    focus, recent = overview(nodes, goals)
    assert focus[0]['status'] == 'active'
    assert recent[0]['title'] == package['title']
    with pytest.raises(ValueError, match='invalid_progress_event'):
        apply_batch(nodes, goals, 3, '已打包', changes=[dict(package, work_goal_prior=None)])


def test_verification_failure_cannot_complete_and_pass_retires_focus():
    nodes, goals = {}, {}
    apply_batch(nodes, goals, 1, TITLE, user=True, updates=[goal()])
    pending = goal(target=0, status='pending', explicit=False)
    implementation = change(title='调整推荐逻辑', kind='change', event='implementation', progress_ref=0)
    apply_batch(nodes, goals, 2, '改完代码', updates=[pending], changes=[implementation])
    assert overview(nodes, goals)[0][0]['status'] == 'pending'
    test = change(title='匹配效果仍未达标', kind='evaluation', event='verification',
                  verification_status='failed', progress_ref=0)
    done = dict(pending, status='done')
    with pytest.raises(ValueError, match='invalid_progress_completion'):
        apply_batch(nodes, goals, 3, '测试失败', updates=[done], changes=[test])
    apply_batch(nodes, goals, 3, '测试失败', updates=[pending], changes=[test])
    assert overview(nodes, goals)[1][0]['verification_status'] == 'failed'
    apply_batch(nodes, goals, 4, '复测通过', updates=[done], changes=[
        dict(test, target=0, title='匹配复测通过', verification_status='passed', retain_sources=[0])])
    focus, recent = overview(nodes, goals)
    assert not focus and recent[0]['sources'] == ['3','4']
    assert next(iter(goals.values()))['completed_at'] == epoch(4)


def test_reject_unsupported_goals_and_invalid_associations():
    nodes, goals = {}, {}
    with pytest.raises(ValueError, match='invalid_progress_user_source'):
        apply_batch(nodes, goals, 1, '已生成压缩包', updates=[goal(explicit=False)])
    with pytest.raises(ValueError, match='invalid_progress_reference'):
        apply_batch(nodes, goals, 2, TITLE, user=True, updates=[goal()], changes=[change(work_goal_batch=1)])
    assert not nodes and not goals
    apply_batch(nodes, goals, 3, TITLE, user=True, updates=[goal()])
    with pytest.raises(ValueError, match='invalid_progress_completion'):
        apply_batch(nodes, goals, 4, '已完成', updates=[goal(target=0, explicit=False, status='done')])


def test_same_day_importance_latest_and_retired_results():
    base = dict(lane='main', kind='issue', state='active', evidence=[{}], links=[],
                business_level='outcome', event='finding', time=epoch(5))
    def item(key, seconds, **kw):
        return dict(dict(base, id=key, title=key, last_progress_at=epoch(1)+seconds), **kw)
    rows = [item('old', 400), item('method', 10, event='decision', kind='decision',
            title='调整分析方法', verification_status='pending', links=[dict(to='old', relation='refutes')]),
            item('later', 200), item('duplicate', 100, title='later'), item('day2', 86400),
            item('plan', 86401, kind='direction'), item('invalid', 86402, state='rejected')]
    _, recent = progress.select_overview(rows, [])
    assert [r['id'] for r in recent] == ['day2', 'method', 'later']
    assert recent[1]['verification_status'] == 'pending'


def test_legacy_excludes_files_and_preserves_mainline_fallback():
    node = dict(lane='main', time=epoch(2), evidence=[{}], links=[], kind='change', state='active', id='a', title='推进')
    focus, recent = progress.select_overview([node, dict(node, kind='artifact', state='done', id='z')], [])
    assert focus == [node] and recent == []
    assert progress.select_overview([dict(node, evidence=[])], []) == ([], [])


def test_v1_read_without_reprocessing_and_rollback(project):
    from test_progress import model
    replay(project)
    store = project.store
    assert progress.update(store.config, model) == 'ready'
    with store.db:
        state = progress._state(store.db)
        state.pop('schema_version')
        state.pop('work_goals')
        progress._save(store.db, state)
        store.db.execute('UPDATE progress_versions SET body=?', (encode(state['nodes']),))
    assert progress.update(store.config, lambda _: pytest.fail('unexpected rebuild')) == 'idle'
    old = progress.view(store)
    assert old['schema_version'] == 1 and old['current_focus'][0]['title'] == '保留基线'
    progress.edit(store, old['revision'], 'rebuild')
    assert progress.update(store.config, lambda _: dict(work_goals=[goal()], changes=[change()])) == 'ready'
    current = progress.view(store)
    assert current['schema_version'] == 2
    node = current['recent_progress'][0]
    ref = progress.query(store, 'evidence', node['id'])['results'][0]
    ref.pop('object_id')
    assert '确认' in Retrieval(store).read_source(**ref)['text']
    progress.edit(store, current['revision'], 'rollback')
    assert progress.view(store)['nodes'] == old['nodes']
    assert progress.view(store)['work_goals'] == []


def test_repeated_result_does_not_refresh_and_retraction_keeps_goal():
    nodes, goals = {}, {}
    apply_batch(nodes, goals, 1, TITLE, user=True, updates=[goal()], changes=[change(progress_ref=0)])
    repeated = change(target=0, progress_ref=0, work_goal_batch=None, work_goal_prior=0)
    apply_batch(nodes, goals, 2, '复述原决定', changes=[repeated])
    focus, recent = overview(nodes, goals)
    assert focus[0]['last_progress_at'] == recent[0]['last_progress_at'] == epoch(1)
    assert recent[0]['sources'] == ['1', '2']
    apply_batch(nodes, goals, 3, '否定原方案', user=True, changes=[dict(
        repeated, state='rejected', event='none', progress_ref=None, retain_sources=[0,1])])
    focus, recent = overview(nodes, goals)
    assert focus[0]['title'] == TITLE and not recent
    assert next(iter(nodes.values()))['sources'] == ['1', '2', '3']


def test_explicit_then_recent_then_blocked_with_stable_ties():
    def work(key, day, **kw):
        return dict(dict(id=key, status='active', last_progress_at=epoch(day)), **kw)
    goals = [work('b', 20), work('a', 20), work('c', 1, explicit_at=epoch(19)),
             work('d', 2, status='pending'), work('e', 3), work('f', 21, status='paused')]
    assert [n['id'] for n in progress.select_overview([], goals)[0]] == list('cabde')


def test_goal_records_before_global_limit():
    goals = [dict(id=k, status='active') for k in ('a', 'b')]
    nodes = [dict(id=str(i), title=str(i), evidence=[{}], links=[], work_goal_id='a' if i<3 else 'b',
                  kind='change', lane='main', business_level='outcome', event='capability',
                  state='active', last_progress_at=epoch(i)) for i in range(1, 7)]
    by_goal = {}
    _, recent = progress.select_overview(nodes, goals, by_goal=by_goal)
    assert [n['id'] for n in recent] == ['6', '5', '4']
    assert by_goal == {'a': ['2', '1'], 'b': ['6', '5', '4', '3']}


def test_history_preserves_dated_conclusions_and_pinned_evidence(project):
    from test_progress import model
    project.change('A', '确定初版方案', 21)
    assert progress.update(project.store.config, model) == 'ready'
    project.change('B', '调整方案', 24)
    def revise(payload):
        out = model(payload)
        out['changes'][0].update(title='改用新方案', retain_sources=[])
        return out
    assert progress.update(project.store.config, revise) == 'ready'
    panel = progress.view(project.store, include_requests=True)
    assert len(panel['nodes']) == 1
    rows = sorted(panel['history'], key=lambda n:n['occurred_at'])
    assert [(r['title'], r['occurred_at'], r['evidence'][0]['chat_id']) for r in rows] == [
        ('保留基线', epoch(21), 'A'), ('改用新方案', epoch(24), 'B')]
    assert rows[0]['id'] == rows[1]['id']
    assert rows[0]['event_id'] != rows[1]['event_id']
    project.store._delete_chats(['A'])
    assert not progress.view(project.store, include_requests=True)['history']


def test_stop_preserves_published_chat_project_and_files(project):
    from seywo import artifacts, chat_settings, maintenance_control
    from seywo.panel import Panel

    replay(project)
    store = project.store
    chat_settings.save(store.config, 'A', 'start')
    assert progress.update(store.config, lambda _: dict(work_goals=[goal()], changes=[change()])) == 'ready'
    ref = progress.view(store)['nodes'][0]['evidence'][0]['references'][0]
    artifacts.save(store.db, 'A', [(0, 'report.zip', ref['event_id'], ref['snapshot_id'])], {0})

    def results():
        return (Panel(store).mainline('A'), progress.view(store, include_requests=True),
                artifacts.listing(store, 'A', offset=0, limit=20))

    before = results()
    assert before[0]['version'] and before[1]['history'] and before[2]['total'] == 1
    maintenance_control.configure(store.config, 'A', 'stop')
    assert not chat_settings.enabled(store.config, 'A')
    assert results() == before
