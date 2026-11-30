from desk.issue import list_shift_orders
from reconciliation.observations import list_shift_observations


def find_unresolved_orders(db, shift_id):
    observed = list_shift_observations(db, shift_id)
    return [order.order_id for order in list_shift_orders(db, shift_id) if order.order_id not in observed]
