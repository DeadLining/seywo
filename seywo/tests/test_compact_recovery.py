"""Native compact delivery, discovery and publication on a disposable project."""
import json
from datetime import datetime
from pathlib import Path

from seywo import inbox, maintain
from seywo.store import Store
from test_compact_boundaries import configured, native_turn, message, write_source
from test_hook import run


UPDATED = 'Seywo 整理完成，对话主线已更新。'
UNCHANGED = 'Seywo 整理完成，对话主线无变化。'
RECEIVED = {'systemMessage': 'Seywo 已收到本次压缩记录。'}


def marker(n, clock):
    return {'timestamp': f'2026-12-07T{clock}+08:00', 'type': 'compacted',
            'payload': {'window_number': n, 'window_id': f'window-{n}',
                        'replacement_history': [message('summary is not evidence')]}}


def fixture(tmp_path, monkeypatch):
    config, transport = configured(tmp_path, monkeypatch)
    path = Path(config['_path'])
    data = json.loads(path.read_text())
    data['hook_enabled_at'] = datetime.fromisoformat('2026-12-07T10:03:56+08:00').timestamp()
    path.write_text(json.dumps(data))
    from seywo.config import load_config
    rows = native_turn(tmp_path)
    rows[1:1] = [{'type': 'turn_context', 'payload': {'turn_id': 'older'}},
                 message('earlier compact work'), message('older answer', 'assistant'),
                 marker(39, '09:39:36')]
    rows.extend([message('已验证', 'assistant'), {'type':'event_msg','payload':{'type':'task_complete','turn_id':'t1'}}, marker(40, '10:55:07')])
    source = write_source(tmp_path, rows)
    event = dict(hook_event_name='Stop', session_id='live-chat', cwd=str(tmp_path), transcript_path=str(source))
    return load_config(path), transport, source, event


def test_stop_captures_through_40_including_older_dialogue_and_publishes_once(tmp_path, monkeypatch):
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    from seywo.chat_settings import save
    save(config, 'live-chat', 'start')
    assert run(monkeypatch, event, expected_output=RECEIVED)
    queued = inbox.pending(config)
    assert [r['window_id'] for r in queued] == ['window-40']
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert not run(monkeypatch, event, expected_output={'systemMessage': UPDATED})
    assert not run(monkeypatch, {**event, 'hook_event_name':'PostCompact'})
    assert not inbox.pending(config) and transport.calls == 1
    assert [t['user'] for t in transport.payloads[0]['turns']] == ['earlier compact work', '检查 Hook 是否就绪']


def test_missed_hooks_recover_only_through_compacted_turn(tmp_path, monkeypatch):
    from seywo.compact_recovery import discover
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows.insert(-2, rows.pop())
    rows.extend([{'type': 'turn_context', 'payload': {'turn_id': 'outside'}},
                 message('不要提前整理'), message('续聊', 'assistant')])
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    report = maintain.run_chat(config, 'live-chat')
    assert not report['deferred_turn'] and report['version'] == 1
    assert transport.calls == 1
    assert [(t['user'], t['assistant']) for t in transport.payloads[0]['turns']] == [
        ('earlier compact work', 'older answer'), ('检查 Hook 是否就绪', '已验证')]
    assert not discover(config, 'live-chat', source)['queued']


def test_recover_terminal_inherits_turn_id_from_the_same_frozen_capture(tmp_path, monkeypatch):
    from seywo.compact_recovery import discover, recover_terminal
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows[-3:] = [rows[-1]]
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['deferred_turn']
    # Reproduce legacy captures imported before the compact marker carried its turn ID.
    with Store(config) as store:
        store.db.execute("UPDATE source_fragments SET projection_json=json_set(projection_json, '$.turn_id', null) WHERE json_extract(projection_json,'$.kind')='compacted'")
    rows.extend([message('已验证', 'assistant'), {'type': 'turn_context', 'payload': {'turn_id': 't1'}},
                 {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 't1'}}])
    write_source(tmp_path, rows)
    assert recover_terminal(config, 'live-chat', source)
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert transport.calls == 1 and transport.payloads[0]['turns'][-1]['assistant'] == '已验证'


def test_recover_terminal_without_turn_id_rejects_next_turn(tmp_path, monkeypatch):
    from seywo.compact_recovery import discover, recover_terminal
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows[-3:] = [rows[-1]]
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['deferred_turn']
    with Store(config) as store:
        store.db.execute("UPDATE source_fragments SET projection_json=json_set(projection_json, '$.turn_id', null)")
    rows.extend([{'type': 'event_msg', 'payload': {'type': 'task_started', 'turn_id': 't2'}},
                 {'type': 'turn_context', 'payload': {'turn_id': 't2'}},
                 {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 't2'}}])
    write_source(tmp_path, rows)
    assert not recover_terminal(config, 'live-chat', source)
    assert transport.calls == 0


def test_session_end_recovers_saved_source_without_transcript_payload(tmp_path, monkeypatch):
    from seywo import chat_deletion
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    from seywo.chat_settings import save
    save(config, 'live-chat', 'start')
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows[-3:] = [rows[-1]]
    write_source(tmp_path, rows)
    assert run(monkeypatch, {**event, 'hook_event_name': 'PostCompact'}, expected_output=RECEIVED)
    assert maintain.run_chat(config, 'live-chat')['deferred_turn']
    rows.extend([message('会话结束时已完整', 'assistant'),
                 {'type': 'turn_context', 'payload': {'turn_id': 't1'}},
                 {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 't1'}}])
    write_source(tmp_path, rows)
    monkeypatch.setattr(chat_deletion, 'available', lambda _: True)
    assert run(monkeypatch, {**event, 'hook_event_name': 'SessionEnd', 'transcript_path': ''})
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert transport.calls == 1
    assert transport.payloads[0]['turns'][-1]['assistant'] == '会话结束时已完整'


def test_terminal_recovery_never_crosses_the_next_compact(tmp_path, monkeypatch):
    from seywo.compact_recovery import discover, recover_terminal
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows[-3:] = [rows[-1]]
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['deferred_turn']
    rows.extend([marker(41, '11:00:00'), message('下一轮', 'user'),
                 {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 't1'}}])
    write_source(tmp_path, rows)
    assert not recover_terminal(config, 'live-chat', source)
    assert transport.calls == 0


def test_watcher_seals_aborted_midturn_without_stop(tmp_path, monkeypatch):
    from seywo.compact_recovery import discover
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows[-3:] = [rows[-1]]
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['deferred_turn']
    assert transport.calls == 0
    rows.append({'type': 'event_msg', 'payload': {'type': 'turn_aborted', 'turn_id': 't1'}})
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert transport.calls == 1 and transport.payloads[0]['turns'][-1]['assistant'] == ''
    assert not discover(config, 'live-chat', source)['queued']


def test_two_markers_in_one_open_turn_and_concurrent_recovery(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from seywo.compact_recovery import discover
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [json.loads(line) for line in source.read_text().splitlines()]
    rows[-3:] = [rows[-1], marker(41, '10:56:00')]
    write_source(tmp_path, rows)
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['deferred_turn']
    assert transport.calls == 0
    rows.extend([message('已完成', 'assistant'),
                 {'type': 'event_msg', 'payload': {'type': 'task_complete', 'turn_id': 't1'}}])
    write_source(tmp_path, rows)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda _: discover(config, 'live-chat', source), range(8)))
    assert len(inbox.pending(config)) == 1
    result = maintain.run_chat(config, 'live-chat')
    assert result['version'] == 1 and result['settled_windows'] == 2
    for number in [40, 41]:
        assert inbox.window_receipt(config, 'live-chat', f'window-{number}')['state'] == 'done'
    assert not discover(config, 'live-chat', source)['queued']
    assert transport.calls == 1 and len(transport.payloads[0]['turns']) == 2


def test_panel_open_without_admitted_chat_recovers_once(tmp_path, monkeypatch):
    import asyncio
    import sqlite3
    from seywo import hook
    from seywo.plugin import create_plugin_server
    from test_plugin_context import CHAT, context

    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    # First open after both native windows closed, without another Hook delivery.
    path = Path(config['_path'])
    data = json.loads(path.read_text())
    data['hook_enabled_at'] += 86400
    path.write_text(json.dumps(data))
    source.write_text(source.read_text().replace('live-chat', CHAT))
    home = tmp_path / 'host'
    home.mkdir()
    monkeypatch.setenv('CODEX_HOME', str(home))
    with sqlite3.connect(home / 'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads(id,cwd,rollout_path)')
        db.execute('INSERT INTO threads VALUES(?,?,?)', (CHAT, str(tmp_path), str(source)))
    server = create_plugin_server(tmp_path)
    monkeypatch.setattr(server, 'get_context', lambda: context(thread_id=CHAT))
    wakes = []
    monkeypatch.setattr(hook, 'spawn', lambda *_: wakes.append(CHAT) or True)
    def open_panel():
        result = asyncio.run(server.call_tool('seywo_open', {})).structuredContent
        assert result['current_chat_id'] == CHAT
    open_panel()
    assert [r['window_id'] for r in inbox.pending(config)] == ['window-40']
    assert maintain.run_chat(config, CHAT)['version'] == 1
    open_panel()
    assert wakes == [CHAT] and transport.calls == 1
    assert [t['user'] for t in transport.payloads[0]['turns']] == ['earlier compact work', '检查 Hook 是否就绪']


def test_racing_discovery_and_delayed_post_exclude_later_dialogue(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from seywo import hook
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    with source.open('a') as f:
        for r in native_turn(tmp_path)[1:]:
            f.write(json.dumps(r).replace('检查 Hook 是否就绪', 'unrelated later dialogue') + '\n')
    monkeypatch.setattr(hook, 'spawn', lambda *_: True)
    def check(event):
        hook.recover_current(config, 'live-chat', source, event)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(check, ['Stop', 'PanelOpen'] * 4))
    assert [r['window_id'] for r in inbox.pending(config)] == ['window-40']
    assert not run(monkeypatch, {**event, 'hook_event_name':'PostCompact'}, expected_output=RECEIVED)
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert [t['user'] for t in transport.payloads[0]['turns']] == ['earlier compact work', '检查 Hook 是否就绪']
    assert transport.calls == 1


def test_persist_failure_never_skips_marker(tmp_path, monkeypatch):
    import pytest
    from seywo.compact_recovery import discover, preview
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    for folder in ('pending', 'compact-cursors'):
        with monkeypatch.context() as m:
            write = inbox._write_atomic
            def fail(path, data):
                if path.parent.name == folder:
                    raise OSError('fixture write failure')
                write(path, data)
            m.setattr(inbox, '_write_atomic', fail)
            with pytest.raises(OSError, match='fixture write failure'):
                discover(config, 'live-chat', source)
        assert not (Path(config['_path']).parent / 'compact-cursors/live-chat.json').exists()
        assert bool(preview(config, 'live-chat', source)['pending']) == (folder == 'pending')
    assert discover(config, 'live-chat', source)['queued']
    assert len(inbox.pending(config)) == 1
    assert maintain.run_chat(config, 'live-chat')['version'] == 1 and transport.calls == 1


def test_rotation_truncation_partial_tail_and_upgrade_epoch(tmp_path, monkeypatch):
    import os
    from seywo.compact_recovery import discover, preview
    config, _, source, _ = fixture(tmp_path, monkeypatch)
    epoch = config.pop('hook_enabled_at')
    os.utime(tmp_path / '.seywo/.init.lock', (epoch, epoch))
    original = source.read_bytes()
    source.write_bytes(original[:-1])
    assert discover(config, 'live-chat', source)['queued']
    assert [r['window_id'] for r in inbox.pending(config)] == ['window-39']
    with source.open('ab') as f:
        f.write(b'\n')
    assert [m['window_number'] for m in preview(config, 'live-chat', source)['pending']] == [40]
    assert discover(config, 'live-chat', source)['queued']
    source.rename(source.with_suffix('.old'))
    source.write_bytes(original)
    assert not discover(config, 'live-chat', source)['queued']
    source.write_bytes(original.splitlines(True)[0] + json.dumps(marker(41, '11:00:00')).encode() + b'\n')
    assert discover(config, 'live-chat', source)['queued']
    assert {r['window_id'] for r in inbox.pending(config)} == {'window-39','window-40','window-41'}


def test_precompact_before_window_id_freezes_and_post_is_semantic_noop(tmp_path, monkeypatch):
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    from seywo.chat_settings import save
    save(config, 'live-chat', 'start')
    before, last = source.read_bytes().rsplit(b'\n', 2)[:2]
    source.write_bytes(before + b'\n')
    assert run(monkeypatch, {**event, 'hook_event_name': 'PreCompact'})
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    with source.open('ab') as f:
        f.write(last + b'\n')
    assert run(monkeypatch, {**event, 'hook_event_name': 'PostCompact'}, expected_output=RECEIVED)
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert not run(monkeypatch, event, expected_output={'systemMessage': UPDATED}) and transport.calls == 1


def test_recovery_checks_ownership_identity_and_tombstone(tmp_path, monkeypatch):
    import pytest
    from seywo.compact_recovery import discover
    from seywo.project_scope import SourceOwnerMismatch
    from seywo.store import Store
    config, _, source, _ = fixture(tmp_path, monkeypatch)
    original = source.read_text()
    for modified in (original.replace(str(tmp_path), str(tmp_path.parent)),
                     original.replace('live-chat', 'other-chat')):
        source.write_text(modified)
        with pytest.raises(SourceOwnerMismatch):
            discover(config, 'live-chat', source)
    source.write_text(original)
    with Store(config) as store:
        store.delete_chat('live-chat')
    assert discover(config, 'live-chat', source)['excluded']
    assert not inbox.pending(config)


def test_upgrade_skips_a_marker_already_committed_by_the_old_hook(tmp_path, monkeypatch):
    from seywo.compact_recovery import preview, discover
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    inbox.record(config, 'live-chat', 'PostCompact', str(source))
    assert maintain.run_chat(config, 'live-chat')['version'] == 1
    assert not preview(config, 'live-chat', source)['pending']
    assert not discover(config, 'live-chat', source)['queued']
    assert not inbox.pending(config) and transport.calls == 1


def test_activation_survives_reopening_and_reset_on_explicit_enable(tmp_path, monkeypatch):
    from seywo import config as settings
    tick = iter([100, 200])
    monkeypatch.setattr(settings, 'activation_time', lambda: next(tick))
    path = Path(settings.initialize(tmp_path, plugin_hook=True)['config'])
    assert settings.load_config(path)['hook_enabled_at'] == 100
    settings.enable_plugin_hook(path)
    assert settings.load_config(path)['hook_enabled_at'] == 100
    settings.set_hook_enabled(path, False)
    settings.set_hook_enabled(path, True)
    assert settings.load_config(path)['hook_enabled_at'] == 200


def test_quiet_stop_scans_only_new_bytes_and_diagnostics_are_content_free(tmp_path, monkeypatch):
    from seywo import compact_recovery
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    write_source(tmp_path, native_turn(tmp_path))
    assert not run(monkeypatch, event)
    scanned = []
    scan = compact_recovery._markers
    def trace(handle):
        scanned.append(handle.tell())
        yield from scan(handle)
    monkeypatch.setattr(compact_recovery, '_markers', trace)
    assert not run(monkeypatch, event)
    assert scanned == [source.stat().st_size] and not inbox.pending(config) and transport.calls == 0
    entries = json.loads((tmp_path/'.seywo/hook-events/live-chat.json').read_text())['events']
    assert all(set(row) == {'event', 'time', 'chat_id', 'result'} for row in entries)
    assert [r['result'] for r in entries[-2:]] == ['received', 'skipped_no_work']


def test_received_receipt_reaches_user_and_agent_once(tmp_path, monkeypatch):
    import io
    from seywo import hook
    config, transport, _, event = fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(hook, 'spawn', lambda *_: True)
    monkeypatch.setattr(hook, 'resume_context', lambda *_: '当前主线')
    def fire(name, **fields):
        monkeypatch.setattr('sys.stdin', io.StringIO(json.dumps({**event, 'hook_event_name': name, **fields})))
        output = io.StringIO()
        monkeypatch.setattr('sys.stdout', output)
        assert hook.main() == 0
        return json.loads(output.getvalue() or '{}')
    notice = 'Seywo 已收到本次压缩记录。'
    assert fire('PostCompact') == {'systemMessage': notice}
    assert fire('PostCompact') == {}
    assert fire('UserPromptSubmit', session_id='other', transcript_path='') == {
        'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': '当前主线'}}
    output = fire('SessionStart', source='compact')
    assert output == {'hookSpecificOutput': {'hookEventName': 'SessionStart', 'additionalContext': '当前主线\n\n' + notice}}
    assert fire('UserPromptSubmit')['hookSpecificOutput']['additionalContext'] == '当前主线'
    assert transport.calls == 0 and len(inbox.pending(config)) == 1


def test_panel_recovery_groups_receipts_and_retries_output(tmp_path, monkeypatch):
    import pytest
    from seywo.compact_recovery import delivery, discover
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    with source.open('a') as handle:
        handle.write(json.dumps(marker(41, '11:00:00')) + '\n')
    assert discover(config, 'live-chat', source)['queued']
    with pytest.raises(BrokenPipeError), delivery(config, 'live-chat', agent=True) as messages:
        assert set(messages) == {'agent', 'user'}
        raise BrokenPipeError()
    text = 'Seywo 已收到 2 次压缩记录。'
    from seywo import hook
    monkeypatch.setattr(hook, 'resume_context', lambda *_: None)
    run(monkeypatch, {**event, 'hook_event_name': 'UserPromptSubmit'}, expected_output={
        'systemMessage': text, 'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': text}})
    run(monkeypatch, {**event, 'hook_event_name': 'UserPromptSubmit'})
    assert transport.calls == 0


def test_worker_completion_changed_then_noop_reaches_each_audience_once(tmp_path, monkeypatch):
    from seywo import hook
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(hook, 'resume_context', lambda *_: None)
    for number, text in ((40, UPDATED), (41, UNCHANGED)):
        if number == 41:
            with source.open('a') as f:
                f.write(json.dumps(marker(number, '11:00:00')) + '\n')
        run(monkeypatch, event, expected_output=RECEIVED)
        report = maintain.run_chat(config, 'live-chat')
        assert report['version'] == 1
        from seywo import maintenance_status
        assert maintenance_status.read(config, 'live-chat')['title'] == ('主线已更新' if number == 40 else '对话主线无变化')
        run(monkeypatch, event, expected_output={'systemMessage': text})
        prompt = {**event, 'hook_event_name': 'UserPromptSubmit'}
        run(monkeypatch, {**prompt, 'session_id': 'other', 'transcript_path': ''})
        run(monkeypatch, prompt, expected_output={'hookSpecificOutput': {
            'hookEventName': 'UserPromptSubmit', 'additionalContext': RECEIVED['systemMessage'] + '\n\n' + text}})
        maintain.run_chat(config, 'live-chat')
        run(monkeypatch, prompt)
    assert transport.calls == 1


def test_first_open_after_many_compacts_recovers_prefix_then_only_new_turns(tmp_path, monkeypatch):
    from seywo.compact_recovery import discover, preview
    config, transport, source, _ = fixture(tmp_path, monkeypatch)
    rows = [native_turn(tmp_path)[0]]
    for i in range(8):
        rows.extend([{'type': 'turn_context', 'payload': {'turn_id': f't{i}'}},
                     message(f'question {i}'), message(f'answer {i}', 'assistant'),
                     marker(i, '09:00:00')])
    rows.extend([{'type': 'turn_context', 'payload': {'turn_id': 'next'}},
                 message('next question'), message('next answer', 'assistant')])
    write_source(tmp_path, rows)
    assert [w['window_number'] for w in preview(config, 'live-chat', source)['pending']] == [7]
    assert discover(config, 'live-chat', source)['queued']
    assert [r['window_id'] for r in inbox.pending(config)] == ['window-7']
    assert maintain.run_chat(config, 'live-chat')['state'] == 'done'
    assert [t['user'] for p in transport.payloads for t in p['turns']] == [f'question {i}' for i in range(8)]
    assert not discover(config, 'live-chat', source)['queued']
    previous_calls = len(transport.payloads)
    with source.open('a') as handle:
        handle.write(json.dumps(marker(8, '11:00:00')) + '\n')
    assert discover(config, 'live-chat', source)['queued']
    assert maintain.run_chat(config, 'live-chat')['state'] == 'done'
    assert [t['user'] for p in transport.payloads[previous_calls:] for t in p['turns']] == ['next question']


def test_prompt_recovers_missed_hooks_during_live_append(tmp_path, monkeypatch):
    from seywo import archive, hook
    config, transport, source, event = fixture(tmp_path, monkeypatch)
    # Append once while the archive is being written, before either stability check.
    atomic = archive._atomic
    def append_once(path, data):
        atomic(path, data)
        if path.suffix == '.z':
            monkeypatch.setattr(archive, '_atomic', atomic)
            with source.open('a') as f:
                f.write(json.dumps(marker(41, '11:00:00')) + '\n')
    monkeypatch.setattr(archive, '_atomic', append_once)
    monkeypatch.setattr(hook, 'resume_context', lambda *_: None)
    notice = RECEIVED['systemMessage']
    for name, window in [('UserPromptSubmit', 'window-40'), ('SessionStart', 'window-41')]:
        monkeypatch.setattr(hook, '_spawn_deletion', lambda *_a, **_kw: None)
        assert run(monkeypatch, {**event, 'hook_event_name': name}, expected_output={
            **RECEIVED, 'hookSpecificOutput': {'hookEventName': name, 'additionalContext': notice}})
        assert [r['window_id'] for r in inbox.pending(config)] == [window]
        assert maintain.run_chat(config, 'live-chat')['state'] == 'done'
        # Consume completion independent of the next recovery event.
        from seywo import maintenance_status
        with maintenance_status.completion_delivery(config, 'live-chat', agent=True):
            pass
    assert transport.calls == 1


def test_prefix_rewrite_plus_append_is_rejected(tmp_path, monkeypatch):
    import pytest
    from seywo import archive
    from seywo.compact_recovery import discover
    config, _, source, _ = fixture(tmp_path, monkeypatch)
    atomic = archive._atomic
    def rewrite(path, data):
        atomic(path, data)
        if path.suffix == '.z':
            monkeypatch.setattr(archive, '_atomic', atomic)
            with source.open('r+b') as stream:
                text = stream.read()
                stream.seek(text.index(b'earlier compact work'))
                stream.write(b'X')
                stream.seek(0, 2)
                stream.write(b'{}\n')
    monkeypatch.setattr(archive, '_atomic', rewrite)
    with pytest.raises(ValueError, match='compact_transcript_changed'):
        discover(config, 'live-chat', source)
    assert not inbox.pending(config)
