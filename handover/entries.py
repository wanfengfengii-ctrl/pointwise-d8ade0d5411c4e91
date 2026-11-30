from dataclasses import dataclass

from cue_service import Problem
from desk.issue import list_shift_orders
from desk.status import list_prompt_origins
from reconciliation.evidence import ResultState
from reconciliation.observations import list_shift_observations


@dataclass(frozen=True)
class BookEntry:
    cue_ids: list[str]
    receipt: dict


def collect_entries(db, shift_id):
    observations = list_shift_observations(db, shift_id)
    entries = []
    seen_positions = set()
    for order in list_shift_orders(db, shift_id):
        observed = observations.get(order.order_id)
        if observed is None:
            raise Problem(409, 'results_not_complete', order.order_id)
        if observed.state == ResultState.RANG:
            position = observed.receipt['event_position']
            if position in seen_positions:
                raise Problem(409, 'ambiguous_event_order', order.order_id)
            seen_positions.add(position)
            entries.append(BookEntry(list_prompt_origins(db, order), observed.receipt))
    return tuple(sorted(entries, key=lambda entry: entry.receipt['event_position']))
