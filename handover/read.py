from cue_service import Problem, text
from handover.archive import load_book_snapshot


def read_book(db, book_id):
    text(book_id, 'book_id')
    book = load_book_snapshot(db, book_id)
    if book is None:
        raise Problem(404, 'unknown_book', book_id)
    return book.payload()
