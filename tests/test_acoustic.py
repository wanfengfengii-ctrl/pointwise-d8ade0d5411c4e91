import unittest

from acoustic.model import Original, Piece, determined_pairs
from example import Scene, expect


class AcousticModelTests(unittest.TestCase):
    """Pure matching guarantees, independent of HTTP."""

    def test_exclusive_piece_not_stolen(self):
        # Piece pA hears only terminal A; pB hears A and B. Both cover both
        # positions. pA's counterpart oA is unique to pA, so pA-oA is forced
        # even though pB also wants oA and "arrived" in the same batch.
        pieces = [Piece('pA', 'ZA', 'bell', 1, 6), Piece('pB', 'ZAB', 'bell', 1, 6)]
        originals = [Original('oA', 'A', 'bell', 3), Original('oB', 'B', 'bell', 5)]
        zones = {'ZA': ['A'], 'ZAB': ['A', 'B']}
        determined, adjacency = determined_pairs(pieces, originals, zones)
        self.assertEqual(adjacency['pA'], ('oA',))
        self.assertEqual(determined, (('pA', 'oA'), ('pB', 'oB')))

    def test_ambiguous_not_forced(self):
        pieces = [Piece('p', 'ZBC', 'bell', 1, 20)]
        originals = [Original('oB', 'B', 'bell', 5), Original('oC', 'C', 'bell', 15)]
        zones = {'ZBC': ['B', 'C']}
        determined, adjacency = determined_pairs(pieces, originals, zones)
        self.assertEqual(adjacency['p'], ('oB', 'oC'))
        self.assertEqual(determined, ())

    def test_tone_type_must_match(self):
        piece = Piece('p', 'ZA', 'bell', 1, 20)
        originals = [Original('oA', 'A', 'chime', 5)]
        zones = {'ZA': ['A']}
        determined, adjacency = determined_pairs([piece], originals, zones)
        self.assertEqual(adjacency['p'], ())
        self.assertEqual(determined, ())

    def test_closed_interval_inclusive(self):
        # position exactly on the endpoints is inside the closed interval
        piece = Piece('p', 'ZA', 'bell', 3, 7)
        originals = [Original('oA', 'A', 'bell', 3), Original('oB', 'A', 'bell', 7)]
        zones = {'ZA': ['A']}
        _, adjacency = determined_pairs([piece], originals, zones)
        self.assertEqual(adjacency['p'], ('oA', 'oB'))

    def test_inaudible_zone_no_candidate(self):
        piece = Piece('p', 'ZX', 'bell', 1, 20)
        originals = [Original('oA', 'A', 'bell', 5)]
        zones = {'ZX': ['B']}
        _, adjacency = determined_pairs([piece], originals, zones)
        self.assertEqual(adjacency['p'], ())

    def test_same_tone_distinct_originals_separate(self):
        pieces = [Piece('p1', 'ZA', 'bell', 1, 4), Piece('p2', 'ZA', 'bell', 6, 9)]
        originals = [Original('o1', 'A', 'bell', 2), Original('o2', 'A', 'bell', 8)]
        zones = {'ZA': ['A']}
        determined, adjacency = determined_pairs(pieces, originals, zones)
        self.assertEqual(adjacency, {'p1': ('o1',), 'p2': ('o2',)})
        self.assertEqual(determined, (('p1', 'o1'), ('p2', 'o2')))

def acoustic(scene, **body):
    return scene.call('desk', '/acoustic', body)


def ok(scene, status=200, **body):
    reply = acoustic(scene, **body)
    assert reply[0] == status, reply
    return reply[1]


THREE = {'A', 'B', 'C'}


def three_terminal_scene():
    """A Scene whose desk knows terminals A, B, C (example's Scene only A/B)."""
    from contextlib import ExitStack
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from desk.http import make_desk_handler
    from example import LiveHTTP, Relay, Scene
    from reconciliation.pull import TerminalLink
    from terminal.http import make_terminal_handler

    class Scene3(Scene):
        def __enter__(self):
            self.services = {}
            self.relays = {}
            stack = ExitStack()
            self.root = Path(stack.enter_context(TemporaryDirectory(prefix='hall-cues-')))
            stack.callback(self._shutdown)
            for terminal_id in sorted(THREE):
                self.reopen(terminal_id)
                self.relays[terminal_id] = Relay(
                    lambda terminal_id=terminal_id: self.services[terminal_id].url)
            self.reopen('desk')
            self.cleanup = stack.pop_all()
            return self

    return Scene3()


class AcousticHttpTests(unittest.TestCase):
    def _ready_two_terminal(self, scene):
        scene.open_shift()
        a = scene.issue('A', 'A')
        b = scene.issue('B', 'B')
        for order in (a, b):
            scene.deliver(order)
        return a, b

    def test_open_and_observe_payloads(self):
        with Scene() as scene:
            scene.open_shift()
            opened = ok(scene, action='open', shift_id='S1', zones={'ZA': ['A']})
            self.assertEqual(opened['zones'], {'ZA': ['A']})
            self.assertIn('policy', opened)
            self.assertTrue(opened['policy']['close_determined_first'])
            piece = ok(scene, action='observe', shift_id='S1', piece_id='P', zone='ZA',
                       tone_id='bell', positions=[2, 5])
            self.assertEqual(piece['piece'], {'piece_id': 'P', 'zone': 'ZA', 'tone_id': 'bell',
                                              'positions': [2, 5]})

    def test_observe_requires_booth(self):
        with Scene() as scene:
            scene.open_shift()
            reply = acoustic(scene, action='observe', shift_id='S1', piece_id='P', zone='ZA',
                             tone_id='bell', positions=[1, 2])
            self.assertEqual(reply, (409, {'error': 'booth_not_open', 'field': 'S1'}))

    def test_observe_argument_mismatch(self):
        with Scene() as scene:
            scene.open_shift()
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A']})
            ok(scene, action='observe', shift_id='S1', piece_id='P', zone='ZA', tone_id='bell', positions=[1, 3])
            reply = acoustic(scene, action='observe', shift_id='S1', piece_id='P', zone='ZA', tone_id='bell',
                             positions=[1, 4])
            self.assertEqual(reply[0], 409)
            self.assertEqual(reply[1]['error'], 'piece_argument_mismatch')

    def test_full_two_piece_seal_and_read(self):
        with Scene() as scene:
            a, b = self._ready_two_terminal(scene)
            scene.ring(a, 5)
            scene.ring(b, 7)
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A'], 'ZBC': ['A', 'B']})
            ok(scene, action='observe', shift_id='S1', piece_id='Pa', zone='ZA', tone_id='bell', positions=[4, 6])
            ok(scene, action='observe', shift_id='S1', piece_id='Pb', zone='ZBC', tone_id='bell', positions=[3, 9])
            inspect = ok(scene, action='inspect', shift_id='S1')
            self.assertTrue(inspect['can_seal'])
            self.assertEqual([e['piece_id'] for e in inspect['closeable_entries']], ['Pa', 'Pb'])
            seal = ok(scene, action='seal', shift_id='S1', request_id='K1')
            self.assertEqual(seal['state'], 'sealed')
            book = ok(scene, action='read', shift_id='S1', book_id=seal['book_id'])
            self.assertEqual([e['order_id'] for e in book['entries']], ['order:issue-A', 'order:issue-B'])
            self.assertTrue(all(e['source']['kind'] == 'piece' for e in book['entries']))

    def test_exclusive_kept_while_other_ambiguous_then_refine(self):
        with three_terminal_scene() as scene:
            scene.open_shift()
            a = scene.issue('A', 'A')
            b = scene.issue('B', 'B')
            c = scene.issue('C', 'C')
            for order in (a, b, c):
                scene.deliver(order)
            scene.ring(a, 5)
            scene.ring(b, 7)
            scene.ring(c, 9)
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A'], 'ZBC': ['B', 'C']})
            ok(scene, action='observe', shift_id='S1', piece_id='Pa', zone='ZA', tone_id='bell', positions=[4, 6])
            ok(scene, action='observe', shift_id='S1', piece_id='Pb', zone='ZBC', tone_id='bell', positions=[6, 10])
            inspect = ok(scene, action='inspect', shift_id='S1')
            self.assertFalse(inspect['can_seal'])
            # 甲 is closeable even though 乙 is still ambiguous (determined first)
            self.assertEqual([e['order_id'] for e in inspect['closeable_entries']], [a['order_id']])
            self.assertEqual([u['piece_id'] for u in inspect['unassigned_pieces']], ['Pb'])
            self.assertEqual(inspect['unassigned_pieces'][0]['reason'], 'ambiguous')
            pending = ok(scene, status=202, action='seal', shift_id='S1', request_id='K1')
            self.assertEqual(pending['state'], 'pending')
            self.assertEqual([s['order_id'] for s in pending['signed_now']], [a['order_id']])
            # narrow 乙 to cover only c
            ok(scene, action='refine', shift_id='S1', piece_id='Pb', positions=[8, 10])
            after = ok(scene, action='inspect', shift_id='S1')
            # A was signed during the pending seal K1; C is newly determined
            self.assertEqual([e['order_id'] for e in after['signed_entries']], [a['order_id']])
            self.assertEqual([e['order_id'] for e in after['closeable_entries']], [c['order_id']])
            self.assertEqual([u['piece_id'] for u in after['unassigned_pieces']], [])
            # replaying the still-pending seal recomputes and signs C, still pending on B
            resumed = ok(scene, status=202, action='seal', shift_id='S1', request_id='K1')
            self.assertEqual(resumed['state'], 'pending')
            self.assertEqual([s['order_id'] for s in resumed['signed_now']], [c['order_id']])
            ok(scene, action='missing', shift_id='S1', order_id=b['order_id'],
               evidence={'note': 'B 无声'})
            done = ok(scene, action='seal', shift_id='S1', request_id='K2')
            self.assertEqual(done['state'], 'sealed')
            book = ok(scene, action='read', shift_id='S1', book_id=done['book_id'])
            kinds = {e['order_id']: e['source']['kind'] for e in book['entries']}
            self.assertEqual(kinds, {a['order_id']: 'piece', b['order_id']: 'missing', c['order_id']: 'piece'})

    def test_missing_requires_no_candidate(self):
        with Scene() as scene:
            a, b = self._ready_two_terminal(scene)
            scene.ring(a, 5)
            scene.ring(b, 7)
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A'], 'ZBC': ['A', 'B']})
            # file missing evidence while a piece still could fit b -> does not help
            ok(scene, action='observe', shift_id='S1', piece_id='Pb', zone='ZBC', tone_id='bell', positions=[6, 8])
            ok(scene, action='missing', shift_id='S1', order_id=b['order_id'], evidence={'note': 'x'})
            inspect = ok(scene, action='inspect', shift_id='S1')
            # b is actually determined (only Pb fits), so both close as piece; but
            # a has no piece and needs missing evidence before it can close face a
            self.assertIn(a['order_id'], [blk['order_id'] for blk in inspect['blockers']])
            self.assertEqual(inspect['blockers'][0]['reason'], 'missing_evidence_required')

    def test_late_evidence_cannot_steal_signed(self):
        with Scene() as scene:
            a, b = self._ready_two_terminal(scene)
            scene.ring(a, 5)
            scene.ring(b, 7)
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A'], 'ZBC': ['A', 'B']})
            ok(scene, action='observe', shift_id='S1', piece_id='Pa', zone='ZA', tone_id='bell', positions=[4, 6])
            ok(scene, action='observe', shift_id='S1', piece_id='Pb', zone='ZBC', tone_id='bell', positions=[3, 9])
            seal = ok(scene, action='seal', shift_id='S1', request_id='K1')
            self.assertEqual(seal['state'], 'sealed')
            # after sealing, observe / refine / missing are refused
            self.assertEqual(acoustic(scene, action='observe', shift_id='S1', piece_id='Pz', zone='ZA',
                                      tone_id='bell', positions=[1, 2])[0], 409)
            self.assertEqual(acoustic(scene, action='refine', shift_id='S1', piece_id='Pa',
                                      positions=[5, 6])[0], 409)
            self.assertEqual(acoustic(scene, action='missing', shift_id='S1', order_id=a['order_id'],
                                      evidence={'note': 'late'})[0], 409)

    def test_sealed_book_survives_restart_and_replays(self):
        with Scene() as scene:
            a, b = self._ready_two_terminal(scene)
            scene.ring(a, 5)
            scene.ring(b, 7)
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A'], 'ZBC': ['A', 'B']})
            ok(scene, action='observe', shift_id='S1', piece_id='Pa', zone='ZA', tone_id='bell', positions=[4, 6])
            ok(scene, action='observe', shift_id='S1', piece_id='Pb', zone='ZBC', tone_id='bell', positions=[3, 9])
            seal = ok(scene, action='seal', shift_id='S1', request_id='K1')
            book = ok(scene, action='read', shift_id='S1', book_id=seal['book_id'])
            scene.reopen('desk')
            replay = ok(scene, action='read', shift_id='S1', book_id=seal['book_id'])
            self.assertEqual(replay, dict(book, action='read'))
            # the same seal request replays its recorded answer
            self.assertEqual(ok(scene, action='seal', shift_id='S1', request_id='K1'), seal)
            # reissuing with different arguments for the same request is refused
            self.assertEqual(acoustic(scene, action='seal', shift_id='S9', request_id='K1')[0], 409)

    def test_unknown_actions_and_books(self):
        with Scene() as scene:
            scene.open_shift()
            self.assertEqual(acoustic(scene, action='nope', shift_id='S1')[1]['error'], 'unknown_action')
            self.assertEqual(acoustic(scene, action='read', shift_id='S1', book_id='missing')[0], 404)
            # unknown shift
            ok(scene, action='open', shift_id='S1', zones={})
            reply = acoustic(scene, action='inspect', shift_id='S1')
            self.assertEqual(reply[0], 200)
            reply = acoustic(scene, action='inspect', shift_id='S9')
            self.assertEqual(reply, (404, {'error': 'unknown_shift', 'field': 'S9'}))

    def test_ordinary_flow_unchanged(self):
        # the ordinary cue handover still works alongside the acoustic ledger
        with Scene() as scene:
            scene.open_shift()
            order = scene.issue('A', 'A')
            scene.deliver(order)
            receipt = scene.ring(order, 1)
            ok(scene, action='open', shift_id='S1', zones={'ZA': ['A']})
            self.assertEqual(scene.close_shift()['book']['entries'],
                             [{'cue_ids': ['A'], 'receipt': receipt}])


if __name__ == '__main__':
    unittest.main()
