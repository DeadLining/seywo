"""Per-chat opt-in, outside project files. No credentials are copied."""
import hashlib
from pathlib import Path

from . import settings
from .locking import file_lock
from .codex_runtime import validate_reasoning_effort


def _path(config, chat, create=False):
    path = Path(config['_path'] if isinstance(config, dict) else config).resolve()
    key = hashlib.sha256(f'{path}\0{chat}'.encode()).hexdigest()
    return settings._state(create=create) / f'chat-{key}.json'


def read(config, chat):
    default = dict(enabled=False, model='', backend='')
    try:
        value = settings._private_json(_path(config, chat))
        if (type(value.get('enabled')) is bool and value.get('backend') in ('', 'codex', 'responses')
                and isinstance(value.get('model'), str)):
            default.update({k: value[k] for k in default})
            if value.get('reasoning_effort') is not None:
                default['reasoning_effort'] = validate_reasoning_effort(value['reasoning_effort'])
    except (ValueError, OSError):
        pass
    return default


def enabled(config, chat):
    return read(config, chat)['enabled']


def save(config, chat, action, model='', reasoning_effort='auto'):
    path = _path(config, chat, create=True)
    with file_lock(path.with_suffix('.lock')):
        prefs = read(config, chat)
        if action == 'model':
            model = model.strip()
            if len(model) > 200 or (model and not model.isprintable()):
                raise ValueError('invalid_model_selection')
            backend = (prefs['backend'] or _default()['backend']) if model else ''
            prefs.update(model=model, backend=backend)
            prefs.pop('reasoning_effort', None)
            if backend == 'codex':
                prefs['reasoning_effort'] = validate_reasoning_effort(reasoning_effort)
        elif action in ('start', 'stop'):
            prefs['enabled'] = action == 'start'
        else:
            raise ValueError('invalid_chat_action')
        settings._write_json(path, prefs)
    return prefs


def _default():
    # Displaying the switch never needs to decrypt a provider key.
    data = settings._read_settings(settings._state())
    runtime = data['model_runtime']
    if runtime['backend'] == 'codex':
        from .codex_transport import DEFAULT_MODEL
        return dict(model=runtime.get('model') or DEFAULT_MODEL, backend='codex',
                    reasoning_effort=runtime.get('reasoning_effort', 'auto'))
    return dict(model=(data.get('provider') or {}).get('model', ''), backend='responses')


def panel_status(config, chat, status):
    prefs = read(config, chat)
    provider = {}
    try:
        provider = _default()
        prefs.update(effective_model=prefs['model'] or provider['model'], source=prefs['backend'] or provider['backend'], default_source=provider['backend'])
    except (OSError, ValueError):
        prefs.update(effective_model=prefs['model'], source=prefs['backend'])
    if prefs['source'] == 'codex':
        prefs.setdefault('reasoning_effort', provider.get('reasoning_effort', 'auto'))
    if not prefs['enabled'] and status['state'] in ('running', 'queued', 'interrupted'):
        status = dict(status, state='idle', title='整理已关闭', message='', waiting_for_turn=False, retryable=False)
    return dict(status, chat_settings=prefs)
