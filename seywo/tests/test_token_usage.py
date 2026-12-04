import asyncio
import json
from concurrent.futures import ThreadPoolExecutor

from seywo import compact_schema, token_usage
from seywo.config import initialize, load_config
from seywo.plugin import create_plugin_server
from seywo.store import Store


def project(root):
    initialize(root)
    cfg = load_config(root / '.seywo/config.json')
    with Store(cfg) as store, store.db:
        store.db.executemany('INSERT INTO chats VALUES(?,?)', [(key, cfg['project_id']) for key in ('a','b')])
    return cfg


def read_panel(server, chat=None):
    args = {'view': 'token_usage', 'chat_id': chat}
    return json.loads(asyncio.run(server.call_tool('seywo_panel_data', args))[0].text)


def test_scoped_probe_retry_and_deletion(tmp_path, monkeypatch):
    cfg = project(tmp_path / 'one')
    project(tmp_path / 'two')
    server = create_plugin_server(tmp_path / 'one')
    class Probe:
        def __init__(self, **kwargs): pass
        def probe(self): return {'output': {'ok': True}, 'usage': {'input_tokens': 5, 'output_tokens': 2}}
    monkeypatch.setattr('seywo.plugin_ui.CodexTransport', Probe)
    for chat in ('a', 'b', ''):
        response = asyncio.run(server.call_tool('seywo_model_test', {'usage_chat': chat}))
        assert json.loads(response[0].text)['ok']
    with Store(cfg) as store:
        token_usage.record(store.db, 'a', {'error': 'invalid_json', 'usage': {'input_tokens': 3, 'output_tokens': 2}})
        token_usage.record(store.db, 'a', {'usage': None})
        token_usage.record(store.db, 'b', {'model_calls': 0})
    assert read_panel(server, 'a') == {'project': {'total': 26,'unreported': 1}, 'chat': {'total': 12,'unreported': 1}}
    assert read_panel(server, 'b')['chat']['total'] == 7
    assert read_panel(create_plugin_server(tmp_path / 'two'), 'a')['project']['total'] == 0
    with Store(cfg) as store:
        store.delete_chat('a')
    assert read_panel(server) == {'project': {'total': 26,'unreported': 1}, 'chat': None}


def test_retained_receipt_counted_once_even_with_concurrent_first_writers(tmp_path):
    cfg = project(tmp_path)
    with Store(cfg) as store, store.db:
        compact_schema.setup(store.db)
        store.db.execute("INSERT INTO compact_batches VALUES('receipt','a','[]','[]',0,1,'done',1,1,1,0,0,40,3,'[]','[]',NULL,0,0,'[]')")
    server = create_plugin_server(tmp_path)
    assert read_panel(server, 'a')['chat']['total'] == 43
    def write(i):
        with Store(cfg) as store:
            token_usage.record(store.db, 'a' if i%2 else 'b', {'usage': {'input_tokens': 2, 'output_tokens': 1}})
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(write, range(8)))
    with Store(cfg) as store, store.db:
        store.db.execute('DELETE FROM compact_batches')
    assert read_panel(server, 'a')['chat']['total'] == 55
    assert read_panel(server, 'b')['project']['total'] == 67
