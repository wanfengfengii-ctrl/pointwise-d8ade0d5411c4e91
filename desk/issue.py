from dataclasses import asdict, dataclass

from cue_service import Problem, text, transaction
from desk.requests import begin_request, finish_request
from desk.shifts import require_open_shift
from program.cues import require_cue
from program.revisions import get_edition
from program.tones import require_tone

SCHEMA = '''
CREATE TABLE IF NOT EXISTS cue_orders (
    order_id TEXT PRIMARY KEY,
    shift_id TEXT NOT NULL REFERENCES shifts(shift_id),
    cue_id TEXT NOT NULL,
    edition_id TEXT NOT NULL REFERENCES editions(edition_id),
    sign_id TEXT NOT NULL,
    tone_id TEXT NOT NULL,
    tone_source TEXT NOT NULL,
    terminal_id TEXT NOT NULL,
    UNIQUE (shift_id, cue_id)
);
'''


@dataclass(frozen=True)
class CueOrder:
    order_id: str
    shift_id: str
    cue_id: str
    edition_id: str
    sign_id: str
    tone_id: str
    tone_source: str
    terminal_id: str

    def binding(self):
        return asdict(self)


def issue(db, terminal_ids, request_id, shift_id, cue_id, terminal_id):
    arguments = {'shift_id': text(shift_id, 'shift_id'), 'cue_id': text(cue_id, 'cue_id'),
                 'terminal_id': text(terminal_id, 'terminal_id')}
    with transaction(db):
        record = begin_request(db, 'issue', request_id, arguments)
        if record.result is not None:
            return CueOrder(**record.result)
        shift = require_open_shift(db, shift_id)
        if terminal_id not in terminal_ids:
            raise Problem(422, 'unknown_terminal', terminal_id)
        edition = get_edition(db, shift.edition_id)
        cue = require_cue(edition.cues, cue_id)
        if find_cue_orders(db, shift_id, cue_id):
            raise Problem(409, 'cue_already_issued', cue_id)
        tone = require_tone(edition.tones, cue.tone_id)
        order = CueOrder(f'order:{request_id}', shift_id, cue_id, edition.edition_id,
                         cue.sign_id, tone.tone_id, tone.source, terminal_id)
        db.execute('INSERT INTO cue_orders (order_id, shift_id, cue_id, edition_id, sign_id, tone_id, tone_source, terminal_id) '
                   'VALUES (:order_id, :shift_id, :cue_id, :edition_id, :sign_id, :tone_id, :tone_source, :terminal_id)',
                   order.binding())
        finish_request(db, record, order.binding())
        return order


def get_order(db, order_id):
    row = db.execute('SELECT * FROM cue_orders WHERE order_id = ?', (order_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_order', order_id)
    return CueOrder(**dict(row))


def find_cue_orders(db, shift_id, cue_id):
    return [CueOrder(**dict(row)) for row in db.execute(
        'SELECT * FROM cue_orders WHERE shift_id = ? AND cue_id = ?', (shift_id, cue_id))]


def list_shift_orders(db, shift_id):
    return [CueOrder(**dict(row)) for row in db.execute(
        'SELECT * FROM cue_orders WHERE shift_id = ? ORDER BY order_id', (shift_id,))]
