"""Persistence for the acoustic reconciliation ledger.

All state is scoped by the booth shift (``shift_id``) and stored in the same
SQLite database the desk HTTP server uses.  Prefixing every table with
``acoustic_`` keeps the ordinary cue flows untouched (普通班次照旧).
"""

import json
from dataclasses import dataclass

from cue_service import encode


SCHEMA = '''
CREATE TABLE IF NOT EXISTS acoustic_booths (
    shift_id TEXT PRIMARY KEY,
    zones TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS acoustic_pieces (
    shift_id TEXT NOT NULL,
    piece_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    tone_id TEXT NOT NULL,
    low INTEGER NOT NULL,
    high INTEGER NOT NULL,
    PRIMARY KEY (shift_id, piece_id)
);
CREATE TABLE IF NOT EXISTS acoustic_missing (
    shift_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    evidence TEXT NOT NULL,
    PRIMARY KEY (shift_id, order_id)
);
CREATE TABLE IF NOT EXISTS acoustic_books (
    book_id TEXT PRIMARY KEY,
    shift_id TEXT NOT NULL UNIQUE,
    snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS acoustic_entries (
    shift_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    piece_id TEXT,
    source TEXT NOT NULL,
    PRIMARY KEY (shift_id, order_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS acoustic_piece_entry
    ON acoustic_entries (shift_id, piece_id) WHERE piece_id IS NOT NULL;
'''


def open_booth(db, shift_id, zones):
    """Create the booth's audible-zone map.  Same zones -> idempotent."""
    snapshot = encode(zones)
    row = db.execute('SELECT zones FROM acoustic_booths WHERE shift_id = ?', (shift_id,)).fetchone()
    if row is None:
        db.execute('INSERT INTO acoustic_booths (shift_id, zones) VALUES (?, ?)', (shift_id, snapshot))
        return json.loads(snapshot)
    return json.loads(row['zones'])


def get_zones(db, shift_id):
    row = db.execute('SELECT zones FROM acoustic_booths WHERE shift_id = ?', (shift_id,)).fetchone()
    if row is None:
        return None
    return json.loads(row['zones'])


@dataclass(frozen=True)
class StoredPiece:
    piece_id: str
    zone: str
    tone_id: str
    low: int
    high: int


def get_piece(db, shift_id, piece_id):
    row = db.execute('SELECT * FROM acoustic_pieces WHERE shift_id = ? AND piece_id = ?',
                     (shift_id, piece_id)).fetchone()
    return None if row is None else StoredPiece(row['piece_id'], row['zone'], row['tone_id'],
                                                row['low'], row['high'])


def list_pieces(db, shift_id):
    return [StoredPiece(row['piece_id'], row['zone'], row['tone_id'], row['low'], row['high'])
            for row in db.execute('SELECT * FROM acoustic_pieces WHERE shift_id = ? ORDER BY piece_id',
                                  (shift_id,))]


def insert_piece(db, shift_id, piece):
    db.execute('INSERT INTO acoustic_pieces (shift_id, piece_id, zone, tone_id, low, high) VALUES (?, ?, ?, ?, ?, ?)',
               (shift_id, piece.piece_id, piece.zone, piece.tone_id, piece.low, piece.high))


def update_piece_interval(db, shift_id, piece_id, low, high):
    db.execute('UPDATE acoustic_pieces SET low = ?, high = ? WHERE shift_id = ? AND piece_id = ?',
               (low, high, shift_id, piece_id))


def get_missing(db, shift_id, order_id):
    row = db.execute('SELECT evidence FROM acoustic_missing WHERE shift_id = ? AND order_id = ?',
                     (shift_id, order_id)).fetchone()
    return None if row is None else json.loads(row['evidence'])


def list_missing(db, shift_id):
    return {row['order_id']: json.loads(row['evidence'])
            for row in db.execute('SELECT order_id, evidence FROM acoustic_missing WHERE shift_id = ?',
                                  (shift_id,))}


def set_missing(db, shift_id, order_id, evidence):
    encoded = encode(evidence)
    db.execute('INSERT INTO acoustic_missing (shift_id, order_id, evidence) VALUES (?, ?, ?) '
               'ON CONFLICT (shift_id, order_id) DO UPDATE SET evidence = excluded.evidence',
               (shift_id, order_id, encoded))


def list_entries(db, shift_id):
    """(order_id, piece_id, source) for the shift, in signing order."""
    return [(row['order_id'], row['piece_id'], json.loads(row['source']))
            for row in db.execute('SELECT order_id, piece_id, source FROM acoustic_entries '
                                  'WHERE shift_id = ? ORDER BY rowid', (shift_id,))]


def entry_orders(db, shift_id):
    return {row['order_id'] for row in db.execute(
        'SELECT order_id FROM acoustic_entries WHERE shift_id = ?', (shift_id,))}


def entry_pieces(db, shift_id):
    """Piece ids already written to the book (pickup entries)."""
    return {row['piece_id'] for row in db.execute(
        'SELECT piece_id FROM acoustic_entries WHERE shift_id = ? AND piece_id IS NOT NULL', (shift_id,))}


def write_entry(db, shift_id, order_id, piece_id, source):
    db.execute('INSERT OR IGNORE INTO acoustic_entries (shift_id, order_id, piece_id, source) VALUES (?, ?, ?, ?)',
               (shift_id, order_id, piece_id, encode(source)))


def get_book_id(db, shift_id):
    row = db.execute('SELECT book_id FROM acoustic_books WHERE shift_id = ?', (shift_id,)).fetchone()
    return None if row is None else row['book_id']


def load_book(db, book_id):
    row = db.execute('SELECT snapshot FROM acoustic_books WHERE book_id = ?', (book_id,)).fetchone()
    return None if row is None else json.loads(row['snapshot'])


def save_book(db, shift_id, book):
    """Persist/refresh the single acoustic book for this shift."""
    payload = dict(book)
    row = db.execute('SELECT book_id FROM acoustic_books WHERE shift_id = ?', (shift_id,)).fetchone()
    if row is None:
        db.execute('INSERT INTO acoustic_books (book_id, shift_id, snapshot) VALUES (?, ?, ?)',
                   (book['book_id'], shift_id, encode(payload)))
    else:
        db.execute('UPDATE acoustic_books SET snapshot = ? WHERE shift_id = ?', (encode(payload), shift_id))
    return payload
