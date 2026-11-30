from dataclasses import dataclass

from cue_service import Problem, array, text
from program.cues import CueDefinition


@dataclass(frozen=True)
class CuePair:
    first: str
    second: str


def validate_pairs(raw, cues: dict[str, CueDefinition]):
    pairs = set()
    for item in array(raw, 'pairs'):
        members = array(item, 'pair')
        if len(members) != 2:
            raise Problem(422, 'invalid_pair')
        first, second = sorted(text(member, 'pair member') for member in members)
        if first == second or first not in cues or second not in cues:
            raise Problem(422, 'invalid_pair')
        pair = CuePair(first, second)
        if pair in pairs:
            raise Problem(422, 'duplicate_pair')
        pairs.add(pair)
    return frozenset(pairs)


def allows_pair(pairs, first, second):
    return CuePair(*sorted((first, second))) in pairs
