"""Explicit local retry scheduling. The app action never waits for a model."""
import json
from contextlib import closing
from pathlib import Path

from . import inbox, maintenance_status, chat_settings
from .locking import file_lock, lifecycle
from .project_scope import SourceOwnerMismatch
from .store import Store


def retry(config, chat_id):
    from .hook import spawn
    # Serialize button clicks with Hook queue publication and worker completion.
    with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
        with Store(config, read_only=True) as store:
            current = maintenance_status.read(config, chat_id, db=store.db)
        if not current['retryable']:
            return {'accepted': False, 'maintenance': current, 'model_calls': 0}
        if current['retry_capture']:
            try:
                inbox.resume_turn(config, chat_id)
            except (OSError, ValueError) as exc:
                code = exc.code if isinstance(exc, SourceOwnerMismatch) else (
                    'source_missing' if isinstance(exc, OSError) else maintenance_status.safe_code(str(exc)))
                maintenance_status.safe_record(config, chat_id, 'failed', error_code=code, retry_capture=True)
                return {'accepted': False, 'maintenance': maintenance_status.read(config, chat_id), 'model_calls': 0}
        failed = inbox.failed(config, chat_id)
        for item in failed:
            inbox.retry(config, item)
        saved = maintenance_status.safe_record(config, chat_id, 'queued')
        if not saved:
            return {'accepted': False, 'retried': len(failed), 'maintenance': {**current, 'state': 'failed',
                    'title': '无法开始重试', 'message': maintenance_status.REASONS['status_unavailable']},
                    'model_calls': 0}
        accepted = spawn(Path(config['_path']), chat_id, not chat_settings.enabled(config, chat_id))
        return {'accepted': bool(accepted), 'retried': len(failed), 'maintenance': maintenance_status.read(config, chat_id),
                'model_calls': 0}


def _has_dialogue(db, chat_id):
    progress = db.execute('SELECT cursor_json FROM delta_progress WHERE chat_id=?', (chat_id,)).fetchone()
    cursor = json.loads(progress[0]) if progress else None
    return db.execute(
        """SELECT 1 FROM current_sources WHERE chat_id=? AND (ordinal,record_no) > (?,?)
           AND kind='message' AND role IN ('user','assistant') AND (channel IS NULL OR channel='final')
           AND state NOT IN ('excluded_mechanical','unavailable') AND reason IS NOT 'host_envelope_needs_adapter'
           LIMIT 1""", (chat_id, *(cursor or (-1, -1)))).fetchone() is not None


def _skip_history(store, config, chat_id, source):
    from . import compact_schema
    from .compact_pipeline import _import_owned
    from .narrative import Narrative

    # Keep searchable sources and the published narrative. Only move the model's
    # starting point, including frozen windows that haven't been imported yet.
    inbox.reclaim(config, chat_id)
    for item in inbox.pending(config, chat_id):
        claimed = inbox.claim(config, item)
        if not claimed or not _import_owned(store, config, chat_id, claimed):
            raise ValueError('source_capture_failed')
    if source:
        store.import_compact(Path(source), chat_id, str(source), dialogue=True)
    end = store.db.execute('SELECT ordinal,record_no FROM current_sources WHERE chat_id=? '
                           'ORDER BY ordinal DESC,record_no DESC LIMIT 1', (chat_id,)).fetchone()
    if not end:
        raise ValueError('missing_start_boundary')
    cursor = list(end)
    with store._transaction():
        compact_schema.setup(store.db)
        store.db.execute('INSERT INTO compact_start_floor VALUES(?,?,?) ON CONFLICT(chat_id) DO UPDATE SET '
                         'ordinal=excluded.ordinal, record_no=excluded.record_no', (chat_id, *cursor))
        store.db.execute('INSERT INTO delta_progress VALUES(?,?,?,0) ON CONFLICT(chat_id) DO UPDATE SET '
                         'cursor_json=excluded.cursor_json',
                         (chat_id, json.dumps(cursor), Narrative(store)._head(chat_id)[0]))
    inbox.settle_imported(config, chat_id, cursor)


def _prepare_start(config, chat_id, action, source):
    from . import hook, watcher
    with Store(config) as store:
        pending = inbox._open_for(config, chat_id) + inbox.failed(config, chat_id)
        if not source:
            stream = store.db.execute('SELECT m.transcript FROM compact_streams m JOIN source_segments s '
                                      'ON m.segment_id=s.id WHERE m.chat_id=? ORDER BY s.ordinal DESC LIMIT 1',
                                      (chat_id,)).fetchone()
            path = pending[-1]['transcript'] if pending else stream[0] if stream else None
            if path and Path(path).is_file():
                source = path
        if source:
            if hook.chat_identity(str(source), '') != chat_id:
                raise ValueError('chat_identity_unresolved')
            if action != 'future':
                watcher.capture_idle(config, chat_id, Path(source))
                if not pending and not inbox._open_for(config, chat_id):
                    store.import_compact(Path(source), chat_id, str(source), dialogue=True)
        if action == 'start' and (pending or inbox._open_for(config, chat_id) or _has_dialogue(store.db, chat_id)):
            return False
        for item in inbox.failed(config, chat_id):
            inbox.retry(config, item)
        if action == 'future':
            _skip_history(store, config, chat_id, source)
        return True


def configure(config, chat_id, action, model='', source=None, reasoning_effort='auto'):
    from . import hook, maintain
    accepted, choice = True, False
    with lifecycle(config), file_lock(inbox.root(config) / '.lock'):
        if action not in ('start', 'backfill', 'future'):
            chat_settings.save(config, chat_id, action, model, reasoning_effort)
        elif not chat_settings.enabled(config, chat_id):
            if not config.get('hook', {}).get('enabled') or (Path(config['_path']).parent / 'disabled').exists():
                raise ValueError('project_disabled')
            lease = maintain._lock(config, chat_id)
            if not lease:
                raise ValueError('maintenance_busy')
            with closing(lease):
                choice = not _prepare_start(config, chat_id, action, source)
            accepted = not choice
            if accepted:
                chat_settings.save(config, chat_id, 'start')
                maintenance_status.record(config, chat_id, 'idle' if action == 'future' else 'queued')
                if action != 'future':
                    accepted = hook.spawn(Path(config['_path']), chat_id)
    return dict(accepted=accepted, choice_required=choice, maintenance=maintenance_status.read(config, chat_id),
                model_calls=0)
