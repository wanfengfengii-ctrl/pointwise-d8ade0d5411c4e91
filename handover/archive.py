import json
from dataclasses import asdict, dataclass

from cue_service import encode
from handover.entries import BookEntry

SCHEMA = '''
CREATE TABLE IF NOT EXISTS books (
    book_id TEXT PRIMARY KEY,
    shift_id TEXT NOT NULL UNIQUE REFERENCES shifts(shift_id),
    snapshot TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class BookSnapshot:
    book_id: str
    shift_id: str
    edition_id: str
    entries: tuple[BookEntry, ...]

    def payload(self):
        return {'book_id': self.book_id, 'shift_id': self.shift_id, 'edition_id': self.edition_id,
                'entries': [asdict(entry) for entry in self.entries]}


def freeze_book(db, shift, entries):
    book = BookSnapshot(f'book:{shift.shift_id}', shift.shift_id, shift.edition_id, entries)
    db.execute('INSERT INTO books VALUES (?, ?, ?)', (book.book_id, book.shift_id, encode(book.payload())))
    return book


def load_book_snapshot(db, book_id):
    row = db.execute('SELECT snapshot FROM books WHERE book_id = ?', (book_id,)).fetchone()
    if row is None:
        return None
    data = json.loads(row['snapshot'])
    entries = tuple(BookEntry(**entry) for entry in data['entries'])
    return BookSnapshot(data['book_id'], data['shift_id'], data['edition_id'], entries)
