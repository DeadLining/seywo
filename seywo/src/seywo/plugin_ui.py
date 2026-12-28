"""MCP App resource and app-only read tools for the installed plugin."""
import asyncio
import hashlib
import sqlite3
from pathlib import Path
from typing import Literal

from mcp.types import CallToolResult, TextContent, ToolAnnotations

from .config import load_config
from .panel import Panel
from .plugin_binding import ProjectRequired, ReconnectRequired
from .project_scope import project_label
from .plugin_context import current_chat, host_thread_id, catalog_home, project_threads
from .retrieval import Retrieval, serialize, snapshot
from .settings import provider_status, read_provider, save_provider, use_codex, validate_endpoint
from . import artifacts, token_usage, chat_settings
from .transport import Transport
from .codex_transport import CodexTransport, DEFAULT_MODEL, model_selection
from .codex_runtime import (list_models as list_codex_models, error_message,
                            account_status as codex_account_status)
from .store import Store

# Chat entries retain this URI across plugin updates.
_PANEL_PATH = Path(__file__).resolve().parents[2] / 'ui' / 'panel.html'
_CACHED_PANEL_URIS = tuple(f'ui://seywo/panel-v{n}.html' for n in range(1, 15))


def register_panel(server, resolve_config, initialize_bound):
    readonly = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    # Bind the advertised cache key and the served document to the same bytes.
    html = _PANEL_PATH.read_text(encoding='utf-8')
    revision = hashlib.sha256(html.encode()).hexdigest()[:16]
    resource_uri = f'ui://seywo/panel/{revision}.html'

    def seywo_panel_resource() -> str:
        return html

    resource_options = dict(name='Seywo', mime_type='text/html;profile=mcp-app',
                            meta={'ui': {'prefersBorder': False, 'permissions': {'clipboardWrite': {}},
                                         'csp': {'connectDomains': [], 'resourceDomains': []}},
                                  'openai/widgetDescription': '项目对话主线、当前重点与按需原文回溯'})
    for uri in (resource_uri, 'ui://seywo/panel.html', *_CACHED_PANEL_URIS):
        server.resource(uri, **resource_options)(seywo_panel_resource)

    # Existing chats may request an earlier revision after the plugin is updated.
    @server.resource('ui://seywo/panel/{revision}.html', **resource_options)
    def saved_panel(revision: str) -> str:
        return html

    @server.tool(title='Seywo',
                 annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False),
                 meta={'ui': {'resourceUri': resource_uri, 'visibility': ['model', 'app']},
                       'openai/outputTemplate': resource_uri,
                       'openai/ui': {'entrypoints': [{'type': 'thread'}]},
                       'openai/toolInvocation/invoking': '正在打开项目记忆',
                       'openai/toolInvocation/invoked': 'Seywo 已就绪'})
    async def seywo_open(chat_id: str | None = None) -> CallToolResult:
        """Open the Seywo panel for this project. Pass an imported chat_id only when known.

        Without chat_id, default to the exact host thread only if it is already an admitted Chat.
        First open enables the bound project. Opening the current chat schedules verified
        missed compacts in the background. Detailed data is loaded by the app.
        """
        path = None
        try:
            path = await resolve_config(server.get_context())
            config = load_config(path) if path.exists() else None
            initialized = config is None or not Path(config['_database']).exists()
            if initialized:
                # New configurations enable the bundled Hook atomically. A retry
                # after a database creation failure reuses the existing identity.
                initialize_bound(path.parent.parent, plugin_hook=True)
            store = Store(load_config(path), read_only=True)
        except ReconnectRequired:
            info = {'state': 'reconnect_required', 'project_root': None, 'chat_id': None, 'model_calls': 0}
        except ProjectRequired:
            info = {'state': 'project_required', 'project_root': None, 'chat_id': None, 'model_calls': 0}
        except (OSError, ValueError, sqlite3.Error) as exc:
            # Return a renderable error, including the filesystem/validation cause,
            # so the panel can retry through the same binding checks. No traceback.
            info = {'state': 'initialization_failed',
                    'project_root': str(path.parent.parent) if path is not None else None,
                    'project_name': project_label(path.parent.parent) if path is not None else None,
                    'chat_id': None, 'model_calls': 0, 'retryable': True,
                    'error': str(exc)}
        else:
            from .hook import _spawn_project_watcher
            _spawn_project_watcher(store.config)
            with store:
                if chat_id is not None:
                    store.require_human_chat(chat_id)
                identity, default = current_chat(store, server.get_context())
                if identity and chat_id in (None, identity) and store.config.get('hook', {}).get('enabled'):
                    from .plugin_context import host_transcript
                    from .hook import recover_current
                    if source := host_transcript(server.get_context()):
                        await asyncio.to_thread(recover_current, store.config, identity, source, 'PanelOpen')
                info = {'project_root': store.config['project_root'], 'chat_id': chat_id or default,
                        'initial_view': 'chat',
                        'project_name': project_label(path.parent.parent),
                        'current_chat_id': identity, 'model_calls': 0}
                if initialized:
                    info['initialized'] = True
        return CallToolResult(content=[TextContent(type='text', text='Seywo：查看项目对话与主线。')],
                              structuredContent=info)

    app_only_read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)
    app_only_write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

    @server.tool(annotations=app_only_read, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_model_status() -> str:
        """Read user-level model settings without resolving or initializing a project."""
        return serialize(provider_status())

    @server.tool(annotations=app_only_read, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_model_list() -> str:
        """Read this host's Codex model catalog without generating model output."""
        catalog = await asyncio.to_thread(list_codex_models)
        try:
            default_model = model_selection(catalog_home(), DEFAULT_MODEL)['selected_model']
        except (OSError, ValueError, TypeError):
            default_model = None
        return serialize({**catalog, 'default_model': default_model})

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_codex_account(action: Literal['status', 'login', 'cancel'] = 'status') -> str:
        """App-only account status or explicit browser login, without a model turn.

        Codex app-server owns OAuth and credential storage. Seywo exposes only
        state and a validated browser authorization URL, never account tokens.
        """
        return serialize(await asyncio.to_thread(codex_account_status, action=action))

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_model_save(endpoint: str = "", model: str = "", api_key: str = "",
                               timeout_seconds: int = 180, max_output_tokens: int = 4000,
                               backend: Literal["codex", "responses"] = "responses",
                               reasoning_effort: str = "auto") -> str:
        """Save this user's Seywo model choice for all projects and chats."""
        if backend == "codex":
            return serialize(use_codex(model=model, reasoning_effort=reasoning_effort))
        return serialize(save_provider(endpoint=endpoint, model=model, api_key=api_key,
                                       timeout_seconds=timeout_seconds, max_output_tokens=max_output_tokens))

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_model_test(endpoint: str = "", model: str = "", api_key: str = "",
                               timeout_seconds: int = 60, usage_chat: str | None = None,
                               backend: Literal["codex", "responses"] | None = None,
                               reasoning_effort: str | None = None) -> str:
        """Make one explicit connectivity call using the entered or saved provider."""
        # An empty selection denotes project-only usage. Global settings can also
        # be tested before a project is bound, without creating any project data.
        config = None
        if usage_chat is not None:
            path = await resolve_config(server.get_context())
            config = load_config(path)
            with Store(config, read_only=True) as store:
                meter_chat = maintenance_chat(store, usage_chat) if usage_chat else None
        current = read_provider()
        selected = backend or ("responses" if endpoint or api_key else current["backend"])
        if selected == "codex":
            runtime = current if current["backend"] == "codex" else {}
            probe = CodexTransport(model=model or runtime.get("model") or DEFAULT_MODEL,
                                   timeout=max(1, min(timeout_seconds, 300)),
                                   reasoning_effort=reasoning_effort if reasoning_effort is not None
                                       else runtime.get("reasoning_effort", "auto"))
            result = await asyncio.to_thread(probe.probe)
        else:
            try:
                saved = current if current['backend'] == 'responses' else read_provider(backend='responses')
            except ValueError as exc:
                if str(exc) != 'provider_not_configured':
                    raise
                saved = {}
            endpoint = validate_endpoint(endpoint or saved.get("endpoint"))
            model = model or saved.get("model")
            key = api_key or (saved.get("_api_key") if endpoint == saved.get("endpoint") else None)
            if not endpoint or not model or not key:
                raise ValueError("provider_not_configured")
            probe = Transport(endpoint, key, model, timeout=max(1, min(timeout_seconds, 300)))
            result = await asyncio.to_thread(probe._complete_json, model=model,
                instructions='Return a JSON object with ok=true.', payload={"probe": "seywo"}, max_output_tokens=256)
        usage = None
        if config is not None:
            with Store(config) as store:
                token_usage.record(store.db, meter_chat, result)
                usage = token_usage.totals(store.db, meter_chat)
        return serialize({'ok': result.get('output') == {'ok': True} and result.get('finish', 'complete') == 'complete' and result.get('error') is None,
                          'error': result.get('error'), 'usage': result.get('usage'),
                          'token_usage': usage, 'seconds': result.get('seconds'), 'model_calls': result.get('model_calls', 1),
                          'model_info': result.get('model_info'),
                          'message': error_message(result.get('error')) if result.get('error') else None})

    def maintenance_chat(store, requested):
        # Current unimported chat may already have a queued/failed Compact.
        # Other selections must be admitted human chats in this exact project.
        identity = host_thread_id(server.get_context())
        selected = requested or identity
        if selected is None:
            raise ValueError('chat_id_required')
        exists = store.db.execute('SELECT 1 FROM chats WHERE id=?', (selected,)).fetchone()
        if not exists and selected != identity and selected not in project_threads(store, selected):
            raise ValueError('unknown_chat_id')
        if exists:
            store.require_human_chat(selected)
        from .maintenance_status import _path
        _path(store.config, selected)
        return selected

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_retry_maintenance(chat_id: str | None = None,
                                      action: Literal['retry','start','backfill','future','stop','model'] = 'retry',
                                      model: str = '', reasoning_effort: str = 'auto') -> str:
        """App controls for the selected human chat. Saving a model never starts work."""
        from .maintenance_control import retry
        path = await resolve_config(server.get_context())
        config = load_config(path)
        with Store(config, read_only=True) as store:
            selected = maintenance_chat(store, chat_id)
        if action == 'retry':
            result = await asyncio.to_thread(retry, config, selected)
        else:
            from .maintenance_control import configure
            from .plugin_context import host_transcript
            source = host_transcript(server.get_context()) if selected == host_thread_id(server.get_context()) else None
            if not source and action in ('start', 'backfill', 'future'):
                with Store(config, read_only=True) as store:
                    row = project_threads(store, selected).get(selected)
                    if row and row['path']:
                        path = Path(row['path'])
                        if path.is_absolute() and path.is_file():
                            source = path
            result = await asyncio.to_thread(configure, config, selected, action, model, source, reasoning_effort)
        if action != 'retry' or chat_settings.enabled(config, selected):
            result['maintenance'] = chat_settings.panel_status(config, selected, result['maintenance'])
        return serialize(result)

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_edit_continuation(chat_id: str, base_version: int, override_revision: int,
                                      group: Literal['decisions', 'excluded', 'files'], item_id: str = '',
                                      text: str = '', remove: bool = False) -> str:
        """Apply an explicit user edit to the selected chat at its displayed revision."""
        from .panel_work import amend_continuation
        path = await resolve_config(server.get_context())
        with Store(load_config(path)) as store:
            return serialize(amend_continuation(store, chat_id, base_version, override_revision,
                                                group, item_id, text, remove))

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_edit_progress(revision: int, action: Literal['lock','unlock','rebuild','retry','rollback'], goal: str = '') -> str:
        """Apply a panel user action at the displayed project revision."""
        from .progress import edit
        from .hook import _spawn_runtime, _spawn_project_watcher
        path = await resolve_config(server.get_context())
        config = load_config(path)
        with Store(config) as store:
            result = edit(store, revision, action, goal)
        if action != 'rollback':
            _spawn_project_watcher(config)
            try:
                _spawn_runtime('seywo.progress', path)
            except OSError:
                result['queued'] = True
        return serialize(result)

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_toggle_queue(chat_id: str, item_id: str, resolved: bool,
                                 base_version: int, override_revision: int) -> str:
        """Save one explicit queue checkmark at the user's displayed chat revision."""
        from .panel_queue import toggle_queue
        path = await resolve_config(server.get_context())
        with Store(load_config(path)) as store:
            return serialize(toggle_queue(store, chat_id=chat_id, item_id=item_id, resolved=resolved,
                                          base_version=base_version, override_revision=override_revision))

    @server.tool(annotations=app_only_write, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_artifact_action(chat_id: str, object_id: str, action: Literal['add','remove','remove_project','open'],
                                    event_id: str | None = None, snapshot_id: str | None = None) -> str:
        """Apply the user's artifact action to an indexed reference in the bound project."""
        path = await resolve_config(server.get_context())
        with Store(load_config(path)) as store:
            return serialize(artifacts.edit(store,chat_id,object_id,action,event_id,snapshot_id))

    @server.tool(annotations=readonly, structured_output=False,
                 meta={'ui': {'visibility': ['app']}})
    async def seywo_panel_data(
        view: Literal['artifacts','artifact_history','artifact_detail','artifact_preview','token_usage', 'work', 'work_history', 'continuation', 'chats', 'mainline', 'narrative', 'versions', 'changes', 'node', 'source', 'maintenance'],
        chat_id: str | None = None, version: int | None = None,
        phase_id: str | None = None, branch_id: str | None = None,
        object_id: str | None = None, event_id: str | None = None,
        snapshot_id: str | None = None, start: int = 0, end: int | None = None,
        offset: int = 0, limit: int = 20,
    ) -> str:
        """App-only, read-only paged data. No model calls or automatic initialization."""
        path = await resolve_config(server.get_context())
        with Store(load_config(path), read_only=True) as store, snapshot(store):
            panel = Panel(store)
            if view in ('artifacts', 'artifact_history'):
                if chat_id:
                    store.require_human_chat(chat_id)
                reader = artifacts.listing if view == 'artifacts' else artifacts.history
                result = reader(store, chat_id, offset=offset, limit=limit)
            elif view in ('artifact_detail', 'artifact_preview'):
                result = artifacts.detail(store, chat_id, object_id, preview=view == 'artifact_preview')
            elif view == 'token_usage':
                selected = maintenance_chat(store, chat_id) if chat_id else None
                result = token_usage.totals(store.db, selected)
            elif view in {'work', 'work_history'}:
                from .panel_work import work_view
                result = work_view(store, chat_id, history=view == 'work_history')
                if view == 'work' and chat_id is None:
                    from .progress import view as progress_view
                    result['progress'] = progress_view(store, include_requests=True)
            elif view == 'continuation':
                from .panel_work import continuation
                if not chat_id:
                    raise ValueError('chat_id_required')
                result = continuation(store, chat_id)
            elif view == 'maintenance':
                from .maintenance_status import read
                selected = maintenance_chat(store, chat_id)
                result = chat_settings.panel_status(store.config, selected, read(store.config, selected, db=store.db))
            elif view == 'chats':
                identity, default = current_chat(store, server.get_context())
                result = panel.chats(offset=offset, limit=limit, current=identity, selected=chat_id or identity)
                if result['current_listed']:
                    default = identity
                result.update(current_chat_id=identity, default_chat_id=default)
            elif view == 'mainline':
                if chat_id is None:
                    raise ValueError('chat_id_required')
                result = panel.mainline(chat_id)
                # Receipts are pruned; count actual Compact markers in each current source.
                result['compact_count'] = store.db.execute(
                    "SELECT count(*) FROM source_segments s JOIN snapshot_fragments f "
                    "ON f.snapshot_id=s.head_snapshot WHERE s.chat_id=? AND f.kind='compacted'",
                    (chat_id,),
                ).fetchone()[0]
            elif view == 'node':
                if object_id is None:
                    raise ValueError('object_id_required')
                result = Retrieval(store).expand(object_id, limit=1, max_bytes=32000)
            elif view == 'source':
                if not all((chat_id, event_id, snapshot_id)):
                    raise ValueError('source_identity_required')
                result = Retrieval(store).read_source(chat_id, event_id, snapshot_id, start=start, end=end, max_bytes=16000)
            else:
                if chat_id is None:
                    raise ValueError('chat_id_required')
                args = {'chat_id': chat_id, 'offset': offset, 'limit': limit}
                if view != 'versions':
                    args['version'] = version
                if view == 'narrative':
                    args.update(phase_id=phase_id, branch_id=branch_id)
                result = panel.read(view, **args)
            return serialize(result)
