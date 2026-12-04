"""Human checkmarks on the chat queue, versioned independently of model claims."""
import json

from .narrative import Narrative
from .store import encode


ACTOR = 'seywo-panel:queue'


def queue_ids(doc, marks):
    overview = doc['overview']
    return dict.fromkeys([*overview['next_step_ids'], *overview['open_question_ids'], *marks])


def checkmarks(db, chat_id, revision):
    # Overlay user choices on the pinned narrative. Compact may reclassify an
    # item, but publishing a new summary cannot erase a user's checkbox.
    marks = {}
    for (payload,) in db.execute('SELECT patch_json FROM narrative_overrides '
                                 'WHERE chat_id=? AND actor=? AND revision<=? ORDER BY revision',
                                 (chat_id, ACTOR, revision)):
        patch = json.loads(payload)['patch']
        if patch['entity'] == 'queue':
            marks[patch['id']] = patch['fields']['resolved']
    return marks


def toggle_queue(store, *, chat_id, item_id, resolved, base_version, override_revision):
    if type(resolved) is not bool:
        raise ValueError('invalid_queue_state')
    if type(base_version) is not int or type(override_revision) is not int:
        raise ValueError('invalid_edit_version')
    db = store.db
    narrative = Narrative(store)
    with db:
        db.execute('BEGIN IMMEDIATE')
        store.require_human_chat(chat_id)
        if narrative._head(chat_id) != (base_version, override_revision):
            raise ValueError('narrative_version_conflict')
        doc = narrative._body(chat_id, base_version)
        item = next((i for i in doc['items'] if i['id'] == item_id and not i.get('hidden')), None)
        marks = checkmarks(db, chat_id, override_revision)
        if item is None or item_id not in queue_ids(doc, marks):
            raise ValueError('invalid_queue_item')
        if marks.get(item_id, item.get('status') == 'resolved') != resolved:
            # Reuse the narrative's audit log, deletion lifecycle and CAS. No
            # model field is locked or marked as an independently verified result.
            patch = {'entity': 'queue', 'id': item_id, 'fields': {'resolved': resolved}}
            heads = db.execute('SELECT source_heads FROM narrative_versions WHERE chat_id=? AND version=?',
                               (chat_id, base_version)).fetchone()[0]
            override_revision += 1
            base_version += 1
            db.execute('INSERT INTO narrative_overrides VALUES(?,?,?,?,?)', (chat_id, override_revision,
                       ACTOR, encode({'patch': patch, 'locks': []}), narrative.clock()))
            narrative._write(chat_id, base_version, override_revision, doc, heads, origin='manual')
    return {'version': base_version, 'override_revision': override_revision, 'model_calls': 0}
