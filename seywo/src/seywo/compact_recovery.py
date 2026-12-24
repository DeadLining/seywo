"""Discover complete native compact markers in one verified chat's rollout."""
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re

from . import inbox
from .admission import require_human
from .project_scope import SourceOwnerMismatch
from .dialogue_capture import _CHUNK, _OversizedRecord, TurnEnd
from .locking import file_lock, lifecycle
from .store import Store
from .transcript_slice import TranscriptSlice

# Fast path for ordinary Codex envelopes. An unfamiliar key order takes the
# JSON parser path. Only top-level types count, never markers inside history.
_HEADER = re.compile(rb'^\s*\{\s*(?:"(?:timestamp|ordinal)"\s*:\s*(?:"[\dT:.+Z-]+"|\d+)\s*,\s*)*"type"\s*:\s*"([\w-]+)"')
_FIELDS = {'type': True, 'timestamp': True, 'payload': {'window_id': True, 'window_number': True}}


def _markers(handle):
    while first := handle.readline(_CHUNK):
        header = _HEADER.match(first)
        if header and header[1] not in {b'compacted', b'session_meta'}:
            while first and not first.endswith(b'\n'):
                first = handle.readline(_CHUNK)
            if not first:
                break
            yield handle.tell(), None
            continue
        row, _, sha, complete = _OversizedRecord(handle, first).record(_FIELDS)
        if not complete:
            break
        end = handle.tell()
        if isinstance(row, dict) and row.get('type') == 'session_meta':
            raise SourceOwnerMismatch('multiple session identities')
        marker = None
        if isinstance(row, dict) and row.get('type') == 'compacted':
            stamp = datetime.fromisoformat(row.get('timestamp') or '')
            if stamp.tzinfo is None:
                raise ValueError('compact_timestamp_missing_zone')
            payload = row.get('payload') or {}
            window = payload.get('window_id') or sha
            if not isinstance(window, str) or not re.fullmatch(r'[\w-]{1,128}', window):
                raise ValueError('compact_window_invalid')
            marker = dict(window_id=window, window_number=payload.get('window_number'),
                          timestamp=stamp.isoformat(), time=stamp.timestamp(), end=end, sha=sha)
        yield end, marker


def _boundaries(handle, epoch):
    # Every capture is a prefix. A single capture covers all the compacts that
    # predate activation, including when no newer PostCompact has arrived yet.
    historical = None
    for end, marker in _markers(handle):
        if marker and marker['time'] < epoch:
            historical = marker
            marker = None
        elif marker:
            historical = None
        yield end, marker
    if historical:
        yield end, historical


def _guard(handle, offset):
    handle.seek(max(0, offset - 256))
    return hashlib.sha256(handle.read(min(offset, 256))).hexdigest()


def _committed(store, chat, marker):
    row = store.db.execute('SELECT cursor_json FROM delta_progress WHERE chat_id=?', (chat,)).fetchone()
    if not row or not (cursor := json.loads(row[0])):
        return False
    return store.db.execute(
        "SELECT 1 FROM current_sources WHERE chat_id=? AND (ordinal,record_no)<=(?,?) "
        "AND byte_end=? AND kind='compacted' AND raw_sha256=? LIMIT 1",
        (chat, *cursor, marker['end'], marker['sha'])).fetchone() is not None


def _cursor_path(config, chat):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', chat):
        raise ValueError('chat_identity_unresolved')
    path = Path(config['_path']).parent / 'compact-cursors' / f'{chat}.json'
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError('invalid_cursor_path')
    return path


@contextmanager
def delivery(config, chat, *, agent):
    """Acknowledge each audience only after its Hook output has been flushed."""
    path = _cursor_path(config, chat)
    if not path.is_file():
        yield {}
        return
    with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
        state = inbox._read(path) or {}
        counts = state.get('undelivered', {})
        notices = {}
        for audience in (('user', 'agent') if agent else ('user',)):
            count = counts.get(audience, 0)
            if count:
                notices[audience] = ('Seywo 已收到本次压缩记录。' if count == 1
                                     else f'Seywo 已收到 {count} 次压缩记录。')
        yield notices
        if notices:
            for audience in notices:
                counts.pop(audience)
            inbox._write_atomic(path, state)


def _scan(config, chat, source, *, save):
    root = Path(config['_path']).parent
    result = {'pending': [], 'queued': False, 'has_marker': False}
    if config.get('hook', {}).get('enabled') is not True or (root / 'disabled').exists():
        return result
    path = _cursor_path(config, chat)
    previous = inbox._read(path) or {}
    seen = set(previous.get('windows', []))
    counts = previous.get('undelivered', {}).copy()
    # Older enabled projects have no explicit activation timestamp. Their
    # initialization lock survives subsequent atomic config replacements.
    epoch = config.get('hook_enabled_at')
    if epoch is None:
        epoch = (root / '.init.lock').stat().st_mtime
    with Store(config, read_only=True) as store, source.open('rb') as handle:
        first = handle.readline(1024 * 1024)
        row = json.loads(first)
        meta = row.get('payload') if isinstance(row, dict) and row.get('type') == 'session_meta' else None
        if not isinstance(meta, dict) or meta.get('id') != chat or not first.endswith(b'\n'):
            raise SourceOwnerMismatch('chat_identity_unresolved')
        require_human(meta)
        store._require_source_owner(meta)
        if store.chat_deleted(chat):
            return {**result, 'excluded': True}
        stat = os.fstat(handle.fileno())
        identity = [str(source.resolve()), stat.st_dev, stat.st_ino]
        offset = previous.get('offset', 0)
        legacy_skipped_history = previous.get('floor') and not seen
        # A rewrite of the same-length file can retain its final bytes.
        rewritten = stat.st_size == offset and stat.st_mtime_ns != previous.get('mtime')
        if (legacy_skipped_history or rewritten or previous.get('file') != identity or offset > stat.st_size
                or previous.get('guard') != _guard(handle, offset)):
            offset = len(first)
        elif previous.get('latest'):
            result['has_marker'] = True
        handle.seek(offset)
        scanned = TranscriptSlice(handle, stat.st_size)
        for end, marker in _boundaries(scanned, epoch):
            if marker:
                result['has_marker'] = True
                window = marker['window_id']
                if window not in seen:
                    existing = inbox.window_receipt(config, chat, window)
                    # Upgrade path: a previous worker may have already committed the
                    # exact native marker without a window-keyed inbox receipt.
                    published = not existing and _committed(store, chat, marker)
                    if not existing and not published:
                        result['pending'].append({k: marker[k] for k in ('window_id', 'window_number', 'timestamp')})
                        if save:
                            item = inbox.record(config, chat, 'PostCompact', str(source), marker=marker)
                            if item['state'] == 'excluded':
                                return {**result, 'excluded': True}
                            result['queued'] = True
                    elif existing and existing['state'] == 'pending':
                        result['queued'] = True
                    if save and not published:
                        # Both fresh and replayed window receipts have a frozen capture.
                        for audience in ('user', 'agent'):
                            counts[audience] = counts.get(audience, 0) + 1
                    seen.add(window)
            offset = end
        state = dict(file=identity, offset=offset, mtime=stat.st_mtime_ns, guard=_guard(handle, offset),
                     windows=sorted(seen), undelivered=counts, latest=result['has_marker'])
        if save and previous != state:
            scanned.verify(source, stat)
            path.parent.mkdir(exist_ok=True)
            inbox._write_atomic(path, state)
    return result


def preview(config, chat, source):
    return {'chat_id': chat, 'pending': _scan(config, chat, Path(source), save=False)['pending'], 'model_calls': 0}


def recover_terminal(config, chat, source=None):
    """Under the inbox lock, extend a deferred capture only to its own terminal.

    Stop can be absent (abort), or precede the import of a recovered marker.
    Never use a later live EOF as the boundary for that earlier compact.
    """
    with Store(config, read_only=True) as store:
        last = store.db.execute(
            'SELECT c.turn_id,c.byte_end,c.raw_sha256,c.reason,m.transcript,c.ordinal,c.record_no '
            'FROM current_sources c JOIN compact_streams m ON m.segment_id=c.segment_id '
            'WHERE c.chat_id=? ORDER BY c.ordinal DESC,c.record_no DESC LIMIT 1', (chat,)).fetchone()
        if last and not last['turn_id']:
            # A compact/unsupported record may itself have no ID even though
            # this same immutable capture already established its native turn.
            # Only inherit backwards inside that capture, never across it.
            previous = store.db.execute(
                'SELECT turn_id FROM current_sources WHERE chat_id=? AND ordinal=? '
                'AND record_no<? AND turn_id IS NOT NULL ORDER BY record_no DESC LIMIT 1',
                (chat, last['ordinal'], last['record_no'])).fetchone()
            if previous:
                last = dict(last) | {'turn_id': previous['turn_id']}
    if not last or not last['turn_id'] or last['reason'] == 'unterminated_record':
        return False
    path = Path(last['transcript'])
    if source is not None and Path(source) != path:
        return False
    if not any(item.get('imported_cursor') == [last['ordinal'], last['record_no']]
               and item.get('transcript') == str(path) for item in inbox._open_for(config, chat)):
        return False
    fields = {'type': True, 'payload': {'type': True, 'turn_id': True}}
    with path.open('rb') as handle:
        handle.seek(last['byte_end'])
        tail = TranscriptSlice(handle, os.fstat(handle.fileno()).st_size)
        while first := tail.readline(_CHUNK):
            row, _, sha, complete = _OversizedRecord(tail, first).record(fields)
            if not complete or not isinstance(row, dict):
                break
            kind = row.get('type')
            if kind in ('session_meta', 'compacted'):
                break
            if kind not in ('event_msg', 'turn_context'):
                continue
            payload = row.get('payload')
            if not isinstance(payload, dict) or payload.get('turn_id') not in (None, last['turn_id']):
                break
            event = payload.get('type')
            if kind == 'event_msg' and event in ('task_complete', 'turn_aborted'):
                if not payload.get('turn_id'):
                    break
                end = TurnEnd(tail.tell(), sha, last['turn_id'], (last['byte_end'], last['raw_sha256']))
                saved = inbox._record(config, chat, 'Stop', str(path), turn_end=end)
                return saved['state'] == 'pending'
    return False


def discover(config, chat, source):
    with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
        found = _scan(config, chat, Path(source), save=True)
        if not found.get('queued') and not found.get('excluded') and config.get('hook', {}).get('enabled'):
            from . import maintenance_status
            status = maintenance_status._load(maintenance_status._path(config, chat))
            if status.get('error_code') == 'awaiting_turn_complete' and not (Path(config['_path']).parent / 'disabled').exists():
                found['queued'] = recover_terminal(config, chat, source)
        return found
