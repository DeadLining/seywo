"""Watch one active transcript for compact boundaries missed by the host Hook."""
from pathlib import Path
import sqlite3
import time

from .compact_recovery import discover
from .config import load_config
from .plugin_context import _open_catalog
from .hook import diagnostic, spawn
from .runtime_platform import FileLease
from . import inbox, maintenance_status

POLL_INTERVAL = 1.0
MAX_IDLE = 6 * 60 * 60
TAIL_IDLE = 15 * 60


def capture_idle(config, chat, path):
    """Freeze only a verified native terminal; never use an idle EOF as a Stop."""
    from .dialogue_capture import _CHUNK, _OversizedRecord, TurnEnd
    from .locking import lifecycle, file_lock
    from .store import Store
    if not config.get('hook', {}).get('enabled') or (Path(config['_path']).parent / 'disabled').exists():
        return False
    fields = {'type': True, 'payload': {'type': True, 'turn_id': True}}
    boundary = None
    before = _fingerprint(path)
    with Path(path).open('rb') as handle:
        # The common case is a terminal in the last few records. Never read an
        # unbounded line or parse an entire long rollout under the inbox lock.
        if before[2] > 1024 * 1024:
            handle.seek(before[2] - 1024 * 1024)
            handle.readline(1024 * 1024)
        while first := handle.readline(_CHUNK):
            row, _, sha, complete = _OversizedRecord(handle, first).record(fields)
            if not complete or not isinstance(row, dict):
                return False
            payload = row.get('payload') or {}
            if row.get('type') == 'compacted':
                boundary = None
            if row.get('type') == 'event_msg' and isinstance(payload, dict):
                if payload.get('type') in ('task_started', 'turn_aborted'):
                    boundary = None
                if payload.get('type') == 'task_complete' and payload.get('turn_id'):
                    boundary = TurnEnd(handle.tell(), sha, payload['turn_id'], (handle.tell(), sha))
    if not boundary:
        return False
    with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
        if _fingerprint(path) != before:
            return False
        with Store(config, read_only=True) as store:
            if store.db.execute('SELECT 1 FROM current_sources WHERE chat_id=? AND byte_end=? AND raw_sha256=?',
                                (chat, boundary.end, boundary.sha)).fetchone():
                return False
        return inbox._record(config, chat, 'Stop', str(path), turn_end=boundary)['state'] == 'pending'


def _idle(config, chat, path):
    try:
        if capture_idle(config, chat, path):
            maintenance_status.safe_record(config, chat, 'queued')
            spawn(Path(config['_path']), chat)
    except (OSError, ValueError, sqlite3.Error):
        diagnostic(config, chat, 'Watcher', 'idle_capture_failed')


def _project_tick(config):
    from .hook import _spawn_runtime
    from .progress import due
    try:
        if due(config):
            with FileLease(Path(config['_path']).parent / 'progress.lock') as lock:
                if not lock.acquire(blocking=False):
                    return
            _spawn_runtime('seywo.progress', Path(config['_path']))
    except (OSError, ValueError, sqlite3.Error):
        # Optional project work must never terminate the compact observer.
        return


def _fingerprint(path):
    stat = Path(path).stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _project_transcripts(config):
    root = str(Path(config['project_root']).resolve())
    try:
        with _open_catalog() as db:
            rows = db.execute('SELECT id,rollout_path FROM threads WHERE cwd=?', (root,))
            return [(chat, Path(path)) for chat, path in rows
                    if isinstance(chat, str) and isinstance(path, str) and Path(path).is_file()]
    except (OSError, ValueError):
        return []


def run(config, chat, transcript, *, max_idle=MAX_IDLE):
    config = load_config(Path(config)) if not isinstance(config, dict) else config
    path = Path(transcript)
    if not path.is_file():
        return False
    lock_path = Path(config['_path']).parent / 'watchers' / f'{chat}.lock'
    lock_path.parent.mkdir(exist_ok=True)
    lease = FileLease(lock_path)
    if not lease.acquire(blocking=False):
        lease.close()
        return False
    try:
        last = None
        checked = False
        idle_since = time.monotonic()
        while time.monotonic() - idle_since < max_idle:
            if lock_path.with_suffix('.stop').exists():
                return True
            try:
                current = _fingerprint(path)
            except OSError:
                return False
            if current != last:
                try:
                    found = discover(config, chat, path)
                except (OSError, ValueError):
                    # Keep the old fingerprint so the next poll retries the same
                    # boundary after a concurrent append or temporary read error.
                    time.sleep(POLL_INTERVAL)
                    continue
                last = current
                checked = False
                idle_since = time.monotonic()
                if found.get('excluded'):
                    return False
                if found.get('queued'):
                    maintenance_status.safe_record(config, chat, 'queued')
                    diagnostic(config, chat, 'Watcher', 'queued')
                    spawn(Path(config['_path']), chat)
            elif not checked and time.monotonic() - idle_since >= TAIL_IDLE:
                _idle(config, chat, path)
                checked = True
            time.sleep(POLL_INTERVAL)
        return True
    finally:
        lease.close()


def run_project(config, *, max_idle=MAX_IDLE):
    config = load_config(Path(config)) if not isinstance(config, dict) else config
    lock_path = Path(config['_path']).parent / 'watchers' / 'project.lock'
    lock_path.parent.mkdir(exist_ok=True)
    lease = FileLease(lock_path)
    if not lease.acquire(blocking=False):
        lease.close()
        return False
    try:
        fingerprints = {}
        tails = {}
        idle_since = time.monotonic()
        next_check = idle_since + 15
        started = time.time_ns()
        while time.monotonic() - idle_since < max_idle:
            if lock_path.with_suffix('.stop').exists():
                return True
            changed = False
            now = time.monotonic()
            if now >= next_check:
                _project_tick(config)
                next_check = now + 20
            for chat, transcript in _project_transcripts(config):
                try:
                    fingerprint = _fingerprint(transcript)
                except OSError:
                    continue
                if fingerprints.get(chat) == fingerprint:
                    if chat in tails and now >= tails[chat]:
                        _idle(config, chat, transcript)
                        del tails[chat]
                    continue
                try:
                    found = discover(config, chat, transcript)
                except (OSError, ValueError):
                    continue
                if not found.get('excluded') and (chat in fingerprints or fingerprint[-1] >= started):
                    tails[chat] = now + TAIL_IDLE
                fingerprints[chat] = fingerprint
                changed = True
                if found.get('excluded'):
                    continue
                if found.get('queued'):
                    maintenance_status.safe_record(config, chat, 'queued')
                    diagnostic(config, chat, 'Watcher', 'queued')
                    spawn(Path(config['_path']), chat)
            if changed:
                idle_since = time.monotonic()
            time.sleep(POLL_INTERVAL)
        return True
    finally:
        lease.close()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(prog='seywo.watcher')
    parser.add_argument('--config', required=True)
    parser.add_argument('--chat')
    parser.add_argument('--transcript')
    parser.add_argument('--project-watch', action='store_true')
    args = parser.parse_args()
    if args.project_watch:
        run_project(args.config)
    elif args.chat and args.transcript:
        run(args.config, args.chat, args.transcript)
    else:
        parser.error('--chat and --transcript are required without --project-watch')
