from dataclasses import dataclass

from cue_service import transaction
from terminal.disposition import check_binding, get_disposition, register_delivery


@dataclass(frozen=True)
class ReceivedOrder:
    binding: dict


def accept_order(db, terminal_id, envelope):
    binding = check_binding(envelope, terminal_id)
    with transaction(db):
        disposition = register_delivery(db, binding)
        return dict(disposition.result(db), received=disposition.received)


def get_received_order(db, order_id):
    disposition = get_disposition(db, order_id)
    if disposition is None or not disposition.received:
        return None
    return ReceivedOrder(disposition.binding)
