from cue_service import text, transaction
from desk.issue import list_shift_orders
from desk.merge import settle_shift_merges
from desk.requests import begin_request, finish_request, get_request, record_progress
from desk.shifts import get_shift, mark_closed
from handover.archive import freeze_book, load_book_snapshot
from handover.entries import collect_entries
from reconciliation.pending import find_unresolved_orders
from reconciliation.pull import pull_order_result


def _closed_result(book):
    return {'close_state': 'closed', 'book': book.payload(), 'unresolved_order_ids': []}


def _resume_closed(db, record, shift):
    book = load_book_snapshot(db, shift.book_id)
    return finish_request(db, record, _closed_result(book))


def close(db, link, request_id, shift_id):
    arguments = {'shift_id': text(shift_id, 'shift_id')}
    with transaction(db):
        record = begin_request(db, 'close', request_id, arguments)
        if record.result is not None:
            return record.result
        shift = get_shift(db, shift_id)
        if not shift.is_open:
            return _resume_closed(db, record, shift)
        orders = list_shift_orders(db, shift_id)

    for order in orders:
        pull_order_result(db, link, order)

    with transaction(db):
        record = get_request(db, 'close', request_id)
        if record.result is not None:
            return record.result
        shift = get_shift(db, shift_id)
        if not shift.is_open:
            return _resume_closed(db, record, shift)
        unresolved = find_unresolved_orders(db, shift_id)
        if unresolved:
            result = {'close_state': 'pending', 'book': None, 'unresolved_order_ids': unresolved}
            record_progress(db, record, result)
            return result
        # Any pending merge now has both final results. Project its outcome before fixing the book.
        settle_shift_merges(db, shift_id)
        book = freeze_book(db, shift, collect_entries(db, shift_id))
        mark_closed(db, shift_id, book.book_id)
        return finish_request(db, record, _closed_result(book))
