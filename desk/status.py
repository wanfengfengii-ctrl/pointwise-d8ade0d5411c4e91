from dataclasses import dataclass

from desk.issue import CueOrder, find_cue_orders, get_order
from desk.merge import get_membership
from desk.shifts import get_shift
from program.cues import require_cue
from program.revisions import get_edition


@dataclass(frozen=True)
class StatusSubject:
    shift_id: str
    cue_id: str
    original_order: CueOrder | None
    source_order: CueOrder | None
    merge_state: str
    query_kind: str


def resolve_status_subject(db, *, shift_id=None, cue_id=None, order_id=None):
    query_kind = 'order' if order_id is not None else 'cue'
    if query_kind == 'order':
        original = get_order(db, order_id)
        shift_id, cue_id = original.shift_id, original.cue_id
    else:
        shift = get_shift(db, shift_id)
        require_cue(get_edition(db, shift.edition_id).cues, cue_id)
        orders = find_cue_orders(db, shift_id, cue_id)
        original = orders[0] if orders else None
    membership = get_membership(db, shift_id, cue_id)
    if membership is None:
        return StatusSubject(shift_id, cue_id, original, original, 'independent', query_kind)
    if membership.kept_order_id is None:
        return StatusSubject(shift_id, cue_id, original, original, 'pending', query_kind)
    source = get_order(db, membership.kept_order_id) if query_kind == 'cue' else original
    return StatusSubject(shift_id, cue_id, original, source, 'established', query_kind)


def list_prompt_origins(db, order):
    membership = get_membership(db, order.shift_id, order.cue_id)
    if membership is not None and membership.kept_order_id == order.order_id:
        return sorted((order.cue_id, membership.peer_cue_id))
    return [order.cue_id]
