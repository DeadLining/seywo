"""Watch one active transcript for compact boundaries missed by the host Hook."""
from pathlib import Path
import time

from .compact_recovery import discover
from .config import load_config
from .plugin_context import _open_catalog
from .hook import diagnostic, spawn
from .runtime_platform import FileLease
from . import inbox, maintenance_status

POLL_INTERVAL = 1.0
MAX_IDLE = 6 * 60 * 60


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
                idle_since = time.monotonic()
                if found.get('excluded'):
                    return False
                if found.get('queued'):
                    maintenance_status.safe_record(config, chat, 'queued')
                    diagnostic(config, chat, 'Watcher', 'queued')
                    spawn(Path(config['_path']), chat)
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
        idle_since = time.monotonic()
        while time.monotonic() - idle_since < max_idle:
            if lock_path.with_suffix('.stop').exists():
                return True
            changed = False
            for chat, transcript in _project_transcripts(config):
                try:
                    fingerprint = _fingerprint(transcript)
                except OSError:
                    continue
                if fingerprints.get(chat) == fingerprint:
                    continue
                try:
                    found = discover(config, chat, transcript)
                except (OSError, ValueError):
                    continue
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
