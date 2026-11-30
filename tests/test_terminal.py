import unittest

from example import Scene, query


class TerminalTests(unittest.TestCase):
    def test_offline_ring(self):
        with Scene() as scene:
            scene.open_shift()
            order = scene.issue('A', 'A')
            self.assertTrue(scene.deliver(order)['received'])
            scene.relays['A'].online = False
            scene.reopen('A')
            receipt = scene.ring(order, 7)
            self.assertEqual(scene.events('A'), [receipt])
            self.assertEqual((receipt['event_position'], receipt['terminal_sequence'], receipt['tone_source']),
                             (7, 1, 'hall-chime/v1'))
            self.assertEqual((receipt['order_id'], receipt['terminal_id'], receipt['edition_id']), ('order:issue-A', 'A', 'E1'))
            self.assertIsNone(scene.status(order=order)['receipt'])
            scene.relays['A'].online = True
            self.assertEqual(scene.status(order=order)['receipt'], receipt)

    def test_wrong_terminal(self):
        with Scene() as scene:
            scene.open_shift()
            order = scene.issue('A', 'A')
            self.assertEqual(scene.deliver(order, terminal_id='B', status=409)['error'], 'wrong_terminal')
            self.assertEqual(scene.ring(order, 1, terminal_id='B', status=404)['error'], 'order_not_received')
            self.assertEqual(scene.ring(order, 1, status=404)['error'], 'order_not_received')
            self.assertEqual(scene.events('B'), [])
            scene.deliver(order)
            scene.relays['A'].online = False
            self.assertEqual(scene.ring(order, 1)['terminal_id'], 'A')
            self.assertEqual(len(scene.events('A')), 1)

    def test_evidence_binding(self):
        with Scene() as scene:
            scene.open_shift()
            first, other = scene.issue('A', 'A'), scene.issue('B', 'A')
            scene.deliver(first)
            scene.deliver(other)
            a = scene.ring(first, 1)
            b = scene.ring(other, 2)
            self.assertEqual(a['tone_id'], b['tone_id'])
            target = query('/result', order_id=first['order_id'])
            relay = scene.relays['A']
            relay.rewrite[target] = query('/result', order_id=other['order_id'])
            wrong = scene.status(order=first)
            self.assertEqual(wrong['sound_state'], 'unresolved')
            self.assertIsNone(wrong['receipt'])
            del relay.rewrite[target]
            relay.reply_transforms[target] = lambda result: dict(result, receipt=dict(result['receipt'], event_position=0))
            self.assertEqual(scene.status(order=first)['sound_state'], 'unresolved')
            del relay.reply_transforms[target]
            self.assertEqual(scene.status(order=first)['receipt'], a)
            relay.rewrite[target] = query('/result', order_id=other['order_id'])
            self.assertEqual(scene.status(order=first)['receipt'], a)

    def test_lost_reply_reopens(self):
        with Scene() as scene:
            scene.open_shift()
            order = scene.issue('A', 'A')
            scene.deliver(order)
            scene.lose_ring_reply(order, 4)
            original, = scene.events('A')
            scene.reopen('A')
            scene.reopen('desk')
            self.assertEqual(scene.issue('A', 'A'), order)
            self.assertEqual(scene.issue('A', 'B', status=409)['error'], 'request_argument_mismatch')
            self.assertEqual(scene.ring(order, 4), original)
            self.assertEqual(scene.ring(order, 5, status=409)['error'], 'ring_argument_mismatch')
            self.assertEqual(scene.deliver(order)['receipt'], original)
            self.assertEqual(scene.events('A'), [original])
            self.assertEqual(scene.status(cue_id='A')['receipt'], original)
