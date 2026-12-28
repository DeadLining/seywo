"""Exact host-thread binding; no latest-chat guesses or history import."""
import sqlite3
from types import SimpleNamespace

from seywo.plugin_context import host_thread_id, host_workspace

CHAT = '01a1a5f6-da58-73a2-871e-dbf6a9d210b4'


def context(**meta):
    return SimpleNamespace(request_context=SimpleNamespace(meta=SimpleNamespace(**meta)))


def test_host_thread_identity_is_request_scoped():
    assert host_thread_id(context(thread_id=CHAT, threadId=CHAT)) == CHAT
    assert host_thread_id(context(thread_id=CHAT, threadId='other')) is None
    assert host_thread_id(context(thread_id='../../other')) is None
    assert host_thread_id(None) is None


def test_exact_host_lookup_reads_only_the_given_thread(tmp_path):
    home = tmp_path / 'codex'
    home.mkdir()
    project = tmp_path / 'project'
    project.mkdir()
    path = home / 'state_5.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT)')
        db.execute('INSERT INTO threads VALUES (?,?)', (CHAT, str(project)))
        db.execute('INSERT INTO threads VALUES (?,?)', ('unrelated', '/secret/other'))
    before = path.read_bytes()
    assert host_workspace(context(thread_id=CHAT), home=home) == project
    assert host_workspace(context(thread_id='00000000-0000-0000-0000-000000000001'), home=home) is None
    assert path.read_bytes() == before
    assert not (project / '.seywo').exists()


def test_missing_catalog_is_not_created(tmp_path):
    assert host_workspace(context(thread_id=CHAT), home=tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_mcp_roots_are_request_evidence_not_a_permanent_selection(tmp_path, monkeypatch):
    import asyncio
    from mcp.server.fastmcp.exceptions import ToolError
    import pytest
    from seywo.plugin import create_plugin_server

    first, second = tmp_path / 'first', tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    roots = [SimpleNamespace(uri=first.as_uri())]

    async def list_roots():
        return SimpleNamespace(roots=roots)

    server = create_plugin_server()
    ctx = SimpleNamespace(session=SimpleNamespace(list_roots=list_roots))
    monkeypatch.setattr(server, 'get_context', lambda: ctx)

    async def check():
        assert (await server.call_tool('seywo_open', {})).structuredContent['project_root'] == str(first)
        roots[:] = [SimpleNamespace(uri=second.as_uri())]
        assert (await server.call_tool('seywo_open', {})).structuredContent['state'] == 'reconnect_required'
        with pytest.raises(ToolError, match='reconnect'):
            await server.call_tool('seywo_status', {})
        assert not (second / '.seywo').exists()
        roots.clear()
        assert (await server.call_tool('seywo_open', {})).structuredContent['state'] == 'project_required'

    asyncio.run(check())


def test_catalog_relative_path_is_rejected(tmp_path):
    with sqlite3.connect(tmp_path / 'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT)')
        db.execute('INSERT INTO threads VALUES (?,?)', (CHAT, 'relative'))
    assert host_workspace(context(thread_id=CHAT), home=tmp_path) is None


def test_catalog_and_mcp_roots_share_enclosing_owner(tmp_path, monkeypatch):
    import asyncio
    from seywo.config import initialize
    from seywo.plugin import create_plugin_server

    initialize(tmp_path)
    child = tmp_path / 'src'
    child.mkdir()

    async def list_roots():
        return SimpleNamespace(roots=[SimpleNamespace(uri=child.as_uri())])

    ctx = SimpleNamespace(session=SimpleNamespace(list_roots=list_roots))
    async def check():
        server = create_plugin_server()
        monkeypatch.setattr(server, 'get_context', lambda: ctx)
        for catalog in [child, None]:
            monkeypatch.setattr('seywo.plugin.host_workspace', lambda _: catalog)
            result = (await server.call_tool('seywo_open', {})).structuredContent
            assert result.get('project_root') == str(tmp_path), result
        fresh = create_plugin_server()
        monkeypatch.setattr(fresh, 'get_context', lambda: ctx)
        assert (await fresh.call_tool('seywo_open', {})).structuredContent['project_root'] == str(tmp_path)
        assert not (child / '.seywo').exists()
        explicit = create_plugin_server(child)
        assert (await explicit.call_tool('seywo_open', {})).structuredContent['project_root'] == str(child)
    asyncio.run(check())


def test_real_stdio_request_automatically_binds_project_and_chat(tmp_path):
    import asyncio
    import json
    import os
    from pathlib import Path
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from seywo.config import initialize, load_config
    from seywo.store import Store

    home = tmp_path / 'codex'
    home.mkdir()
    project = tmp_path / 'project'
    project.mkdir()
    initialize(project)
    source = project / 'fixture.jsonl'
    source.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': CHAT, 'cwd': str(project)}})
                      + '\n' + json.dumps({'type': 'response_item', 'payload': {'type': 'message',
                        'role': 'user', 'content': [{'type': 'input_text', 'text': 'context fixture'}]}}) + '\n')
    with Store(load_config(project / '.seywo/config.json')) as store:
        store.import_source(source, CHAT, 0)
    other = tmp_path / 'other'
    other.mkdir()
    other_chat = '00000000-0000-0000-0000-000000000002'
    with sqlite3.connect(home / 'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT)')
        db.executemany('INSERT INTO threads VALUES (?,?)', [(CHAT, str(project)), (other_chat, str(other))])
    plugin = Path(__file__).resolve().parents[1]
    params = StdioServerParameters(command=sys.executable, args=[str(plugin / 'bin/seywo-plugin')],
                                   cwd=plugin, env={**os.environ, 'CODEX_HOME': str(home)})

    async def check():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool('seywo_open', {}, meta={'thread_id': CHAT, 'threadId': CHAT})
                assert not result.isError
                assert result.structuredContent['project_root'] == str(project)
                assert result.structuredContent['chat_id'] == CHAT
                page = await session.call_tool('seywo_panel_data', {'view': 'chats'}, meta={'thread_id': CHAT})
                assert json.loads(page.content[0].text)['default_chat_id'] == CHAT
                # A process cannot silently leak its selected project into another Chat.
                result = await session.call_tool('seywo_open', {}, meta={'thread_id': other_chat})
                assert result.structuredContent['state'] == 'reconnect_required'
                assert result.structuredContent['project_root'] is None
    asyncio.run(check())
    assert not (other / '.seywo').exists()


def test_active_catalog_does_not_fall_back_to_stale_identity(tmp_path):
    for version in (4, 5):
        with sqlite3.connect(tmp_path / f'state_{version}.sqlite') as db:
            db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT)')
            if version == 4:
                db.execute('INSERT INTO threads VALUES (?,?)', (CHAT, str(tmp_path)))
    assert host_workspace(context(thread_id=CHAT), home=tmp_path) is None


def test_host_catalog_location_uses_plugin_data_when_codex_home_is_filtered(tmp_path, monkeypatch):
    from seywo.plugin_context import catalog_home
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.setenv('PLUGIN_DATA', str(tmp_path / 'plugins/data/agent-plugins/test-plugin'))
    assert catalog_home() == tmp_path


def test_explicit_codex_home_takes_priority_and_foreign_plugin_layout_is_ignored(tmp_path, monkeypatch):
    from pathlib import Path
    from seywo.plugin_context import catalog_home
    monkeypatch.setenv('PLUGIN_DATA', '/arbitrary/foreign/plugin')
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))
    assert catalog_home() == tmp_path
    monkeypatch.delenv('CODEX_HOME')
    assert catalog_home() == Path.home() / '.codex'


def test_compatible_cached_plugin_locates_exact_codex_home(tmp_path, monkeypatch):
    from seywo.plugin_context import catalog_home
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.delenv('PLUGIN_DATA', raising=False)
    root = tmp_path / '.codex/plugins/cache/seywo-local/seywo/0.4.0'
    root.mkdir(parents=True)
    monkeypatch.setenv('PLUGIN_ROOT', str(root))
    assert catalog_home() == tmp_path / '.codex'


def test_real_stdio_first_open_initializes_only_each_exact_bound_project(tmp_path):
    import asyncio
    import json
    import os
    from pathlib import Path
    import sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from seywo.config import load_config

    home = tmp_path / 'codex'
    home.mkdir()
    roots = [tmp_path / 'first project', tmp_path / 'second project']
    identities = [CHAT, '00000000-0000-0000-0000-000000000002']
    for root in roots:
        root.mkdir()
    with sqlite3.connect(home / 'state_5.sqlite') as db:
        db.execute('CREATE TABLE threads(id TEXT PRIMARY KEY,cwd TEXT)')
        db.executemany('INSERT INTO threads VALUES (?,?)', zip(identities, map(str, roots)))
    catalog_before = (home / 'state_5.sqlite').read_bytes()
    plugin = Path(__file__).resolve().parents[1]
    params = StdioServerParameters(command=sys.executable, args=[str(plugin / 'bin/seywo-plugin')],
                                  cwd=plugin, env={**os.environ, 'CODEX_HOME': str(home)})

    async def check():
        for index, (root, thread) in enumerate(zip(roots, identities)):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert not (root / '.seywo').exists()
                    # Unknown thread cannot use cwd or another catalog row.
                    unknown = await session.call_tool('seywo_open', {}, meta={'thread_id': '00000000-0000-0000-0000-000000000099'})
                    assert not unknown.isError, unknown
                    assert unknown.structuredContent['state'] == 'project_required'
                    assert not (root / '.seywo').exists()
                    result = await session.call_tool('seywo_open', {}, meta={'thread_id': thread, 'threadId': thread})
                    assert not result.isError
                    assert result.structuredContent['initialized'] is True
                    assert result.structuredContent['project_root'] == str(root)
                    assert result.structuredContent['current_chat_id'] == thread
                    assert result.structuredContent['chat_id'] is None
                    config = root / '.seywo/config.json'
                    before = config.read_bytes()
                    assert load_config(config)['hook']['enabled'] is True
                    again = await session.call_tool('seywo_open', {}, meta={'thread_id': thread})
                    assert not again.structuredContent.get('initialized')
                    assert config.read_bytes() == before
                    page = await session.call_tool('seywo_panel_data', {'view': 'chats'}, meta={'thread_id': thread})
                    data = json.loads(page.content[0].text)
                    assert [item['chat_id'] for item in data['results']] == [thread]
                    assert not data['results'][0]['imported']
                    assert data['current_chat_id'] == data['default_chat_id'] == thread
                    # A cached host binding is not evidence for an unknown request.
                    unknown = await session.call_tool('seywo_open', {}, meta={'thread_id': '00000000-0000-0000-0000-000000000099'})
                    assert not unknown.isError, unknown
                    assert unknown.structuredContent['state'] == 'project_required'
                    if index == 0:
                        assert not (roots[1] / '.seywo').exists()
    asyncio.run(check())
    assert (home / 'state_5.sqlite').read_bytes() == catalog_before
