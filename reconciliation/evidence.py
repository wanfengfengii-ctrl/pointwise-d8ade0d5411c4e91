from dataclasses import asdict, dataclass
from enum import StrEnum

from cue_service import positive_integer
from reconciliation.binding import verify_binding


class ResultState(StrEnum):
    WAITING = 'waiting'
    RANG = 'rang'
    RETIRED = 'retired'


@dataclass(frozen=True)
class ObservedResult:
    state: ResultState
    binding: dict | None = None
    receipt: dict | None = None

    @property
    def final(self):
        return self.state in (ResultState.RANG, ResultState.RETIRED)


def interpret_terminal_reply(expected, reply):
    if not isinstance(reply, dict):
        return None
    if reply.get('order_id') != expected.order_id or reply.get('terminal_id') != expected.terminal_id:
        return None
    state = reply.get('state')
    binding = reply.get('binding')
    receipt = reply.get('receipt')
    if state == ResultState.WAITING:
        if receipt is None and (binding is None or verify_binding(expected, binding)):
            return ObservedResult(ResultState.WAITING)
        return None
    if not verify_binding(expected, binding):
        return None
    if state == ResultState.RETIRED and 'receipt' in reply and receipt is None:
        return ObservedResult(ResultState.RETIRED, binding)
    if state != ResultState.RANG or not isinstance(receipt, dict):
        return None
    sequence = receipt.get('terminal_sequence')
    position = receipt.get('event_position')
    if not positive_integer(sequence) or not positive_integer(position):
        return None
    canonical = dict(asdict(expected), terminal_sequence=sequence, event_position=position,
                     receipt_id=f'{expected.terminal_id}:{sequence}')
    if canonical != receipt:
        return None
    return ObservedResult(ResultState.RANG, binding, receipt)
