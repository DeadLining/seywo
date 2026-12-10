import json
from pathlib import Path

from test_compact_boundaries import configured, native_turn, write_source
from test_compact_recovery import marker
from seywo import inbox, watcher


def test_watcher_discovers_compact_without_compact_hook(tmp_path, monkeypatch):
    config, _ = configured(tmp_path, monkeypatch)
    source = write_source(tmp_path, native_turn(tmp_path) + [marker(42, '11:00:00')])
    spawned = []
    monkeypatch.setattr(watcher, 'spawn', lambda config_path, chat: spawned.append(chat) or True)
    class Clock:
        now = 0
        def monotonic(self):
            self.now += .25
            return self.now
    monkeypatch.setattr(watcher.time, 'monotonic', Clock().monotonic)
    monkeypatch.setattr(watcher.time, 'sleep', lambda _: None)
    watcher.run(config, 'live-chat', source, max_idle=1)
    assert [item['window_id'] for item in inbox.pending(config)] == ['window-42']
    assert spawned == ['live-chat']


def test_watcher_retries_after_append_race(tmp_path, monkeypatch):
    config, _ = configured(tmp_path, monkeypatch)
    source = write_source(tmp_path, native_turn(tmp_path) + [marker(42, '11:00:00')])
    original = watcher.discover
    calls = []
    def discover(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            with source.open('a') as stream:
                stream.write(json.dumps({'type': 'event_msg', 'payload': {}}) + '\n')
        return original(*args, **kwargs)
    monkeypatch.setattr(watcher, 'discover', discover)
    monkeypatch.setattr(watcher, 'spawn', lambda *_: True)
    class Clock:
        now = 0
        def monotonic(self):
            self.now += .25
            return self.now
    monkeypatch.setattr(watcher.time, 'monotonic', Clock().monotonic)
    monkeypatch.setattr(watcher.time, 'sleep', lambda _: None)
    watcher.run(config, 'live-chat', source, max_idle=2)
    assert len(calls) >= 2
    assert [item['window_id'] for item in inbox.pending(config)] == ['window-42']


def test_project_watcher_uses_catalog_and_recovers_chat_without_hooks(tmp_path, monkeypatch):
    config, _ = configured(tmp_path, monkeypatch)
    source = write_source(tmp_path, native_turn(tmp_path) + [marker(42, '11:00:00')])
    monkeypatch.setattr(watcher, '_project_transcripts', lambda _: [('live-chat', source)])
    monkeypatch.setattr(watcher, 'spawn', lambda *_: True)
    class Clock:
        now = 0
        def monotonic(self):
            self.now += .25
            return self.now
    monkeypatch.setattr(watcher.time, 'monotonic', Clock().monotonic)
    monkeypatch.setattr(watcher.time, 'sleep', lambda _: None)
    assert watcher.run_project(config, max_idle=1)
    assert [item['window_id'] for item in inbox.pending(config)] == ['window-42']
