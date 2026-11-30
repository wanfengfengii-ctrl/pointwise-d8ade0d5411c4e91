from dataclasses import asdict, dataclass

from desk.issue import CueOrder


@dataclass(frozen=True)
class EvidenceBinding:
    order_id: str
    shift_id: str
    cue_id: str
    edition_id: str
    sign_id: str
    tone_id: str
    tone_source: str
    terminal_id: str


def expected_binding(order: CueOrder):
    return EvidenceBinding(**order.binding())


def verify_binding(expected, binding):
    return isinstance(binding, dict) and binding == asdict(expected)
