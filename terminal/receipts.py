import json
from dataclasses import dataclass

from cue_service import encode

BINDING_FIELDS = ('order_id', 'shift_id', 'cue_id', 'edition_id', 'sign_id', 'tone_id', 'tone_source', 'terminal_id')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS ring_events (
    terminal_sequence INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES dispositions(order_id),
    event_position INTEGER NOT NULL CHECK (event_position > 0),
    binding TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class RingReceipt:
    binding: dict
    terminal_sequence: int
    event_position: int

    def payload(self):
        return dict(self.binding, terminal_sequence=self.terminal_sequence, event_position=self.event_position,
                    receipt_id=f"{self.binding['terminal_id']}:{self.terminal_sequence}")


def append_receipt(db, binding, event_position):
    cursor = db.execute('INSERT INTO ring_events (order_id, event_position, binding) VALUES (?, ?, ?)',
                        (binding['order_id'], event_position, encode(binding)))
    return RingReceipt(binding, cursor.lastrowid, event_position)


def _receipt(row):
    return RingReceipt(json.loads(row['binding']), row['terminal_sequence'], row['event_position'])


def get_receipt(db, order_id):
    row = db.execute('SELECT * FROM ring_events WHERE order_id = ?', (order_id,)).fetchone()
    return None if row is None else _receipt(row)


def list_ring_events(db):
    return [_receipt(row) for row in db.execute('SELECT * FROM ring_events ORDER BY terminal_sequence')]
