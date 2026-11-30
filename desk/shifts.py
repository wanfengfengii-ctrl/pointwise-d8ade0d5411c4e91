from dataclasses import dataclass

from cue_service import Problem, text, transaction
from program.revisions import get_edition

SCHEMA = '''
CREATE TABLE IF NOT EXISTS shifts (
    shift_id TEXT PRIMARY KEY,
    edition_id TEXT NOT NULL REFERENCES editions(edition_id),
    book_id TEXT
);
'''


@dataclass(frozen=True)
class Shift:
    shift_id: str
    edition_id: str
    book_id: str | None

    @property
    def is_open(self):
        return self.book_id is None


def start(db, shift_id, edition_id):
    shift_id = text(shift_id, 'shift_id')
    edition_id = text(edition_id, 'edition_id')
    with transaction(db):
        row = db.execute('SELECT * FROM shifts WHERE shift_id = ?', (shift_id,)).fetchone()
        if row is not None:
            shift = Shift(**dict(row))
            if shift.edition_id != edition_id:
                raise Problem(409, 'shift_edition_mismatch', shift_id)
            return shift
        get_edition(db, edition_id)
        db.execute('INSERT INTO shifts (shift_id, edition_id) VALUES (?, ?)', (shift_id, edition_id))
        return Shift(shift_id, edition_id, None)


def get_shift(db, shift_id):
    row = db.execute('SELECT * FROM shifts WHERE shift_id = ?', (shift_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_shift', shift_id)
    return Shift(**dict(row))


def require_open_shift(db, shift_id):
    shift = get_shift(db, shift_id)
    if not shift.is_open:
        raise Problem(409, 'shift_closed', shift_id)
    return shift


def mark_closed(db, shift_id, book_id):
    changed = db.execute('UPDATE shifts SET book_id = ? WHERE shift_id = ? AND book_id IS NULL',
                         (book_id, shift_id)).rowcount
    if changed != 1:
        raise Problem(409, 'shift_closed', shift_id)
