import json
from dataclasses import asdict

from cue_service import encode
from reconciliation.evidence import ObservedResult, ResultState

SCHEMA = '''
CREATE TABLE IF NOT EXISTS observations (
    order_id TEXT PRIMARY KEY REFERENCES cue_orders(order_id),
    evidence TEXT NOT NULL
);
'''


def _decode(row):
    data = json.loads(row['evidence'])
    return ObservedResult(ResultState(data['state']), data['binding'], data['receipt'])


def record_observation(db, order_id, result):
    if not result.final or result.binding['order_id'] != order_id:
        raise ValueError('only verified terminal results can be recorded')
    db.execute('INSERT INTO observations (order_id, evidence) VALUES (?, ?) ON CONFLICT (order_id) DO NOTHING',
               (order_id, encode(asdict(result))))
    return get_observation(db, order_id)


def get_observation(db, order_id):
    row = db.execute('SELECT evidence FROM observations WHERE order_id = ?', (order_id,)).fetchone()
    return None if row is None else _decode(row)


def list_shift_observations(db, shift_id):
    rows = db.execute('SELECT observations.order_id, observations.evidence FROM observations '
                      'JOIN cue_orders USING (order_id) WHERE cue_orders.shift_id = ? ORDER BY observations.rowid',
                      (shift_id,))
    return {row['order_id']: _decode(row) for row in rows}
