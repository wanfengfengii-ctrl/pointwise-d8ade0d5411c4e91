from cue_service import Problem, positive_integer, text, transaction
from terminal.disposition import commit_rang, get_disposition
from terminal.inbox import get_received_order
from terminal.receipts import get_receipt


def ring(db, order_id, event_position):
    text(order_id, 'order_id')
    if not positive_integer(event_position):
        raise Problem(400, 'invalid_event_position', 'event_position')
    with transaction(db):
        disposition = get_disposition(db, order_id)
        if disposition is not None and disposition.state == 'retired':
            raise Problem(409, 'order_retired', order_id)
        received = get_received_order(db, order_id)
        if received is None:
            raise Problem(404, 'order_not_received', order_id)
        if disposition.state == 'rang':
            receipt = get_receipt(db, order_id)
            if event_position != receipt.event_position:
                raise Problem(409, 'ring_argument_mismatch', order_id)
            return receipt
        return commit_rang(db, received.binding, event_position)


def read_order_result(db, terminal_id, order_id):
    text(order_id, 'order_id')
    with transaction(db, write=False):
        disposition = get_disposition(db, order_id)
        if disposition is not None:
            return disposition.result(db)
        return {'state': 'waiting', 'order_id': order_id, 'terminal_id': terminal_id}
