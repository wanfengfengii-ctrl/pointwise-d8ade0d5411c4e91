from dataclasses import dataclass

from cue_service import transaction
from desk.status import resolve_status_subject
from reconciliation.observations import get_observation
from reconciliation.pull import pull_order_result


@dataclass(frozen=True)
class StatusResult:
    query_kind: str
    shift_id: str
    cue_id: str
    original_order_id: str | None
    source_order_id: str | None
    merge_state: str
    sound_state: str
    receipt: dict | None
    evidence: dict | None


def read_status(db, link, **query):
    with transaction(db, write=False):
        subject = resolve_status_subject(db, **query)
    if subject.source_order is not None:
        pull_order_result(db, link, subject.source_order)
    with transaction(db, write=False):
        subject = resolve_status_subject(db, **query)
        original, source = subject.original_order, subject.source_order
        original_id = None if original is None else original.order_id
        source_id = None if source is None else source.order_id
        observed = None if source_id is None else get_observation(db, source_id)
        state = 'unissued' if source is None else 'unresolved'
        if observed is not None:
            state = observed.state
        return StatusResult(subject.query_kind, subject.shift_id, subject.cue_id, original_id, source_id,
                            subject.merge_state, state, None if observed is None else observed.receipt,
                            None if observed is None else observed.binding)
