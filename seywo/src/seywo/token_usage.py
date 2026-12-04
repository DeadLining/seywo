"""Project-local counters; one row per chat, independent of compact receipt pruning."""

_TABLE = 'chat_token_usage'
# Only provider-reported understanding usage is spend. Reservations are budgets.
_ATTEMPTS = """SELECT j.chat_id, a.input_tokens, a.output_tokens, 0
    FROM understanding_attempts a JOIN understanding_jobs j ON j.id=a.job_id
    WHERE a.usage_kind='reported_usage'"""
_RECEIPTS = """SELECT chat_id, coalesce(input_tokens,0), coalesce(output_tokens,0), 0
    FROM compact_batches"""
_ADD = """INSERT INTO chat_token_usage VALUES(?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET
    inputs=inputs+excluded.inputs, outputs=outputs+excluded.outputs,
    unreported=unreported+excluded.unreported"""


def _exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _ensure(db):
    if _exists(db, _TABLE):
        return
    db.execute('CREATE TABLE chat_token_usage(chat_id TEXT PRIMARY KEY, inputs INTEGER NOT NULL, '
               'outputs INTEGER NOT NULL, unreported INTEGER NOT NULL)')
    if _exists(db, 'compact_batches'):
        db.execute('INSERT INTO chat_token_usage SELECT chat_id, coalesce(sum(input_tokens),0), '
                   'coalesce(sum(output_tokens),0), 0 FROM compact_batches GROUP BY chat_id')


def record(db, chat_id, result):
    if not result.get('model_calls', 1):
        return
    usage = result.get('usage') or {}
    reported = all(type(usage.get(k)) is int and 0 <= usage[k] < 2**63 for k in ('input_tokens', 'output_tokens'))
    counts = (usage['input_tokens'], usage['output_tokens'], 0) if reported else (0, 0, 1)
    with db:
        db.execute('BEGIN IMMEDIATE')
        _ensure(db)
        # A long-running probe may return after its chat was deleted.
        if chat_id and db.execute('SELECT 1 FROM tombstones WHERE chat_id=?', (chat_id,)).fetchone():
            chat_id = None
        db.execute(_ADD, (chat_id or '', *counts))


def totals(db, chat_id):
    sources = [_ATTEMPTS]
    if _exists(db, _TABLE):
        sources.append('SELECT chat_id,inputs,outputs,unreported FROM chat_token_usage')
    elif _exists(db, 'compact_batches'):
        sources.append(_RECEIPTS)
    rows = db.execute('WITH usage(chat_id,i,o,u) AS (' + ' UNION ALL '.join(sources) + ') '
                      'SELECT coalesce(sum(i+o),0), coalesce(sum(u),0), '
                      'coalesce(sum(CASE WHEN chat_id=? THEN i+o END),0), '
                      'coalesce(sum(CASE WHEN chat_id=? THEN u END),0) FROM usage', (chat_id, chat_id)).fetchone()
    return {'project': {'total': rows[0], 'unreported': rows[1]},
            'chat': {'total': rows[2], 'unreported': rows[3]} if chat_id else None}


def has_chat_usage(db, chat_id):
    return _exists(db, _TABLE) and db.execute('SELECT 1 FROM chat_token_usage WHERE chat_id=?',
                                              (chat_id,)).fetchone() is not None


def forget_chat(db, chat_id):
    """Keep incurred project spend but remove its chat identity before cascading deletion."""
    _ensure(db)
    row = db.execute('SELECT coalesce(sum(input_tokens),0),coalesce(sum(output_tokens),0) '
                     'FROM understanding_attempts WHERE usage_kind=\'reported_usage\' AND job_id IN '
                     '(SELECT id FROM understanding_jobs WHERE chat_id=?)', (chat_id,)).fetchone()
    counts = db.execute('SELECT inputs,outputs,unreported FROM chat_token_usage WHERE chat_id=?', (chat_id,)).fetchone() or (0, 0, 0)
    if any(row) or any(counts):
        db.execute(_ADD, ('', row[0]+counts[0], row[1]+counts[1], counts[2]))
    db.execute('DELETE FROM chat_token_usage WHERE chat_id=?', (chat_id,))
