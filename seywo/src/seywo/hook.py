"""Codex lifecycle hook: record a compact boundary, then leave.

Verified compact receipts use a native systemMessage and the next agent context injection. Always exit 0, with no model or
network call in this process. A compact can rewrite or delete the transcript,
so PreCompact freezes a filtered dialogue capture first.

Only projects that already created `.seywo/config.json` are touched; the hook
never initializes a project and never looks at SessionGraph's config or database.
"""

import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

from . import inbox, maintenance_status
from .admission import NonHumanSource, require_human, transcript_meta
from .config import load_config
from .project_scope import ProjectBinding, SourceOwnerMismatch, UnverifiedWorkingDirectory
from .panel_work import continuation
from .retrieval import Retrieval, snapshot
from .store import Store
from .runtime_platform import process_options
from .store import UnsupportedStorage

BOUNDARY_EVENTS = {"PreCompact", "PostCompact"}
INJECTION_EVENTS = {"SessionStart", "UserPromptSubmit"}
EVENTS = BOUNDARY_EVENTS | INJECTION_EVENTS | {"Stop", "SessionEnd"}
CHAT = re.compile(r"[A-Za-z0-9_-]{1,128}")
OWNER_NOTICE = 'Seywo：无法确认对话日志归属当前项目，本次未保存快照。'


def find_config(cwd: str, *, chat_id=None, report_unverified=False) -> Path | None:
    def confirm(candidate):
        if not chat_id:
            return False
        try:
            with Store(load_config(candidate.config_path), read_only=True) as store:
                return store.has_admitted_source(chat_id)
        except (OSError, ValueError, sqlite3.Error):
            return False

    try:
        config = ProjectBinding.from_observed_cwd(Path(cwd), confirm_history=confirm).config_path
        return config if config.is_file() else None
    except UnverifiedWorkingDirectory as exc:
        if report_unverified and (nearby := exc.nearby_config) is not None:
            try:
                enabled = (not (nearby.parent / 'disabled').exists()
                           and (load_config(nearby).get('hook') or {}).get('enabled') is True)
            except (ValueError, OSError):
                enabled = False
            if enabled:
                raise
        return None
    except (OSError, TypeError, ValueError, RuntimeError):
        return None


def chat_identity(transcript: str, fallback: str) -> str:
    """Read physical identity only after checking human-chat eligibility.

    A payload may name a parent while metadata names a different physical
    session. That difference alone does not establish a human fork.
    """
    meta = transcript_meta(transcript)
    require_human(meta)
    identified = meta.get("id") if isinstance(meta, dict) else None
    return (
        identified
        if isinstance(identified, str) and CHAT.fullmatch(identified)
        else fallback
    )


def resume_context(config_path: Path, chat_id: str, prompt=None) -> str | None:
    """Preserve chat-local corrections and supplement with verified project history."""
    from .recall import handoff
    local = None
    try:
        with Store(load_config(config_path), read_only=True) as store, snapshot(store):
            if store.chat_deleted(chat_id):
                return None
            reader = Retrieval(store)
            try:
                local = continuation(store, chat_id, reader=reader)['preview']
            except ValueError as exc:
                if str(exc) != 'unknown_chat_id':
                    raise
            # Project retrieval is optional. Give the synchronous hook a deadline.
            deadline = time.monotonic() + .45
            store.db.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            try:
                return handoff(store, local, prompt if isinstance(prompt, str) else None, chat_id)
            finally:
                store.db.set_progress_handler(None, 0)
    except (OSError, ValueError, KeyError, sqlite3.Error):
        return local


def _spawn_runtime(module, config, *args):
    package_src = str(Path(__file__).resolve().parent.parent)
    env = os.environ.copy()
    env.pop('PYTHONPATH', None)
    env.pop('PYTHONHOME', None)
    bootstrap = (
        'import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); '
        'runpy.run_module(sys.argv.pop(1),run_name="__main__",alter_sys=True)'
    )
    subprocess.Popen(
        [sys.executable, '-IBS', '-Xutf8', '-c', bootstrap, package_src, module,
         '--config', str(config), *args],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=env, **process_options(detached=True), close_fds=True,
    )


def spawn(config: Path, chat_id: str, once=False) -> bool:
    from .chat_settings import enabled
    if not once and not enabled(config, chat_id):
        maintenance_status.safe_record(config, chat_id, 'idle')
        return False
    try:
        _spawn_runtime('seywo.maintain', config, '--chat', chat_id, *(['--once'] if once else []))
        return True
    except OSError:
        maintenance_status.safe_record(config, chat_id, 'failed', error_code='worker_start_failed')
        return False  # the durable record stays pending; explicit retry can resume it


def _spawn_watcher(config, chat_id, transcript):
    if not transcript or not Path(transcript).is_file():
        return
    stop = Path(config['_path']).parent / 'watchers' / f'{chat_id}.stop'
    stop.unlink(missing_ok=True)
    try:
        _spawn_runtime('seywo.watcher', config, '--chat', chat_id, '--transcript', transcript)
    except OSError:
        diagnostic(config, chat_id, 'Watcher', 'start_failed')


def _spawn_project_watcher(config):
    stop = Path(config['_path']).parent / 'watchers' / 'project.stop'
    stop.unlink(missing_ok=True)
    try:
        _spawn_runtime('seywo.watcher', config, '--project-watch')
    except OSError:
        pass


def _stop_watcher(config, chat_id):
    folder = Path(config['_path']).parent / 'watchers'
    try:
        folder.mkdir(exist_ok=True)
        (folder / f'{chat_id}.stop').touch()
    except OSError:
        pass


def _spawn_deletion(config, *, settle=False):
    from .chat_deletion import available, catalog_home
    try:
        if available(catalog_home()):
            _spawn_runtime('seywo.chat_deletion', config, *(['--settle'] if settle else []))
    except OSError:
        pass  # Persistent host markers are checked again on the next lifecycle event.


def _emit_notice(config, chat_id, *, output=None, fallback=None):
    output = dict(output or {})
    try:
        notice = maintenance_status.take_notice(config, chat_id)
    except (OSError, ValueError):
        notice = fallback or 'Seywo：无法记录整理状态，请检查磁盘空间和写入权限。'
    if notice or fallback:
        output['systemMessage'] = '\n'.join(filter(None, (output.get('systemMessage'), notice or fallback)))
    if output:
        json.dump(output, sys.stdout, ensure_ascii=False)
        sys.stdout.write('\n')
        sys.stdout.flush()


def _emit_receipt(config, chat_id, event, *, context=None, fallback=None):
    from .compact_recovery import delivery
    try:
        inject = event in INJECTION_EVENTS
        with (delivery(config, chat_id, agent=inject) as received,
              maintenance_status.completion_delivery(config, chat_id, agent=inject) as finished):
            output = {}
            user = '\n'.join(filter(None, (received.get('user'), finished.get('user'))))
            if user:
                output['systemMessage'] = user
            text = '\n\n'.join(filter(None, (context, received.get('agent'), finished.get('agent'))))
            if text:
                output['hookSpecificOutput'] = {'hookEventName': event, 'additionalContext': text}
            if output or event != 'Stop':
                _emit_notice(config, chat_id, output=output, fallback=fallback)
    except (OSError, ValueError):
        diagnostic(config, chat_id, event, 'receipt_delivery_failed')


def diagnostic(config, chat_id, event, result):
    """Small per-chat ring. Never persist payloads, paths or exception strings."""
    folder = Path(config['_path']).parent / 'hook-events'
    path = folder / (chat_id + '.json')
    from .locking import file_lock
    try:
        if folder.is_symlink() or path.is_symlink():
            return
        with file_lock(folder / '.lock'):
            rows = (inbox._read(path) or {}).get('events', [])[-31:]
            rows.append(dict(event=event, time=time.time(), chat_id=chat_id, result=result))
            inbox._write_atomic(path, {'events': rows})
    except (OSError, ValueError):
        pass


def recover_current(config, chat_id, transcript, event):
    from .compact_recovery import discover
    from .locking import lifecycle, file_lock
    try:
        if transcript and event == 'PanelOpen':
            _spawn_watcher(config, chat_id, transcript)
        with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
            # Capture a final answer only for a previously deferred native turn.
            # A new recovered marker must not trigger a second unbounded capture.
            found = discover(config, chat_id, transcript) if transcript else {}
            if found.get('excluded'):
                diagnostic(config, chat_id, event, 'skipped_deleted')
                return
            queued = found.get('queued')
            if not queued and event in {'Stop', 'SessionEnd'}:
                # Both hosts may end a chat without delivering Stop. Recover a
                # terminal from the already imported transcript before any
                # host-authoritative Stop capture. With no transcript payload,
                # recover_terminal uses that durable source binding instead.
                from .compact_recovery import recover_terminal
                queued = recover_terminal(config, chat_id, transcript or None)
            if not queued and event == 'Stop':
                queued = inbox.resume_turn(config, chat_id, transcript or None)
            if not queued:
                # Recover a saved delivery whose process exited before spawning.
                if any(item.get('window_id') for item in inbox.pending(config, chat_id)):
                    queued = maintenance_status.read(config, chat_id)['state'] not in {'queued', 'running'}
            if not queued:
                diagnostic(config, chat_id, event, 'skipped_no_work')
                return True
            maintenance_status.safe_record(config, chat_id, 'queued')
        diagnostic(config, chat_id, event, 'queued')
        spawn(Path(config['_path']), chat_id)
        return True
    except (SourceOwnerMismatch, NonHumanSource) as exc:
        diagnostic(config, chat_id, event, 'skipped_foreign' if isinstance(exc, SourceOwnerMismatch) else 'skipped_nonhuman')
        if event == 'Stop' and isinstance(exc, SourceOwnerMismatch):
            print(json.dumps({'systemMessage': OWNER_NOTICE}, ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error):
        diagnostic(config, chat_id, event, 'enqueue_failed')
        maintenance_status.safe_record(config, chat_id, 'failed', error_code='queue_write_failed')
        if event == 'Stop':
            _emit_notice(config, chat_id)


def _entry_trace(event, stage, session_id=None):
    # Until project ownership is established, only the host may collect this.
    # Never include stdin, cwd, transcript paths or arbitrary exception strings.
    trace = {'seywo_hook': event, 'stage': stage}
    if isinstance(session_id, str) and CHAT.fullmatch(session_id):
        trace['session_id'] = session_id
    print(json.dumps(trace), file=sys.stderr, flush=True)


def main() -> int:
    try:
        raw = sys.stdin.read(262144)
        payload = json.loads(raw) if raw.strip() else {}
    except (ValueError, UnicodeError):
        _entry_trace(None, "invalid_payload")
        return 0
    if not isinstance(payload, dict):
        return 0
    event = payload.get("hook_event_name") or ""
    if event not in EVENTS:
        return 0
    chat_id = payload.get("session_id") or ""
    if event in BOUNDARY_EVENTS:
        _entry_trace(event, "entry", chat_id)
    if not isinstance(chat_id, str) or not CHAT.fullmatch(chat_id):
        _entry_trace(event, "invalid_session_id")
        return 0
    transcript = payload.get("transcript_path") or ""
    if transcript and not isinstance(transcript, str):
        _entry_trace(event, "invalid_transcript", chat_id)
        return 0
    nonhuman = False
    if transcript:
        try:
            chat_id = chat_identity(transcript, chat_id)
        except NonHumanSource:
            nonhuman = True
    try:
        config_path = find_config(payload.get("cwd") or os.getcwd(), chat_id=chat_id,
                                  report_unverified=event in BOUNDARY_EVENTS)
    except UnverifiedWorkingDirectory:
        _entry_trace(event, 'unverified_cwd', chat_id)
        print(json.dumps({'systemMessage': 'Seywo：原工作目录已不存在，无法确认本次压缩的项目归属；未写入项目记忆。'}, ensure_ascii=False))
        return 0
    if config_path is None:
        if event in BOUNDARY_EVENTS:
            _entry_trace(event, 'no_project_config', chat_id)
        return 0
    try:
        config = load_config(config_path)
    except (OSError, ValueError):
        _entry_trace(event, 'config_invalid', chat_id)
        maintenance_status.safe_record(config_path, chat_id, 'blocked', error_code='config_invalid')
        _emit_notice(config_path, chat_id)
        return 0
    if (config_path.parent / "disabled").exists() or (config.get("hook") or {}).get(
        "enabled"
    ) is not True:
        if event in BOUNDARY_EVENTS:
            _entry_trace(event, 'hook_disabled', chat_id)
        return 0
    diagnostic(config, chat_id, event, 'received')
    if nonhuman:
        diagnostic(config, chat_id, event, 'skipped_nonhuman')
        return 0
    if event in {'SessionStart', 'SessionEnd'}:
        _spawn_deletion(config_path, settle=event == 'SessionEnd')
    if event in INJECTION_EVENTS:
        # Keep a project-wide observer alive for long-lived chats. The host may
        # omit a later compact Hook, while the transcript remains observable.
        _spawn_project_watcher(config)
    if event == 'SessionEnd':
        # Stop the observer first so only this final shared recovery can queue
        # work. Mira and native Codex use the same transcript-backed path.
        _stop_watcher(config, chat_id)
        recover_current(config, chat_id, transcript, event)
        return 0
    if event == 'SessionStart' and transcript:
        _spawn_watcher(config, chat_id, transcript)
    if event == 'Stop':
        if recover_current(config, chat_id, transcript, event):
            _emit_receipt(config, chat_id, event)
        return 0
    if event in BOUNDARY_EVENTS:
        try:
            from .locking import lifecycle, file_lock
            # Keep queue publication and its visible state in the same ordering
            # as the worker's final check/release of inbox ownership.
            with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
                if event == 'PostCompact' and transcript and Path(transcript).is_file():
                    from .compact_recovery import discover
                    found = discover(config, chat_id, transcript)
                    if found.get('excluded'):
                        diagnostic(config, chat_id, event, 'skipped_deleted')
                        return 0
                    if found.get('has_marker'):
                        if not found['queued']:
                            diagnostic(config, chat_id, event, 'skipped_already_received')
                            _emit_receipt(config, chat_id, event)
                            return 0
                        boundary = {'state': 'pending'}
                    else:
                        boundary = inbox.record(config, chat_id, event, transcript)
                else:
                    boundary = inbox.record(config, chat_id, event, transcript)
                if boundary['state'] == 'excluded':
                    diagnostic(config, chat_id, event, 'skipped_deleted')
                    return 0
                diagnostic(config, chat_id, event, 'queued')
                saved = maintenance_status.safe_record(config, chat_id, 'queued')
        except SourceOwnerMismatch:
            diagnostic(config, chat_id, event, 'skipped_foreign')
            print(json.dumps({'systemMessage': OWNER_NOTICE}, ensure_ascii=False))
            return 0
        except UnsupportedStorage:
            diagnostic(config, chat_id, event, 'enqueue_failed')
            maintenance_status.safe_record(config, chat_id, 'blocked', error_code='storage_schema_unsupported')
            _emit_notice(config, chat_id)
            return 0
        except (OSError, ValueError, sqlite3.Error):
            diagnostic(config, chat_id, event, 'enqueue_failed')
            maintenance_status.safe_record(config, chat_id, 'failed', error_code='queue_write_failed')
            _emit_notice(config, chat_id, fallback='Seywo：本次整理任务无法保存，请检查磁盘空间和写入权限。')
            return 0
        spawn(config_path, chat_id)
        fallback = None if saved else 'Seywo：整理任务已保存，但无法记录状态，请检查磁盘空间和写入权限。'
        if event == 'PostCompact':
            _emit_receipt(config, chat_id, event, fallback=fallback)
        else:
            _emit_notice(config, chat_id, fallback=fallback)
        return 0
    if transcript and Path(transcript).is_file():
        recover_current(config, chat_id, transcript, event)
    prompt = payload.get("prompt") if event == "UserPromptSubmit" else None
    context = resume_context(config_path, chat_id, prompt)
    _emit_receipt(config, chat_id, event, context=context)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        raise SystemExit(0)
