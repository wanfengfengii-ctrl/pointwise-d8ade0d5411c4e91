from dataclasses import dataclass

from cue_service import Problem, text, transaction
from desk.issue import find_cue_orders
from desk.requests import begin_request, finish_request, get_request, record_progress
from desk.shifts import require_open_shift
from program.pairs import allows_pair
from program.revisions import get_edition
from reconciliation.evidence import ResultState
from reconciliation.observations import get_observation
from reconciliation.pull import pull_order_result, request_retirement

SCHEMA = '''
CREATE TABLE IF NOT EXISTS merge_claims (
    shift_id TEXT NOT NULL REFERENCES shifts(shift_id),
    cue_id TEXT NOT NULL,
    peer_cue_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    kept_order_id TEXT REFERENCES cue_orders(order_id),
    PRIMARY KEY (shift_id, cue_id)
);
'''


@dataclass(frozen=True)
class MergeMembership:
    shift_id: str
    cue_id: str
    peer_cue_id: str
    request_id: str
    kept_order_id: str | None


def get_membership(db, shift_id, cue_id):
    row = db.execute('SELECT * FROM merge_claims WHERE shift_id = ? AND cue_id = ?', (shift_id, cue_id)).fetchone()
    return None if row is None else MergeMembership(**dict(row))


def _pair_orders(db, arguments):
    shift_id = arguments['shift_id']
    orders = []
    for cue_id in (arguments['left_cue_id'], arguments['right_cue_id']):
        matches = find_cue_orders(db, shift_id, cue_id)
        if not matches:
            raise Problem(409, 'cue_not_issued', cue_id)
        orders.append(matches[0])
    return orders


def _reserve(db, record):
    shift = require_open_shift(db, record.arguments['shift_id'])
    left, right = record.arguments['left_cue_id'], record.arguments['right_cue_id']
    edition = get_edition(db, shift.edition_id)
    if not allows_pair(edition.pairs, left, right):
        raise Problem(422, 'pair_not_allowed')
    orders = _pair_orders(db, record.arguments)
    for member, peer in ((left, right), (right, left)):
        claim = get_membership(db, shift.shift_id, member)
        if claim is None:
            db.execute('INSERT INTO merge_claims (shift_id, cue_id, peer_cue_id, request_id) VALUES (?, ?, ?, ?)',
                       (shift.shift_id, member, peer, record.request_id))
        elif claim.request_id != record.request_id:
            raise Problem(409, 'cue_reserved_for_merge', member)
    return orders


def _make_result(record, state, kept=None, observed=None):
    return {'request_id': record.request_id, 'shift_id': record.arguments['shift_id'], 'merge_state': state,
            'kept_order_id': None if kept is None else kept.order_id,
            'sound_state': 'unresolved' if observed is None else observed.state,
            'receipt': None if observed is None else observed.receipt}


def _settle(db, record, orders, known):
    if record.result is not None:
        return record.result
    target = record.progress.get('retiring_order_id')
    if target is not None and known[target] is None:
        return None
    left, right = orders
    left_result, right_result = known[left.order_id], known[right.order_id]
    if left_result is not None and right_result is not None and left_result.state == right_result.state == ResultState.RANG:
        db.execute('DELETE FROM merge_claims WHERE shift_id = ? AND request_id = ?', (left.shift_id, record.request_id))
        result = dict(_make_result(record, 'conflict'), error='both_rang')
        return finish_request(db, record, result)
    for excluded, survivor in ((right, left), (left, right)):
        evidence = known[excluded.order_id]
        if evidence is not None and evidence.state == ResultState.RETIRED:
            db.execute('UPDATE merge_claims SET kept_order_id = ? WHERE shift_id = ? AND request_id = ?',
                       (survivor.order_id, survivor.shift_id, record.request_id))
            result = _make_result(record, 'established', survivor, known[survivor.order_id])
            return finish_request(db, record, result)
    return None


def _known_results(db, orders):
    return {order.order_id: get_observation(db, order.order_id) for order in orders}


def _choose_target(db, record, orders, known, replies):
    active = record.progress.get('retiring_order_id')
    if active is not None and known[active] is None:
        return next(order for order in orders if order.order_id == active)
    for order in reversed(orders):
        if known[order.order_id] is None and replies[order.order_id] is not None:
            record_progress(db, record, {'retiring_order_id': order.order_id})
            return order
    return None


def merge(db, link, request_id, shift_id, left_cue_id, right_cue_id):
    arguments = {'shift_id': text(shift_id, 'shift_id'), 'left_cue_id': text(left_cue_id, 'left_cue_id'),
                 'right_cue_id': text(right_cue_id, 'right_cue_id')}
    with transaction(db):
        record = begin_request(db, 'merge', request_id, arguments)
        if record.result is not None:
            return record.result
        orders = _reserve(db, record)

    replies = {order.order_id: pull_order_result(db, link, order) for order in orders}
    with transaction(db):
        record = get_request(db, 'merge', request_id)
        known = _known_results(db, orders)
        result = _settle(db, record, orders, known)
        if result is not None:
            return result
        target = _choose_target(db, record, orders, known, replies)

    if target is None:
        return _make_result(record, 'pending')
    # The selected original order is committed before any retirement can reach a terminal.
    request_retirement(db, link, target)
    with transaction(db):
        record = get_request(db, 'merge', request_id)
        result = _settle(db, record, orders, _known_results(db, orders))
        return result if result is not None else _make_result(record, 'pending')


def settle_shift_merges(db, shift_id):
    rows = db.execute('SELECT DISTINCT request_id FROM merge_claims WHERE shift_id = ? AND kept_order_id IS NULL',
                      (shift_id,)).fetchall()
    for row in rows:
        record = get_request(db, 'merge', row['request_id'])
        orders = _pair_orders(db, record.arguments)
        if _settle(db, record, orders, _known_results(db, orders)) is None:
            raise Problem(409, 'merge_still_pending', record.request_id)
