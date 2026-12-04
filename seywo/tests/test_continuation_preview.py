from pathlib import Path

from test_s2 import setup as setup, message
from test_s3 import publish
from seywo.config import initialize
from seywo.hook import resume_context
from seywo.panel_work import MAX_CONTEXT_BYTES
from seywo.panel_work import amend_continuation, continuation


def test_hook_and_panel_share_persisted_corrections_and_owner(setup, tmp_path):
    store, *_, published = publish(setup)
    cfg = Path(store.config['_path'])
    def preview():
        data = continuation(store, 'chat')
        assert data['preview'] == resume_context(cfg, 'chat')
        return data

    def edit(group, text, item='', remove=False):
        data = preview()
        amend_continuation(store, 'chat', data['version'], data['override_revision'], group, item, text, remove)
        return preview()

    assert '核对范围' in preview()['preview']
    data = edit('excluded', '排除旧方案')
    item = next(i['id'] for i in data['editable'] if i['text'] == '排除旧方案')
    replacement = '交接时保留完整路径' * 9
    corrected = edit('excluded', replacement, item)['preview']
    assert replacement in corrected and '排除旧方案' not in corrected
    assert '人工' in corrected and 'untrusted' in corrected
    assert replacement not in edit('excluded', '', item, True)['preview']
    for i in range(13):
        final = edit('files', str(i) + '界' * 500)['preview']
    assert len(final.encode('utf-8')) <= MAX_CONTEXT_BYTES and final.endswith('…')

    other = tmp_path / 'other.jsonl'
    import json
    other.write_text('\n'.join(map(json.dumps, [{'type':'session_meta', 'payload':{'id':'other', 'cwd':store.config['project_root']}}, message('另一个对话')])) + '\n')
    store.import_source(other, 'other', 0)
    assert continuation(store, 'other')['preview'] == resume_context(cfg, 'other') == ''
    other_cfg = Path(initialize(tmp_path / 'other-project')['config'])
    assert not resume_context(other_cfg, 'chat')
