"""App-only retry, exact chat binding and preservation of published history."""
import asyncio
import json
from pathlib import Path

import pytest

from seywo import maintenance_status as status
from seywo.config import initialize, load_config
from seywo.plugin import create_plugin_server
from seywo.store import Store


def call(server, name, **args):
    return json.loads(asyncio.run(server.call_tool(name, args))[0].text)


@pytest.fixture
def project(tmp_path):
    result = initialize(tmp_path, plugin_hook=True)
    config = load_config(Path(result['config']))
    source = tmp_path / 'source.jsonl'
    source.write_text(json.dumps({'type':'session_meta', 'payload':{'id':'chat','cwd':str(tmp_path)}})+'\n'+
        json.dumps({'type':'response_item','payload':{'type':'message','role':'user',
        'content':[{'type':'input_text','text':'test'}]}})+'\n')
    with Store(config) as store:
        store.import_source(source, 'chat', 0)
    return config, create_plugin_server(tmp_path)


def test_maintenance_is_readonly_and_retry_is_app_only(project, monkeypatch):
    config, server = project
    def forbidden(*a, **k):
        pytest.fail('must not call model')
    monkeypatch.setattr('seywo.codex_transport.CodexTransport.__init__', forbidden)
    monkeypatch.setattr('seywo.transport.Transport.__init__', forbidden)
    tools = {t.name:t for t in asyncio.run(server.list_tools())}
    assert tools['seywo_retry_maintenance'].meta['ui']['visibility'] == ['app']
    assert not tools['seywo_retry_maintenance'].annotations.readOnlyHint
    status.record(config, 'chat', 'partial', error_code='call_budget')
    result = call(server, 'seywo_panel_data', view='maintenance', chat_id='chat')
    assert result['state'] == 'partial' and result['model_calls'] == 0
    launched = []
    monkeypatch.setattr('seywo.hook.spawn', lambda *a: launched.append(a) or True)
    result = call(server, 'seywo_retry_maintenance', chat_id='chat')
    assert result['accepted'] and result['maintenance']['state'] == 'queued'
    assert result['model_calls'] == 0 and len(launched) == 1
    assert not call(server, 'seywo_retry_maintenance', chat_id='chat')['accepted']


def test_foreign_or_path_chat_rejected(project):
    _, server = project
    for chat in ['foreign', '../outside']:
        with pytest.raises(Exception):
            call(server, 'seywo_panel_data', view='maintenance', chat_id=chat)
        with pytest.raises(Exception):
            call(server, 'seywo_retry_maintenance', chat_id=chat)


def test_cli_and_panel_share_one_retry_after_import(project, monkeypatch):
    from argparse import Namespace
    from seywo.cli import _compact

    config, server = project
    status.record(config, 'chat', 'failed', error_code='maintainer_exception')
    launched = []
    monkeypatch.setattr('seywo.hook.spawn', lambda *args: launched.append(args) or True)
    args = Namespace(config=Path(config['_path']), chat='chat', compact_command='retry')
    result = _compact(args)
    assert result['accepted'] and result['chat_id'] == 'chat'
    assert result['retried'] == 0 and result['model_calls'] == 0
    assert not call(server, 'seywo_retry_maintenance', chat_id='chat')['accepted']
    assert len(launched) == 1


def test_unimported_exact_host_chat_can_read_and_retry_local_receipt(project, monkeypatch):
    config, server = project
    monkeypatch.setattr('seywo.plugin_ui.host_thread_id', lambda *_:'current-host')
    status.record(config, 'current-host', 'failed', error_code='worker_start_failed')
    result = call(server, 'seywo_panel_data', view='maintenance')
    assert result['chat_id'] == 'current-host' and result['state'] == 'failed'
    monkeypatch.setattr('seywo.hook.spawn', lambda *a: True)
    assert call(server, 'seywo_retry_maintenance')['accepted']


def test_failure_status_does_not_change_mainline(project):
    config, server = project
    before = call(server, 'seywo_panel_data', view='mainline', chat_id='chat')
    status.record(config, 'chat', 'failed', error_code='maintainer_exception')
    call(server, 'seywo_panel_data', view='maintenance', chat_id='chat')
    after = call(server, 'seywo_panel_data', view='mainline', chat_id='chat')
    assert after == before


def test_codex_public_status_includes_failure_without_running_model(project):
    config, server = project
    status.record(config, 'chat', 'failed', error_code='source_missing')
    result = call(server, 'seywo_status', chat_ids=['chat'])
    maintenance = result['results'][0]['maintenance']
    assert maintenance['state'] == 'failed' and maintenance['retryable']
    assert '原始对话' in maintenance['message'] and result['model_calls'] == 0


def test_upgrade_retry_uses_existing_compact_failure_ledger(project, monkeypatch):
    from seywo.compact_schema import setup
    config, server = project
    with Store(config) as store:
        setup(store.db)
        store.db.execute("INSERT INTO compact_batches (id,chat_id,cursor_before,cursor_after,base_version,state,turn_count,segment_count,model_calls,input_chars,output_chars,input_tokens,output_tokens,segments_json,changes_json,error_code,created_at,updated_at,model_runs_json) VALUES ('batch','chat','null','[0,2]',0,'failed',1,0,1,1,0,1,0,'[]','[]','context_ceiling',1,2,'[]')")
        store.db.commit()
    result = call(server, 'seywo_panel_data', view='maintenance', chat_id='chat')
    assert result['state'] == 'failed' and result['retryable']
    monkeypatch.setattr('seywo.hook.spawn', lambda *a: True)
    assert call(server, 'seywo_retry_maintenance', chat_id='chat')['accepted']


def test_chat_model_and_opt_in_are_independent(project, monkeypatch):
    from seywo import hook, chat_settings, maintain
    config, server = project
    launches = []
    monkeypatch.setattr(hook, '_spawn_runtime', lambda *a: launches.append(a))
    monkeypatch.setattr('seywo.plugin_ui.host_thread_id', lambda *_: 'new-chat')
    monkeypatch.setattr('seywo.plugin_context.host_transcript', lambda *_: None)
    def act(chat, action, model=''):
        return call(server, 'seywo_retry_maintenance', chat_id=chat, action=action,
                    model=model)['maintenance']['chat_settings']
    assert not call(server, 'seywo_panel_data', view='maintenance', chat_id='chat')['chat_settings']['enabled']
    assert not hook.spawn(Path(config['_path']), 'chat')
    assert not act('chat', 'model', 'small')['enabled']
    assert not act('new-chat', 'model', 'large')['enabled']
    assert not launches
    assert not act('chat', 'start')['enabled']
    assert not launches
    assert act('chat', 'backfill')['enabled']
    assert act('chat', 'start')['enabled']
    assert len(launches)==1
    assert not chat_settings.enabled(config,'new-chat')
    assert act('new-chat','start')['model']=='large'
    models=[]
    monkeypatch.setattr(maintain, 'CodexTransport', lambda **kw: models.append(kw['model']))
    monkeypatch.setattr('seywo.compact_pipeline.run_compact', lambda *args: {})
    for chat in ('chat','new-chat'):
        maintain._run_chat(dict(config, _automatic=True), chat)
    assert models==['small','large']
    assert not act('chat','stop')['enabled']
    assert not hook.spawn(Path(config['_path']), 'chat')
    assert maintain._run_chat(dict(config, _automatic=True), 'chat')['state']=='stopped'
    assert chat_settings.enabled(config,'new-chat')
    assert act('chat','model')['model']==''
    assert len(launches)==2
    assert not chat_settings.enabled(Path(config['_path']).parent/'second/config.json','new-chat')


def test_picker_includes_unimported_project_chats_by_recency(project, tmp_path, monkeypatch):
    import sqlite3
    config, server = project
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    monkeypatch.setattr('seywo.plugin_ui.host_thread_id', lambda *_: 'chat')
    monkeypatch.setattr('seywo.plugin_context.host_thread_id', lambda *_: 'chat')
    source = tmp_path / 'new.jsonl'
    source.write_text((tmp_path / 'source.jsonl').read_text().replace('"chat"', '"new"'))
    root = str(tmp_path.resolve())
    with sqlite3.connect(tmp_path / 'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads(id,cwd,title,rollout_path,updated_at,recency_at_ms,source,thread_source)')
        db.executemany('INSERT INTO threads VALUES(?,?,?,?,?,?,?,?)', [
            ('chat', root, '已有', None, 50, 1000, 'vscode', 'user'),
            ('new', root, '未收录', str(source), 1, 5000, 'vscode', 'user'),
            ('middle', root, '中间', None, 3, None, 'cli', None),
            ('other', root + '/other', '别的项目', None, 100, None, 'cli', 'user'),
            ('agent', root, '子代理', None, 100, None, '{"subagent":{}}', None),
            ('review', root, '审核', None, 100, None, 'vscode', 'guardian_review'),
            ('deleted', root, '已删除', None, 100, None, 'vscode', 'user')])
    with Store(config) as store:
        with store.db:
            store.db.execute("INSERT INTO tombstones VALUES('deleted')")
    def panel(view, **args):
        return call(server, 'seywo_panel_data', view=view, **args)
    first = panel('chats', limit=2)
    assert first['chat_count'] == 3
    assert first['current_listed'] and first['default_chat_id'] == 'chat'
    assert [c['chat_id'] for c in first['results']] == ['new', 'middle']
    assert [c['chat_id'] for c in panel('chats', offset=2)['results']] == ['chat']
    assert panel('mainline', chat_id='new')['version'] == 0
    assert not panel('maintenance', chat_id='new')['chat_settings']['enabled']
    with Store(config, read_only=True) as store:
        assert not store.db.execute("SELECT 1 FROM chats WHERE id='new'").fetchone()
    def act(action, **args):
        return call(server, 'seywo_retry_maintenance', chat_id='new', action=action, **args)
    assert act('model', model='small')['maintenance']['chat_settings']['model'] == 'small'
    assert act('start')['choice_required']
    assert act('future')['maintenance']['chat_settings']['enabled']
    assert not panel('maintenance', chat_id='chat')['chat_settings']['enabled']
    assert panel('chats')['chat_count'] == 3


def test_chat_reasoning_overrides_global_until_reset(project, monkeypatch):
    from seywo import maintain, settings
    config, server = project
    settings.use_codex(model='base', reasoning_effort='low')

    def save(model, effort='auto'):
        return call(server, 'seywo_retry_maintenance', chat_id='chat', action='model',
                    model=model, reasoning_effort=effort)['maintenance']['chat_settings']

    def status():
        return call(server, 'seywo_panel_data', chat_id='chat', view='maintenance')['chat_settings']

    assert status()['reasoning_effort'] == 'low'
    assert not save('chosen', 'medium')['enabled']
    settings.use_codex(model='changed', reasoning_effort='high')
    assert status()['reasoning_effort'] == 'medium'
    seen = []
    monkeypatch.setattr(maintain, 'CodexTransport', lambda **kw: seen.append((kw['model'], kw['reasoning_effort'])))
    monkeypatch.setattr('seywo.compact_pipeline.run_compact', lambda *args: {})
    maintain._run_chat(config, 'chat')
    assert save('')['reasoning_effort'] == 'high'
    maintain._run_chat(config, 'chat')
    assert seen == [('chosen', 'medium'), ('changed', 'high')]
