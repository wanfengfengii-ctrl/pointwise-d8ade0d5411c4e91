import unittest

from example import Scene, expect


class MergeTests(unittest.TestCase):
    def test_retained_rung(self):
        self.check_retained(already_rang=True)

    def test_retained_unrung(self):
        self.check_retained(already_rang=False)

    def check_retained(self, *, already_rang):
        with Scene() as scene:
            scene.open_shift()
            left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
            scene.deliver(left)
            if already_rang:
                scene.lose_ring_reply(left, 1)
                old_receipt, = scene.events('A')
            else:
                self.assertEqual(scene.events('A'), [])
                old_receipt = None
            scene.relays['A'].online = False
            merged = scene.merged()
            self.assertEqual((merged['merge_state'], merged['sound_state'], merged['kept_order_id']),
                             ('established', 'unresolved', left['order_id']))
            self.assertIsNone(merged['receipt'])
            for cue in ('A', 'B'):
                result = scene.status(cue_id=cue)
                self.assertEqual((result['merge_state'], result['sound_state']), ('established', 'unresolved'))
                self.assertIsNone(result['receipt'])
            scene.reopen('B')
            self.assertEqual(scene.issue('B', 'B'), right)
            delivery = scene.deliver(right)
            self.assertEqual((delivery['state'], delivery['received']), ('retired', False))
            self.assertEqual(scene.ring(right, 2, status=409)['error'], 'order_retired')
            scene.reopen('A')
            receipt = scene.ring(left, 1)
            if already_rang:
                self.assertEqual(receipt, old_receipt)
            self.assertEqual(scene.events('A'), [receipt])
            self.assertEqual(scene.events('B'), [])
            scene.relays['A'].online = True
            self.assertEqual(scene.status(cue_id='A')['receipt'], receipt)
            self.assertEqual(scene.status(cue_id='B')['receipt'], receipt)
            self.assertEqual(scene.status(order=right)['sound_state'], 'retired')
            self.assertEqual(scene.merged(), merged)

    def test_retirement_reply_lost(self):
        with Scene() as scene:
            scene.open_shift()
            left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
            scene.deliver(left)
            scene.deliver(right)
            scene.relays['A'].online = False
            scene.relays['B'].drop_next = '/retire'
            pending = scene.merged(status=202)
            self.assertEqual(pending['merge_state'], 'pending')
            self.assertIsNone(pending['kept_order_id'])
            self.assertEqual(scene.status(cue_id='A')['source_order_id'], left['order_id'])
            before = scene.terminal_result(right)
            self.assertEqual(before['state'], 'retired')
            scene.reopen('B')
            scene.reopen('desk')
            self.assertEqual(scene.terminal_result(right), before)
            self.assertEqual(scene.merged(left='B', right='A', status=409)['error'], 'request_argument_mismatch')
            resumed = scene.merged()
            self.assertEqual(resumed['kept_order_id'], left['order_id'])
            self.assertIsNone(resumed['receipt'])
            self.assertEqual(scene.ring(right, 2, status=409)['error'], 'order_retired')
            self.assertEqual(scene.events('B'), [])
            self.assertEqual(scene.ring(left, 1)['order_id'], left['order_id'])

    def test_two_rings_conflict(self):
        with Scene() as scene:
            scene.open_shift()
            left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
            scene.deliver(left)
            scene.deliver(right)
            a, b = scene.ring(left, 1), scene.ring(right, 2)
            conflict = scene.merged(status=409)
            self.assertEqual((conflict['merge_state'], conflict['error']), ('conflict', 'both_rang'))
            scene.reopen('desk')
            self.assertEqual(scene.merged(status=409), conflict)
            for cue, receipt in (('A', a), ('B', b)):
                answer = scene.status(cue_id=cue)
                self.assertEqual(answer['merge_state'], 'independent')
                self.assertEqual(answer['receipt'], receipt)

    def test_other_rang_first(self):
        for left_also_rang in (True, False):
            with self.subTest(left_also_rang=left_also_rang), Scene() as scene:
                scene.open_shift()
                left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
                scene.deliver(left)
                scene.deliver(right)
                b = scene.ring(right, 1)
                self.assertEqual(expect(scene.call('B', '/retire', right))['receipt'], b)
                scene.relays['A'].online = False
                if left_also_rang:
                    a = scene.ring(left, 2)
                pending = scene.merged(status=202)
                self.assertEqual(pending['merge_state'], 'pending')
                self.assertIsNone(pending['receipt'])
                self.assertEqual(scene.status(cue_id='A')['source_order_id'], left['order_id'])
                self.assertEqual(scene.status(cue_id='B')['receipt'], b)
                scene.reopen('desk')
                scene.relays['A'].online = True
                if left_also_rang:
                    self.assertEqual(scene.merged(status=409)['merge_state'], 'conflict')
                    self.assertEqual(scene.status(cue_id='A')['receipt'], a)
                    self.assertEqual(scene.status(cue_id='B')['receipt'], b)
                    self.assertEqual(scene.events('A'), [a])
                else:
                    self.assertEqual(scene.merged()['kept_order_id'], right['order_id'])
                    self.assertEqual(scene.status(cue_id='A')['receipt'], b)
                    self.assertEqual(scene.status(order=left)['sound_state'], 'retired')
                    self.assertEqual(scene.ring(left, 2, status=409)['error'], 'order_retired')
                    self.assertEqual(scene.events('A'), [])
                self.assertEqual(scene.events('B'), [b])

    def test_only_left_reachable_and_overlapping_requests(self):
        with Scene() as scene:
            scene.open_shift()
            left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
            scene.deliver(right)
            scene.relays['A'].online = False
            scene.relays['B'].online = False
            self.assertEqual(scene.merged(status=202)['merge_state'], 'pending')
            self.assertEqual(scene.merged(request_id='M2', left='B', right='A', status=409)['error'],
                             'cue_reserved_for_merge')
            scene.relays['A'].online = True
            self.assertEqual(scene.merged()['kept_order_id'], right['order_id'])
            self.assertEqual(scene.terminal_result(left)['state'], 'retired')
            self.assertEqual(scene.ring(right, 1)['order_id'], right['order_id'])
