import json
from dataclasses import dataclass

from cue_service import Problem, encode, fields, text, transaction
from terminal.receipts import BINDING_FIELDS, append_receipt, get_receipt

SCHEMA = '''
CREATE TABLE IF NOT EXISTS dispositions (
    order_id TEXT PRIMARY KEY,
    binding TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('waiting', 'rang', 'retired')),
    received INTEGER NOT NULL CHECK (received IN (0, 1)),
    CHECK (received = 1 OR state = 'retired')
);
'''


@dataclass(frozen=True)
class OrderDisposition:
    binding: dict
    state: str
    received: bool

    def result(self, db):
        receipt = get_receipt(db, self.binding['order_id']) if self.state == 'rang' else None
        return {'state': self.state, 'order_id': self.binding['order_id'],
                'terminal_id': self.binding['terminal_id'], 'binding': self.binding,
                'receipt': None if receipt is None else receipt.payload()}


def get_disposition(db, order_id):
    row = db.execute('SELECT binding, state, received FROM dispositions WHERE order_id = ?', (order_id,)).fetchone()
    if row is None:
        return None
    return OrderDisposition(json.loads(row['binding']), row['state'], bool(row['received']))


def check_binding(binding, terminal_id):
    values = fields(binding, *BINDING_FIELDS)
    checked = {key: text(value, key) for key, value in zip(BINDING_FIELDS, values)}
    if checked['terminal_id'] != terminal_id:
        raise Problem(409, 'wrong_terminal', checked['order_id'])
    return checked


def _existing(db, binding):
    disposition = get_disposition(db, binding['order_id'])
    if disposition is not None and disposition.binding != binding:
        raise Problem(409, 'order_binding_mismatch', binding['order_id'])
    return disposition


def register_delivery(db, binding):
    existing = _existing(db, binding)
    if existing is not None:
        return existing
    db.execute("INSERT INTO dispositions VALUES (?, ?, 'waiting', 1)", (binding['order_id'], encode(binding)))
    return OrderDisposition(binding, 'waiting', True)


def retire_order(db, terminal_id, envelope):
    binding = check_binding(envelope, terminal_id)
    order_id = binding['order_id']
    with transaction(db):
        existing = _existing(db, binding)
        if existing is None:
            db.execute("INSERT INTO dispositions VALUES (?, ?, 'retired', 0)", (order_id, encode(binding)))
            existing = OrderDisposition(binding, 'retired', False)
        elif existing.state == 'waiting':
            db.execute("UPDATE dispositions SET state = 'retired' WHERE order_id = ?", (order_id,))
            existing = OrderDisposition(binding, 'retired', True)
        return existing.result(db)


def commit_rang(db, binding, event_position):
    changed = db.execute("UPDATE dispositions SET state = 'rang' WHERE order_id = ? AND state = 'waiting' AND received = 1",
                         (binding['order_id'],)).rowcount
    if changed != 1:
        raise Problem(409, 'first_ring_unavailable', binding['order_id'])
    return append_receipt(db, binding, event_position)
