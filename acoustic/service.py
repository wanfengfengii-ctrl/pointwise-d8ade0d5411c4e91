"""Business logic for ``POST /acoustic`` on the desk server.

Every call carries ``action`` and ``shift_id``.  The supported actions are:

    open     register the booth's audible-zone map (声区 -> 可听台号列表)
    observe  record a 拾音片 with its zone, tone type and closed position interval
    refine   resubmit a *narrower* closed interval for an already observed piece
    missing  file 漏录依据 (missing-recording evidence) for an original order
    inspect  read every unassigned piece (with its candidate originals), the
             shift's currently closeable entries, and the sealing blockers
    seal     sign the determined pairs into the shift's acoustic book
    read     read a sealed book by ``book_id``

Originals (实响原执) are the shift's issued orders that actually rang; each
contributes its terminal, tone type and the ``event_position`` of its verified
receipt.  This keeps the acoustic ledger consistent with the ordinary cue flow
without duplicating it.
"""

from dataclasses import dataclass

from cue_service import Problem, array, positive_integer, text, transaction
from desk.issue import list_shift_orders
from desk.requests import begin_request, finish_request, get_request
from desk.shifts import get_shift
from desk.status import list_prompt_origins
from acoustic import model, store
from reconciliation.evidence import ResultState
from reconciliation.observations import list_shift_observations
from reconciliation.pull import pull_order_result


POLICY = {
    'name': 'museum_wide_determined_first',
    'close_determined_first': True,
    'determined_rule': (
        'All booth shifts follow one closing policy. A piece-original pair is determined when it occurs in every '
        'maximum one-to-one matching of the current eligibility graph (audible zone + same tone type + position '
        'inside the piece interval). Determined pairs may be signed before other pieces are resolved, so an '
        'exclusive piece is kept even when a wider piece arrived first.'),
    'wait_for_evidence_when': [
        'a rang original has an eligible but ambiguous piece: wait for the piece interval to be narrowed (refine)',
        'a rang original has no eligible piece at all: wait for filed missing-recording evidence (missing)',
    ],
    'sealed_rule': (
        'Signing fixes provenance. Late pieces or late evidence cannot change an already signed attribution or '
        'take away its counterpart. A complete book may be read by book_id, and reopening can replay it.'),
}


# ---------------------------------------------------------------------------
# validation helpers
# ---------------------------------------------------------------------------


def _interval(raw, field):
    values = array(raw, field)
    if len(values) != 2:
        raise Problem(400, 'invalid_interval', field)
    low, high = values
    if not positive_integer(low) or not positive_integer(high):
        raise Problem(400, 'invalid_interval', field)
    if low > high:
        raise Problem(400, 'invalid_interval', field)
    return low, high


def _zones(raw):
    if not isinstance(raw, dict):
        raise Problem(400, 'expected_object', 'zones')
    zones = {}
    for zone, terminals in raw.items():
        key = text(zone, 'zones')
        values = array(terminals, 'zones')
        heard = sorted({text(value, 'zones') for value in values})
        zones[key] = heard
    return zones


def _require_booth(db, shift_id):
    get_shift(db, shift_id)
    zones = store.get_zones(db, shift_id)
    if zones is None:
        raise Problem(409, 'booth_not_open', shift_id)
    return zones


def _sealed(db, shift_id):
    book_id = store.get_book_id(db, shift_id)
    if book_id is None:
        return False
    book = store.load_book(db, book_id)
    return book is not None and book.get('complete') is True


# ---------------------------------------------------------------------------
# originals
# ---------------------------------------------------------------------------


def _pull_originals(db, link, shift_id):
    """Pull each order's terminal result; return rang originals.

    An original is "实响" only when its verified observation state is RANG.
    Returns ``(originals, orders_by_id, observations)``.
    """
    orders = list_shift_orders(db, shift_id)
    for order in orders:
        pull_order_result(db, link, order)
    observations = list_shift_observations(db, shift_id)
    originals = []
    for order in orders:
        observed = observations.get(order.order_id)
        if observed is None or observed.state != ResultState.RANG:
            continue
        originals.append(model.Original(order.order_id, order.terminal_id, order.tone_id,
                                        observed.receipt['event_position'], order.cue_id))
    return originals, {order.order_id: order for order in orders}, observations


# ---------------------------------------------------------------------------
# reconciliation plan
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Plan:
    zones: dict
    originals: list
    orders_by_id: dict
    observations: dict
    signed_entries: list
    signed_orders: set
    signed_pieces: set
    determined: list          # (piece_id, order_id)
    missing_signable: list    # order_ids with no eligible piece but filed evidence
    unassigned: list          # dicts describing unsigned, undetermined pieces
    blockers: list            # dicts describing rang originals still unaccounted
    complete: bool


def _signed_snapshot(db, shift_id):
    book_id = store.get_book_id(db, shift_id)
    if book_id is None:
        return [], set(), set()
    book = store.load_book(db, book_id)
    if book is None:
        return [], set(), set()
    entries = book.get('entries', [])
    orders = {entry['order_id'] for entry in entries}
    pieces = {entry['source']['piece_id'] for entry in entries if entry['source'].get('kind') == 'piece'}
    return entries, orders, pieces


def _plan(db, link, shift_id):
    zones = store.get_zones(db, shift_id) or {}
    originals, orders_by_id, observations = _pull_originals(db, link, shift_id)
    signed_entries, signed_orders, signed_pieces = _signed_snapshot(db, shift_id)

    available_pieces = [store.get_piece(db, shift_id, pid) for pid in
                        (p.piece_id for p in store.list_pieces(db, shift_id))
                        if pid not in signed_pieces]
    available_originals = [o for o in originals if o.order_id not in signed_orders]

    model_pieces = [model.Piece(p.piece_id, p.zone, p.tone_id, p.low, p.high) for p in available_pieces]
    determined, adjacency = model.determined_pairs(model_pieces, available_originals, zones)

    # raw eligibility over every rang original, for candidate reporting
    all_pieces = [model.Piece(p.piece_id, p.zone, p.tone_id, p.low, p.high) for p in store.list_pieces(db, shift_id)]
    raw = model.candidate_map(all_pieces, originals, zones)

    # which available pieces can reach each available original
    piece_for_order = {}
    for piece_id, orders in adjacency.items():
        for order_id in orders:
            piece_for_order.setdefault(order_id, []).append(piece_id)

    missing = store.list_missing(db, shift_id)
    missing_signable = [
        o.order_id for o in available_originals
        if o.order_id not in piece_for_order and o.order_id in missing
    ]

    determined_orders = {order_id for _, order_id in determined}
    accounted = signed_orders | determined_orders | set(missing_signable)

    unassigned = []
    determined_piece_ids = {piece_id for piece_id, _ in determined}
    for piece in available_pieces:
        if piece.piece_id in determined_piece_ids:
            continue
        candidates = list(raw.get(piece.piece_id, ()))
        available_candidates = [o for o in candidates if o not in signed_orders]
        if not candidates:
            reason = 'no_candidate'
        elif not available_candidates:
            reason = 'counterpart_signed'
        else:
            reason = 'ambiguous'
        unassigned.append({
            'piece_id': piece.piece_id,
            'zone': piece.zone,
            'tone_id': piece.tone_id,
            'positions': [piece.low, piece.high],
            'candidates': candidates,
            'reason': reason,
        })

    blockers = []
    for original in available_originals:
        if original.order_id in accounted:
            continue
        pieces = piece_for_order.get(original.order_id, [])
        if pieces:
            reason = 'ambiguous_piece'
        else:
            reason = 'missing_evidence_required'
        blockers.append({
            'order_id': original.order_id,
            'tone_id': original.tone_id,
            'terminal_id': original.terminal_id,
            'position': original.position,
            'candidate_pieces': sorted(pieces),
            'reason': reason,
        })

    complete = all(o.order_id in accounted for o in originals)
    return Plan(zones, originals, orders_by_id, observations, signed_entries, signed_orders, signed_pieces,
                determined, missing_signable, unassigned, blockers, complete)


# -------------------------------------------------------------------
# book payload
# -------------------------------------------------------------------


def _source_for_piece(db, shift_id, piece_id):
    piece = store.get_piece(db, shift_id, piece_id)
    return {'kind': 'piece', 'piece_id': piece.piece_id, 'zone': piece.zone,
            'tone_id': piece.tone_id, 'positions': [piece.low, piece.high]}


def _book_payload(db, shift_id, plan, complete):
    entries = []
    for order_id, piece_id, source in store.list_entries(db, shift_id):
        original = next((o for o in plan.originals if o.order_id == order_id), None)
        if original is None:
            continue
        order = plan.orders_by_id[order_id]
        entries.append({
            'cue_ids': list_prompt_origins(db, order),
            'order_id': order_id,
            'terminal_id': original.terminal_id,
            'tone_id': original.tone_id,
            'position': original.position,
            'source': source,
        })
    entries.sort(key=lambda entry: (entry['position'], entry['order_id']))
    return {'book_id': f'acoustic:{shift_id}', 'shift_id': shift_id,
            'complete': complete, 'entries': entries}


# -------------------------------------------------------------------
# actions
# -------------------------------------------------------------------


def _open(db, shift_id, data):
    zones_value, = _envelope(data, 'open', 'zones')
    zones = _zones(zones_value)
    get_shift(db, shift_id)
    with transaction(db):
        existing = store.get_zones(db, shift_id)
        if existing is not None and existing != zones:
            raise Problem(409, 'booth_zone_mismatch', shift_id)
        store.open_booth(db, shift_id, zones)
    return 200, {'action': 'open', 'shift_id': shift_id, 'state': 'open',
                 'zones': store.get_zones(db, shift_id), 'policy': POLICY}


def _observe(db, shift_id, data):
    piece_id, zone, tone_id, positions = _envelope(data, 'observe', 'piece_id', 'zone', 'tone_id', 'positions')
    piece_id = text(piece_id, 'piece_id')
    zone = text(zone, 'zone')
    tone_id = text(tone_id, 'tone_id')
    low, high = _interval(positions, 'positions')
    zones = _require_booth(db, shift_id)
    if _sealed(db, shift_id):
        raise Problem(409, 'acoustic_book_sealed', shift_id)
    with transaction(db):
        existing = store.get_piece(db, shift_id, piece_id)
        if existing is not None:
            if (existing.zone, existing.tone_id, existing.low, existing.high) != (zone, tone_id, low, high):
                raise Problem(409, 'piece_argument_mismatch', piece_id)
            return 200, {'action': 'observe', 'shift_id': shift_id, 'piece': _piece_dict(existing)}
        store.insert_piece(db, shift_id, store.StoredPiece(piece_id, zone, tone_id, low, high))
        piece = store.get_piece(db, shift_id, piece_id)
    return 200, {'action': 'observe', 'shift_id': shift_id, 'piece': _piece_dict(piece)}


def _refine(db, shift_id, data):
    piece_id, positions = _envelope(data, 'refine', 'piece_id', 'positions')
    piece_id = text(piece_id, 'piece_id')
    low, high = _interval(positions, 'positions')
    _require_booth(db, shift_id)
    if _sealed(db, shift_id):
        raise Problem(409, 'acoustic_book_sealed', shift_id)
    with transaction(db):
        piece = store.get_piece(db, shift_id, piece_id)
        if piece is None:
            raise Problem(404, 'unknown_piece', piece_id)
        if low < piece.low or high > piece.high:
            raise Problem(409, 'refine_not_narrower', piece_id)
        store.update_piece_interval(db, shift_id, piece_id, low, high)
        piece = store.get_piece(db, shift_id, piece_id)
    return 200, {'action': 'refine', 'shift_id': shift_id, 'piece': _piece_dict(piece)}


def _missing(db, shift_id, data):
    order_id, evidence = _envelope(data, 'missing', 'order_id', 'evidence')
    order_id = text(order_id, 'order_id')
    if evidence is None:
        raise Problem(400, 'invalid_text', 'evidence')
    if _sealed(db, shift_id):
        raise Problem(409, 'acoustic_book_sealed', shift_id)
    orders = list_shift_orders(db, shift_id)
    if order_id not in {order.order_id for order in orders}:
        raise Problem(404, 'unknown_order', order_id)
    if order_id in store.entry_orders(db, shift_id):
        # provenance already signed; late evidence must not change it
        raise Problem(409, 'order_already_signed', order_id)
    with transaction(db):
        store.set_missing(db, shift_id, order_id, evidence)
    return 200, {'action': 'missing', 'shift_id': shift_id,
                 'order_id': order_id, 'evidence': store.get_missing(db, shift_id, order_id)}


def _inspect(db, link, shift_id, data):
    _envelope(data, 'inspect')
    _require_booth(db, shift_id)
    plan = _plan(db, link, shift_id)
    determined_orders = {order_id for _, order_id in plan.determined}
    originals = [{
        'order_id': o.order_id,
        'cue_ids': list_prompt_origins(db, plan.orders_by_id[o.order_id]),
        'terminal_id': o.terminal_id,
        'tone_id': o.tone_id,
        'position': o.position,
        'accounted': (o.order_id in plan.signed_orders or o.order_id in determined_orders
                      or o.order_id in plan.missing_signable),
    } for o in plan.originals]
    closeable = [{
        'piece_id': piece_id,
        'order_id': order_id,
        'terminal_id': original.terminal_id,
        'tone_id': original.tone_id,
        'position': original.position,
    } for piece_id, order_id in plan.determined
        for original in [next(o for o in plan.originals if o.order_id == order_id)]]
    missing_entries = [{'order_id': order_id, 'evidence': store.get_missing(db, shift_id, order_id)}
                       for order_id in plan.missing_signable]
    return 200, {
        'action': 'inspect', 'shift_id': shift_id,
        'zones': plan.zones, 'policy': POLICY,
        'originals': originals,
        'signed_entries': plan.signed_entries,
        'closeable_entries': closeable,
        'missing_entries': missing_entries,
        'unassigned_pieces': plan.unassigned,
        'blockers': plan.blockers,
        'can_seal': plan.complete,
        'sealed': _sealed(db, shift_id),
    }


def _seal(db, link, shift_id, data):
    request_id, = _envelope(data, 'seal', 'request_id')
    request_id = text(request_id, 'request_id')
    with transaction(db):
        record = begin_request(db, 'acoustic_seal', request_id, {'shift_id': shift_id})
        if record.result is not None:
            return 200, record.result
        _require_booth(db, shift_id)
        if _sealed(db, shift_id):
            book = store.load_book(db, store.get_book_id(db, shift_id))
            result = {'action': 'seal', 'shift_id': shift_id, 'state': 'sealed',
                      'book_id': book['book_id'], 'book': book, 'signed_now': [], 'blocking': []}
            return 200, finish_request(db, record, result)

    # Plan outside any write transaction: resolving originals may reach terminals
    # and record observations, which opens its own transactions.
    plan = _plan(db, link, shift_id)
    with transaction(db):
        record = get_request(db, 'acoustic_seal', request_id)
        if record.result is not None:
            return 200, record.result
        signed_now = []
        for piece_id, order_id in plan.determined:
            store.write_entry(db, shift_id, order_id, piece_id,
                              _source_for_piece(db, shift_id, piece_id))
            signed_now.append({'piece_id': piece_id, 'order_id': order_id})
        for order_id in plan.missing_signable:
            store.write_entry(db, shift_id, order_id, None,
                              {'kind': 'missing', 'evidence': store.get_missing(db, shift_id, order_id)})
            signed_now.append({'order_id': order_id, 'missing': True})

        # Writing the determined + evidenced entries accounts for exactly the
        # plan's accounted set, so completeness follows from the plan itself.
        complete = plan.complete
        book = _book_payload(db, shift_id, plan, complete)
        store.save_book(db, shift_id, book)
        if complete:
            result = {'action': 'seal', 'shift_id': shift_id, 'state': 'sealed',
                      'book_id': book['book_id'], 'book': book,
                      'signed_now': signed_now, 'blocking': []}
            return 200, finish_request(db, record, result)
        result = {'action': 'seal', 'shift_id': shift_id, 'state': 'pending',
                  'book_id': book['book_id'], 'book': book,
                  'signed_now': signed_now, 'blocking': plan.blockers}
        return 202, result


def _read(db, shift_id, data):
    book_id, = _envelope(data, 'read', 'book_id')
    book_id = text(book_id, 'book_id')
    book = store.load_book(db, book_id)
    if book is None:
        raise Problem(404, 'unknown_book', book_id)
    return 200, dict(book, action='read')


# -------------------------------------------------------------------
# dispatch
# -------------------------------------------------------------------


def _piece_dict(piece):
    return {'piece_id': piece.piece_id, 'zone': piece.zone, 'tone_id': piece.tone_id,
            'positions': [piece.low, piece.high]}


def _envelope(data, action, *names):
    """Validate the envelope and the action's exact remaining field set.

    Returns the action-specific values in ``names`` order.  ``action`` and
    ``shift_id`` are always required; ``names`` must match the remaining keys
    exactly (no extra, no missing).
    """
    allowed = {'action', 'shift_id', *names}
    if not isinstance(data, dict) or set(data) != allowed:
        raise Problem(400, 'invalid_fields', ', '.join(sorted(allowed)))
    if data['action'] != action:
        raise Problem(400, 'invalid_action', 'action')
    text(data['shift_id'], 'shift_id')
    return tuple(data[name] for name in names)


ACTIONS = {
    'open': _open,
    'observe': _observe,
    'refine': _refine,
    'missing': _missing,
    'inspect': _inspect,
    'seal': _seal,
    'read': _read,
}


def handle(db, link, data):
    if not isinstance(data, dict):
        raise Problem(400, 'invalid_json_request')
    action = data.get('action')
    if action not in ACTIONS:
        raise Problem(400, 'unknown_action', 'action')
    shift_id = text(data.get('shift_id'), 'shift_id')
    if action in ('inspect', 'seal'):
        return ACTIONS[action](db, link, shift_id, data)
    return ACTIONS[action](db, shift_id, data)
