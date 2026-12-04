"""Project work through imported JSONL, compact identities and on-disk revisions."""
import json
from datetime import datetime

import pytest

from seywo.compact_pipeline import apply_compact
from seywo.config import initialize, load_config
from seywo.narrative import Narrative
from seywo.panel_work import work_view
from seywo.retrieval import Retrieval
from seywo.store import Store, encode
from seywo.understanding import Understanding


DONE = '已完成覆盖升级验证'
REVIEW = '正在复核覆盖升级'


def stamp(day):
    return f'2026-11-{day:02}T21:00:00+08:00'


def epoch(day):
    return datetime.fromisoformat(stamp(day)).timestamp()


class Project:
    def __init__(self, root, store):
        self.root, self.store = root, store
        self.messages = {}

    def import_chat(self, chat):
        path = self.root / (chat + '.jsonl')
        records = [{'type': 'session_meta', 'payload': {'id': chat, 'cwd': str(self.root)}}]
        for date, text in self.messages[chat]:
            records.append({'timestamp': date, 'type': 'response_item', 'payload': {
                'type': 'message', 'role': 'assistant', 'channel': 'final',
                'content': [{'type': 'output_text', 'text': text}]}})
        path.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in records))
        self.store.import_source(path, chat, 0)

    def change(self, chat, title, day, target=None):
        self.messages.setdefault(chat, []).append((stamp(day) if day else None, title))
        self.import_chat(chat)
        source = dict(self.store.db.execute(
            "SELECT event_id,snapshot_id,role FROM current_sources WHERE chat_id=? AND kind='message' "
            'ORDER BY record_no DESC LIMIT 1', (chat,)).fetchone(), start=0, end=len(title))
        narrative = Narrative(self.store)
        version, override = narrative._head(chat)
        doc = narrative._body(chat, version)
        catalog = [{'index': i, 'id': n['id']} for i, n in enumerate(doc['items'])]
        change = {'operation': 'new' if target is None else 'update', 'turn_indexes': [0], 'title': title,
                  'attribution': 'assistant', 'type': 'action', 'open': title.startswith('正在'),
                  'target_index': target, 'merge_indexes': []}
        output = {'changes': [change], 'segments': [{'action': 'continue', 'title': '升级',
                  'anchor_index': None, 'turn_indexes': [0]}], 'current': {'goal_index': None, 'priority_indexes': []}}
        task = f'compact:{chat}:{version + 1}'
        doc, _, _ = apply_compact(doc, output, [{'turn_id': task, 'sources': [source]}], catalog, task)
        with self.store.db:
            narrative._write(chat, version + 1, override, doc, encode(Understanding(self.store)._heads(chat)),
                             task_id=task, origin='compact')


@pytest.fixture
def project(tmp_path):
    initialize(tmp_path)
    with Store(load_config(tmp_path / '.seywo/config.json')) as store:
        yield Project(tmp_path, store)


def summary(view):
    return [(r['title'], r['group'], r['chat_id'], r['time']) for r in view['rows']]


def test_project_current_and_dated_report_follow_node_across_rename(project):
    store = project.store
    # Publish in reverse source order. Both chats independently confirm one exact result.
    project.change('B', DONE, 12)
    project.change('A', DONE, 10)
    first = work_view(store)['rows']
    assert summary({'rows': first}) == [(DONE, 'done', 'A', epoch(10))]
    project.change('A', REVIEW, 15, target=0)
    project.change('B', DONE, 18, target=0)
    project.change('A', REVIEW, 20, target=0)
    with Store(store.config, read_only=True) as reader:
        before = reader.db.total_changes
        current = work_view(reader)
        history = work_view(reader, history=True)
        assert summary(current) == [(REVIEW, 'working', 'A', epoch(15))]
        assert summary(history) == summary(current) + [(DONE, 'done', 'A', epoch(10))]
        assert history['rows'][1]['object_id'] == first[0]['object_id']
        for row in history['rows']:
            node = Retrieval(reader).expand(row['object_id'])['results'][0]
            assert node['item']['title'] == row['title'] and node['chat_id'] == row['chat_id']
            assert row['basis'] == '助手记录'
        assert summary(work_view(reader, 'B', history=True)) == [(DONE, 'done', 'B', epoch(12))]
        assert history == work_view(reader, history=True)
        assert current['model_calls'] == history['model_calls'] == reader.db.total_changes - before == 0
    project.change('A', DONE, 22, target=0)
    assert [r['time'] for r in work_view(store, history=True)['rows']] == [epoch(22), epoch(15), epoch(10)]


def test_exact_match_is_scoped_to_unambiguous_chat_nodes(project):
    project.change('A', DONE, 10)
    project.change('B', DONE + '（Windows）', 11)
    project.change('C', DONE + '（macOS）', 12)
    assert len(work_view(project.store)['rows']) == 3
    project.change('A', DONE, 13)  # Another execution, separate compact identity.
    project.change('D', DONE, 14)
    assert len(work_view(project.store)['rows']) == 5


def test_source_overwrite_and_chat_deletion_recalculate_both_views(project):
    store = project.store
    project.change('A', DONE, 10)
    project.change('B', DONE, 12)
    project.change('A', REVIEW, 15, target=0)
    project.messages['A'][1] = (stamp(15), '此消息已替换')
    project.import_chat('A')
    assert work_view(store, 'A')['rows'] == []
    assert summary(work_view(store)) == [(DONE, 'done', 'B', epoch(12))]
    assert summary(work_view(store, history=True)) == [(DONE, 'done', 'A', epoch(10))]
    store.delete_chat('A')
    for history in (False, True):
        assert summary(work_view(store, history=history)) == [(DONE, 'done', 'B', epoch(12))]
    store.delete_chat('B')
    assert work_view(store)['rows'] == work_view(store, history=True)['rows'] == []


def test_undated_reopen_uses_node_order_without_inventing_a_report_date(project):
    project.change('A', DONE, 10)
    project.change('B', DONE, 11)
    project.change('A', REVIEW, None, target=0)
    assert summary(work_view(project.store)) == [(REVIEW, 'working', 'A', None)]
    assert [r['time'] for r in work_view(project.store, history=True)['rows']] == [epoch(10), None]


def test_overwritten_first_confirmation_uses_surviving_repeat(project):
    project.change('A', DONE, 10)
    project.change('A', DONE, 12, target=0)
    project.messages['A'][0] = (stamp(10), '原记录已更正')
    project.import_chat('A')
    for history in (True, False):
        rows = work_view(project.store, history=history)['rows']
        assert summary({'rows': rows}) == [(DONE, 'done', 'A', epoch(12))]
        assert Retrieval(project.store).expand(rows[0]['object_id'])['results'][0]['version'] == 2


def test_hidden_node_withdraws_its_entire_contribution(project):
    store = project.store
    project.change('A', DONE, 10)
    project.change('B', DONE, 12)
    project.change('A', REVIEW, 15, target=0)
    service = Narrative(store)
    node_id = service._body('A', 2)['items'][0]['id']
    service.edit('A', base_version=2, override_revision=0, actor='user',
                 patch={'entity': 'item', 'id': node_id, 'fields': {'hidden': True}})
    for history in (True, False):
        assert summary(work_view(store, history=history)) == [(DONE, 'done', 'B', epoch(12))]


def test_legacy_update_is_dated_by_new_support_only(project):
    project.change('A', DONE, 10)
    project.change('A', REVIEW, 15, target=0)
    store = project.store
    narrative = Narrative(store)
    # Publish a later legacy-format revision that accumulates its old references.
    project.messages['A'].append((stamp(21), '已完成覆盖升级复核'))
    project.import_chat('A')
    doc = narrative._body('A', 2)
    item = doc['items'][0]
    item.pop('progress_event_id')
    item.update(title='已完成覆盖升级复核', content='已完成覆盖升级复核', status='resolved')
    ref = store.db.execute("SELECT event_id,snapshot_id FROM current_sources WHERE chat_id='A' "
                           'ORDER BY record_no DESC LIMIT 1').fetchone()
    item['evidence'].append(dict(ref, start=0, end=len(item['title']), relation='supports'))
    with store.db:
        narrative._write('A', 3, 0, doc, encode(Understanding(store)._heads('A')), origin='legacy')
    assert [r['time'] for r in work_view(store, history=True)['rows']] == [epoch(21), epoch(15), epoch(10)]


@pytest.mark.parametrize('withdraw', ['missing_status', 'clear_evidence', 'replace_progress'])
def test_unverifiable_head_leaves_prior_facts_only_in_history(project, withdraw):
    project.change('A', DONE, 10)
    store = project.store
    narrative = Narrative(store)
    doc = narrative._body('A', 1)
    node = doc['items'][0]
    if withdraw == 'missing_status':
        node.pop('status')
    elif withdraw == 'clear_evidence':
        node['evidence'] = []
    else:
        node['progress_event_id'] = 'unavailable-event'
    with store.db:
        narrative._write('A', 2, 0, doc, encode(Understanding(store)._heads('A')), origin='legacy')
    assert work_view(store)['rows'] == []
    assert summary(work_view(store, history=True)) == [(DONE, 'done', 'A', epoch(10))]
