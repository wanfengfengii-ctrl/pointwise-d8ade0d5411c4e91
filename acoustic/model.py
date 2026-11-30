"""Pure matching model for the booth hand-over acoustic reconciliation.

Vocabulary (the spec's own words):

* 实响原执 / original -- an issued order that actually rang at a terminal. It
  has a terminal (台), a tone type (音型) and a sequence position (序位).
* 拾音片 / piece -- an observed audio fragment. It has a sound zone (声区), a
  tone type and a *closed* position interval.
* 对证 / counterpart -- the unique original a piece belongs to.

A piece may only be matched to an original when all three hold:

    1. the piece's zone can hear the original's terminal (声区可听);
    2. the tone types are identical (音型相同);
    3. the original's position falls inside the piece's closed interval
       (序位落在片段区间).

The reconciliation never signs a piece greedily when it arrives. It recomputes
a global one-to-one matching over every currently available piece and original
and signs only the pairs that lie in *every* maximum matching of the
eligibility graph. That yields exactly the required guarantees:

* one piece -> one original and one original -> one piece (一片一执 / 一执一片);
* a piece whose only counterpart is exclusive keeps it even if another piece
  that could also go elsewhere arrived first (甲片... 不因乙片先来占掉其唯一对证);
* when several different maximum matchings remain the pair is not forced
  (不能分辨出处时不得强配);
* distinct originals of the same tone type remain distinct nodes (同音型的不同
  原执分别处理).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Piece:
    piece_id: str
    zone: str
    tone_id: str
    low: int
    high: int

    @property
    def positions(self):
        return [self.low, self.high]


@dataclass(frozen=True)
class Original:
    order_id: str
    terminal_id: str
    tone_id: str
    position: int
    cue_id: str | None = None


def audible(zones, zone, terminal_id):
    return terminal_id in zones.get(zone, ())


def eligible(piece, original, zones):
    """The three admission rules (no allocation logic here)."""
    return (
        audible(zones, piece.zone, original.terminal_id)
        and piece.tone_id == original.tone_id
        and piece.low <= original.position <= piece.high
    )


def candidate_map(pieces, originals, zones):
    """piece_id -> tuple of eligible original ids, in deterministic order."""
    return {
        piece.piece_id: tuple(sorted(o.order_id for o in originals if eligible(piece, o, zones)))
        for piece in pieces
    }


def _max_matching(piece_ids, adjacency):
    """Kuhn's augmenting-path maximum bipartite matching.

    Returns order_id -> piece_id for the chosen matching.
    """
    matched = {}

    def visit(piece_id, seen):
        for order_id in adjacency.get(piece_id, ()):
            if order_id in seen:
                continue
            seen.add(order_id)
            if order_id not in matched or visit(matched[order_id], seen):
                matched[order_id] = piece_id
                return True
        return False

    for piece_id in piece_ids:
        visit(piece_id, set())
    return matched


def _without_edge(adjacency, piece_id, order_id):
    trimmed = dict(adjacency)
    values = list(trimmed[piece_id])
    values.remove(order_id)
    trimmed[piece_id] = tuple(values)
    return trimmed


def determined_pairs(pieces, originals, zones):
    """Return (determined (piece_id, order_id) pairs, candidate map).

    An edge can belong to *every* maximum matching only if it is part of a
    maximum matching, so only the edges of one computed maximum matching need
    checking: removing a single edge from the graph leaves the maximum size
    unchanged iff that edge is not forced.
    """
    adjacency = candidate_map(pieces, originals, zones)
    piece_ids = sorted(p.piece_id for p in pieces)
    base = _max_matching(piece_ids, adjacency)
    size = len(base)
    if size == 0:
        return (), adjacency
    determined = []
    for order_id, piece_id in base.items():
        reduced = _without_edge(adjacency, piece_id, order_id)
        if len(_max_matching(piece_ids, reduced)) < size:
            determined.append((piece_id, order_id))
    return tuple(sorted(determined)), adjacency
