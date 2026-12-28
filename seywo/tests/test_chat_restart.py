import json

import pytest

from seywo import chat_settings, inbox, maintain
from seywo.maintenance_control import configure
from test_compact_boundaries import configured, message, native_turn, run, write_source


@pytest.mark.parametrize('choice', ['backfill', 'future'])
def test_restart_waits_then_respects_scope(tmp_path, monkeypatch, choice):
    config, transport = configured(tmp_path, monkeypatch)
    launches = []
    monkeypatch.setattr('seywo.hook.spawn', lambda *args: launches.append(args) or True)
    chat = 'live-chat'
    rows = native_turn(tmp_path) + [message('旧答复', 'assistant'),
            {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}}]
    source = write_source(tmp_path, rows)
    inbox.record(config, chat, 'PreCompact', str(source))
    assert configure(config, chat, 'start')['choice_required']
    assert not launches and not chat_settings.enabled(config, chat)
    assert configure(config, chat, choice)['accepted']
    assert chat_settings.enabled(config, chat)
    assert len(launches) == int(choice == 'backfill')
    assert maintain.run_chat(config, chat)['calls'] == int(choice == 'backfill')
    if choice == 'backfill':
        assert transport.payloads[0]['turns'][0]['user'] == '检查 Hook 是否就绪'
    assert not inbox._open_for(config, chat)
    configure(config, chat, 'stop')
    assert not configure(config, chat, 'start', source=source)['choice_required']
    rows += [{'type':'turn_context','payload':{'turn_id':'t2'}}, message('新问题'), message('新回答','assistant')]
    assert run(config, write_source(tmp_path, rows))['calls'] == 1
    assert transport.payloads[-1]['turns'] == [{'index':0,'user':'新问题','assistant':'新回答'}]


def test_skip_does_not_restore_earlier_question_on_late_reply(tmp_path, monkeypatch):
    config, transport = configured(tmp_path, monkeypatch)
    rows = native_turn(tmp_path)
    source = write_source(tmp_path, rows)
    assert run(config, source)['calls'] == 0
    assert configure(config, 'live-chat', 'start')['choice_required']
    assert configure(config, 'live-chat', 'future')['accepted']
    rows += [message('迟到的回复', 'assistant'),
             {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}},
             {'type':'turn_context','payload':{'turn_id':'t2'}}, message('新问题'), message('新回答','assistant')]
    assert run(config, write_source(tmp_path, rows))['calls'] == 1
    payload = json.dumps(transport.payloads, ensure_ascii=False)
    assert '检查 Hook 是否就绪' not in payload and '新问题' in payload


def test_future_preserves_prior_publication_and_skips_until_confirmation(tmp_path, monkeypatch):
    from seywo.narrative import Narrative
    from seywo.store import Store
    config, transport = configured(tmp_path, monkeypatch)
    monkeypatch.setattr('seywo.hook.spawn', lambda *args: True)
    chat = 'live-chat'
    configure(config, chat, 'start')
    rows = native_turn(tmp_path) + [message('已发布', 'assistant'),
            {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}}]
    assert run(config, write_source(tmp_path, rows))['calls'] == 1
    with Store(config) as store:
        version = Narrative(store)._head(chat)[0]
        assert version > 0
    configure(config, chat, 'stop')
    rows += [{'type':'turn_context','payload':{'turn_id':'t2'}}, message('关闭期间'), message('旧回复','assistant')]
    inbox.record(config, chat, 'PreCompact', str(write_source(tmp_path, rows)))
    assert configure(config, chat, 'start')['choice_required']
    rows += [{'type':'turn_context','payload':{'turn_id':'t3'}}, message('选择期间'), message('等待确认','assistant')]
    write_source(tmp_path, rows)
    assert configure(config, chat, 'future')['accepted']
    with Store(config) as store:
        assert Narrative(store)._head(chat)[0] == version
    rows += [{'type':'turn_context','payload':{'turn_id':'t4'}}, message('确认后'), message('新回答','assistant')]
    assert run(config, write_source(tmp_path, rows))['calls'] == 1
    assert transport.payloads[-1]['turns'] == [{'index':0,'user':'确认后','assistant':'新回答'}]
