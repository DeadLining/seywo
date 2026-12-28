import json
import sqlite3
import pytest

from seywo import chat_settings, inbox, maintain
from seywo.forks import group_order
from seywo.panel import Panel
from seywo.store import Store
from test_compact_boundaries import configured, message, native_turn, write_source


def test_family_activity_nested_cycle_and_missing_parent():
    times = dict(a=1, b=2, c=4, d=9, e=12, f=6, g=7, h=8)
    links = dict(b='a', c='a', d='b', e='missing', f='g', g='f', h='h')
    order, parents, children = group_order(set(times), links, times)
    assert order == ['e','a','b','d','c','h','g','f']
    assert parents == dict(b='a', c='a', d='b')
    assert children['a'] == ['b','c']


@pytest.mark.parametrize('indexed', [True, False])
def test_fork_groups_and_only_sends_new_messages(tmp_path, monkeypatch, indexed):
    config, transport = configured(tmp_path, monkeypatch)
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    root = native_turn(tmp_path) + [message('共同答复','assistant'),
            {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}}]
    parent = write_source(tmp_path, root)
    child = tmp_path / 'child.jsonl'
    rows = [{'type':'session_meta','payload':{'id':'child','cwd':str(tmp_path),
            'history_base':{'thread_id':'live-chat'}}}, *root[1:],
            {'type':'turn_context','payload':{'turn_id':'t2'}}, message('独立问题'), message('独立答复','assistant')]
    child.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
    with sqlite3.connect(tmp_path/'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads(id,cwd,title,rollout_path,updated_at)')
        db.executemany('INSERT INTO threads VALUES(?,?,?,?,?)', [
            ('live-chat',str(tmp_path),'原会话',str(parent),1),
            ('other',str(tmp_path),'其他',None,2),
            ('child',str(tmp_path),'分支',str(child),3)])
    with Store(config) as store:
        if indexed:
            store.import_source(parent,'live-chat',0)
        panel = Panel(store)
        head = panel.chats(limit=1)['results'][0]
        assert head['chat_id']=='live-chat' and head['fork_count']==1
        second = panel.chats(offset=1)['results']
        assert [row['chat_id'] for row in second]==['child','other']
        assert second[0]['parent_id']=='live-chat'
    chat_settings.save(config,'child','start')
    assert not chat_settings.enabled(config,'live-chat')
    inbox.record(config,'child','PreCompact',str(child))
    assert maintain.run_chat(config,'child')['calls']==1
    assert transport.payloads[0]['turns']==[{'index':0,'user':'独立问题','assistant':'独立答复'}]
    with Store(config) as store:
        assert store.has_admitted_source('live-chat') == indexed
        assert Panel(store).mainline('child')['version'] > 0


def test_fork_shared_only_then_new_turn_with_identical_words(tmp_path, monkeypatch):
    config, transport = configured(tmp_path, monkeypatch)
    parent_rows = native_turn(tmp_path) + [message('答复','assistant'),
        {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}}]
    parent = write_source(tmp_path, parent_rows)
    with Store(config) as store:
        store.import_source(parent, 'live-chat', 0)
    child = tmp_path / 'child.jsonl'
    rows = [{'type':'session_meta','payload':{'id':'child','cwd':str(tmp_path),
            'parent_thread_id':'live-chat'}}, *parent_rows[1:]]
    def run():
        child.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows))
        inbox.record(config,'child','PreCompact',str(child))
        return maintain.run_chat(config,'child')['calls']
    assert run() == 0
    assert not transport.payloads
    rows.extend([{'type':'turn_context','payload':{'turn_id':'t2'}},message('检查 Hook 是否就绪'),message('答复','assistant')])
    assert run() == 1
    assert transport.payloads[0]['turns']==[{'index':0,'user':'检查 Hook 是否就绪','assistant':'答复'}]
    with Store(config) as store:
        assert Panel(store).mainline('live-chat')['version']==0
        child.rename(tmp_path / 'moved.jsonl')
        assert Panel(store).chats()['results'][1]['parent_id']=='live-chat'
