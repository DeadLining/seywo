import pytest

from seywo.panel import Panel
from seywo.store import Store
from test_s2 import setup as setup
from test_s3 import publish


def priorities(output):
    output['overview'].update(open_question_indexes=[1, 0])


def test_queue_cas_persists_across_connections_and_keeps_source_facts(setup):
    store, _, _, service, _, _, view = publish(setup, priorities)
    panel = Panel(store)
    line = panel.mainline('chat')
    items = view['narrative']['items']
    assert [r['id'] for r in line['queue']] == [items[1]['id'], items[0]['id']]
    assert line['override_revision'] == 0
    args = dict(chat_id='chat', item_id=items[1]['id'], base_version=1, override_revision=0, resolved=True)
    result = panel.toggle_queue(**args)
    assert result == dict(version=2, override_revision=1, model_calls=0)
    with Store(store.config) as other:
        second = Panel(other)
        assert second.mainline('chat')['queue'][0]['resolved'] is True
        for stale in [args, {**args, 'base_version': 2}, {**args, 'override_revision': 1}]:
            with pytest.raises(ValueError, match='narrative_version_conflict'):
                second.toggle_queue(**stale)
        assert second.toggle_queue(**{**args, 'base_version': 2, 'override_revision': 1, 'resolved': False})['version'] == 3
    assert panel.mainline('chat')['queue'][0]['resolved'] is False
    assert service.read('chat')['narrative']['items'] == items
    assert service.read('chat', version=1)['override_revision'] == 0


def test_queue_only_accepts_displayed_items_and_explicit_boolean(setup):
    store, *_, view = publish(setup)
    panel = Panel(store)
    item = view['narrative']['items'][0]
    assert panel.mainline('chat')['queue'] == []
    args = dict(chat_id='chat', item_id=item['id'], base_version=1, override_revision=0)
    for value, reason in [(True, 'invalid_queue_item'), ('false', 'invalid_queue_state')]:
        with pytest.raises(ValueError, match=reason):
            panel.toggle_queue(**args, resolved=value)
    assert panel.mainline('chat')['version'] == 1


def test_stage_evidence_links_to_pinned_node_without_loading_full_records(setup):
    store, *_, view = publish(setup)
    line = Panel(store).mainline('chat')
    details = line['phase_details'][view['narrative']['phases'][0]['id']]
    assert details['evidence'][0]['object_id']
    assert details['time'] is None  # No source timestamp in this fixture.
    assert details['rule'] is None
    assert 'evidence' not in details['evidence'][0]


def test_checked_item_can_be_reopened_after_priorities_change(setup):
    from test_s3 import amend
    store, _, _, service, _, _, _ = publish(setup, priorities)
    panel = Panel(store)
    item_id = panel.mainline('chat')['queue'][0]['id']
    args = dict(chat_id='chat', item_id=item_id, base_version=1, override_revision=0, resolved=True)
    panel.toggle_queue(**args)
    view = amend(service, service.read('chat'), 'overview', 'overview', {'open_question_ids': []})
    line = panel.mainline('chat')
    assert [(r['id'], r['resolved']) for r in line['queue']] == [(item_id, True)]
    panel.toggle_queue(**{**args, 'resolved': False, 'base_version': view['version'],
                          'override_revision': view['override_revision']})
    assert panel.mainline('chat')['queue'][0]['resolved'] is False


def test_registered_queue_tool_writes_then_reads_via_plugin(setup):
    import asyncio
    import json
    from pathlib import Path
    from seywo.plugin import create_plugin_server
    store, *_ = publish(setup, priorities)
    server = create_plugin_server(Path(store.config['project_root']))

    async def check():
        async def read_line():
            response = await server.call_tool('seywo_panel_data', {'view': 'mainline', 'chat_id': 'chat'})
            return json.loads(response[0].text)
        before = await read_line()
        args = dict(chat_id='chat', item_id=before['queue'][0]['id'], resolved=True,
                    base_version=before['version'], override_revision=before['override_revision'])
        response = await server.call_tool('seywo_toggle_queue', args)
        assert json.loads(response[0].text)['override_revision'] == 1
        assert (await read_line())['queue'][0]['resolved'] is True
    asyncio.run(check())


def test_phase_shows_the_cited_message_time_and_user_agreement(setup):
    from datetime import datetime
    from test_s2 import message
    store, _, _, path, write = setup
    stamp = '2026-12-01T09:14:00+08:00'
    write([{**message('约定保留原始证据'), 'timestamp': stamp}])
    store.import_source(path, 'chat', 0)
    _, _, _, service, _, _, view = publish(setup)
    doc = service._body('chat', view['version'])
    item = doc['items'][0]
    item['type'] = 'decision'
    with store.db:
        source_heads = store.db.execute('SELECT source_heads FROM narrative_versions WHERE chat_id=? AND version=?',
                                        ('chat', view['version'])).fetchone()[0]
        service._write('chat', 2, 0, doc, source_heads, origin='compact_model')
    line = Panel(store).mainline('chat')
    stage = line['phase_details'][doc['phases'][0]['id']]
    assert stage['time'] == datetime.fromisoformat(stamp).timestamp()
    assert stage['rule']['id'] == item['id']
    assert stage['rule']['object_id'] == stage['evidence'][0]['object_id']


def test_checked_queue_drops_out_of_hook_and_mcp_resume_until_reopened(setup):
    from pathlib import Path
    from seywo.hook import resume_context
    from seywo.retrieval import Retrieval
    def one_question(output):
        output['overview'].update(open_question_indexes=[1])
    store, *_ = publish(setup, one_question)
    panel = Panel(store)
    def check(resolved):
        line = panel.mainline('chat')
        item = line['queue'][0]
        panel.toggle_queue(chat_id='chat', item_id=item['id'], base_version=line['version'],
                           override_revision=line['override_revision'], resolved=resolved)
        titles = [row['title'] for row in Retrieval(store).resume(chat_ids=['chat'])['results'][0]['open_questions']]
        assert (item['title'] in titles) != resolved
        preview = resume_context(Path(store.config['_path']), 'chat')
        question_line = next((line for line in preview.splitlines() if line.startswith('待解决：')), '')
        assert (item['title'] in question_line) != resolved
    check(True)
    check(False)
