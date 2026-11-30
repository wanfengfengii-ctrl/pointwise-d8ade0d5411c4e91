import unittest

from example import Scene, expect, query, scenario


class HandoverTests(unittest.TestCase):
    def test_close_waits_and_resumes(self):
        with Scene() as scene:
            scene.open_shift()
            order = scene.issue('A', 'A')
            scene.deliver(order)
            scene.relays['A'].online = False
            receipt = scene.ring(order, 1)
            pending = scene.close_shift(status=202)
            self.assertEqual(pending, {'close_state': 'pending', 'book': None, 'unresolved_order_ids': [order['order_id']]})
            self.assertEqual(scene.book('book:S1', status=404)['error'], 'unknown_book')
            scene.reopen('desk')
            wrong = expect(scene.call('desk', '/close', {'shift_id': 'S2', 'request_id': 'K1'}), 409)
            self.assertEqual(wrong['error'], 'request_argument_mismatch')
            scene.relays['A'].online = True
            book = scene.close_shift()['book']
            self.assertEqual(book['entries'], [{'cue_ids': ['A'], 'receipt': receipt}])
            self.assertEqual(scene.issue('B', 'B', status=409)['error'], 'shift_closed')
            self.assertEqual(scene.issue('A', 'A'), order)

    def test_missing_original(self):
        with Scene() as scene:
            scene.open_shift()
            first, unseen = scene.issue('A', 'A'), scene.issue('C', 'B')
            scene.deliver(first)
            scene.deliver(unseen)
            a = scene.ring(first, 1)
            self.assertEqual(scene.status(order=first)['receipt'], a)
            scene.relays['B'].online = False
            b = scene.ring(unseen, 2)
            first_close = scene.close_shift(status=202)
            self.assertIsNone(first_close['book'])
            self.assertEqual(first_close['unresolved_order_ids'], [unseen['order_id']])
            self.assertEqual(expect(scene.call('desk', query('/shifts', shift_id='S1')))['state'], 'open')
            scene.relays['B'].online = True
            self.assertEqual([entry['receipt'] for entry in scene.close_shift()['book']['entries']], [a, b])

    def test_alias_projection_and_one_event(self):
        with Scene() as scene:
            scene.open_shift()
            left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
            scene.deliver(left)
            scene.deliver(right)
            self.assertEqual(scene.merged()['kept_order_id'], left['order_id'])
            receipt = scene.ring(left, 1)
            close = scene.close_shift()
            scene.reopen('desk')
            scene.reopen('A')
            scene.reopen('B')
            for cue in ('A', 'B'):
                answer = scene.status(cue_id=cue)
                self.assertEqual((answer['merge_state'], answer['source_order_id']), ('established', left['order_id']))
                self.assertEqual(answer['receipt'], receipt)
            self.assertEqual(scene.status(order=left)['receipt'], receipt)
            terminal_b = scene.status(order=right)
            self.assertEqual((terminal_b['sound_state'], terminal_b['source_order_id']), ('retired', right['order_id']))
            self.assertEqual(terminal_b['evidence'], right)
            self.assertIsNone(terminal_b['receipt'])
            self.assertEqual(scene.events('A'), [receipt])
            self.assertEqual(scene.events('B'), [])
            self.assertEqual(close['book']['entries'], [{'cue_ids': ['A', 'B'], 'receipt': receipt}])
            self.assertEqual(scene.close_shift(), close)
            self.assertEqual(scene.book(close['book']['book_id']), close['book'])

    def test_event_order_and_immutable_read(self):
        with Scene() as scene:
            scene.open_shift()
            left, right, independent = scene.issue('A', 'A'), scene.issue('B', 'B'), scene.issue('C', 'B')
            scene.deliver(left)
            scene.deliver(independent)
            scene.relays['A'].online = False
            self.assertEqual(scene.merged()['kept_order_id'], left['order_id'])
            self.assertEqual(scene.terminal_result(right)['state'], 'retired')
            a = scene.ring(left, 10)
            c = scene.ring(independent, 20)
            self.assertEqual(a['tone_id'], c['tone_id'])
            self.assertEqual(scene.status(order=independent)['receipt'], c)
            self.assertIsNone(scene.status(order=left)['receipt'])
            scene.relays['A'].online = True
            self.assertEqual(scene.status(order=left)['receipt'], a)
            first = scene.close_shift()
            scene.reopen('desk')
            self.assertEqual(scene.close_shift(), first)
            book = scene.book(first['book']['book_id'])
            self.assertEqual(book, first['book'])
            self.assertEqual(book['entries'], [{'cue_ids': ['A', 'B'], 'receipt': a}, {'cue_ids': ['C'], 'receipt': c}])
            events = scene.events('A') + scene.events('B')
            scenario('v8.event_order', {'ring_order': [10, 20], 'pull_order': [20, 10], 'merged_cues': ['A', 'B']},
                     [{'order': 'order:issue-A', 'position': 10}, {'order': 'order:issue-C', 'position': 20}],
                     [{'order': event['order_id'], 'position': event['event_position']} for event in events],
                     {'edition': 'E1', 'entries': [{'cues': ['A', 'B'], 'position': 10, 'order': 'order:issue-A'},
                                                    {'cues': ['C'], 'position': 20, 'order': 'order:issue-C'}]},
                     {'edition': book['edition_id'], 'entries': [{'cues': entry['cue_ids'],
                                                                  'position': entry['receipt']['event_position'],
                                                                  'order': entry['receipt']['order_id']} for entry in book['entries']]},
                     ['terminal/receipts.py', 'reconciliation/observations.py', 'handover/entries.py', 'handover/archive.py'],
                     '现场先执行 A 再执行 C，序位分别为 10 和 20。A/B 对应 A 的一条实响，C 独立入册，逆序核回不影响排序。')
            self.assertEqual(scene.book('missing-book', status=404)['error'], 'unknown_book')

    def test_empty_book(self):
        with Scene() as scene:
            scene.open_shift()
            order = scene.issue('A', 'A')
            self.assertEqual(expect(scene.call('A', '/retire', order))['state'], 'retired')
            self.assertEqual(scene.close_shift()['book']['entries'], [])
            self.assertEqual(scene.events('A'), [])

    def test_close_uses_final_outcome_of_pending_merge(self):
        with Scene() as scene:
            scene.open_shift()
            left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
            scene.deliver(left)
            receipt = scene.ring(left, 1)
            scene.relays['A'].online = False
            scene.relays['B'].drop_next = '/retire'
            self.assertEqual(scene.merged(status=202)['merge_state'], 'pending')
            self.assertEqual(scene.terminal_result(right)['state'], 'retired')
            scene.relays['A'].online = True
            self.assertEqual(scene.close_shift()['book']['entries'], [{'cue_ids': ['A', 'B'], 'receipt': receipt}])
            self.assertEqual(scene.merged()['receipt'], receipt)
