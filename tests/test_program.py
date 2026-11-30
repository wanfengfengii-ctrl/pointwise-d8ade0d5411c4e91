import unittest

from example import Scene, draft, expect, query


class ProgramTests(unittest.TestCase):
    def test_freezes_and_opens(self):
        with Scene() as scene:
            document = draft()
            document['cues'] = document['cues'][:2]
            self.assertEqual(expect(scene.call('desk', '/freeze', document)), {'edition_id': 'E1', 'state': 'frozen'})
            shift = expect(scene.call('desk', '/start', {'shift_id': 'S1', 'edition_id': 'E1'}))
            self.assertEqual(shift, {'shift_id': 'S1', 'edition_id': 'E1', 'book_id': None, 'state': 'open'})
            self.assertEqual(expect(scene.call('desk', query('/editions', edition_id='E1'))), document)

    def test_missing_tone_cannot_open(self):
        with Scene() as scene:
            document = draft()
            document['cues'][0]['tone_id'] = 'missing'
            answer = expect(scene.call('desk', '/freeze', document), 422)
            self.assertEqual(answer, {'error': 'unknown_tone', 'field': 'missing'})
            self.assertEqual(expect(scene.call('desk', '/start', {'shift_id': 'S1', 'edition_id': 'E1'}), 404)['error'],
                             'unknown_edition')
            self.assertEqual(expect(scene.call('desk', query('/shifts', shift_id='S1')), 404)['error'], 'unknown_shift')

    def test_identity_and_pair_validation(self):
        with Scene() as scene:
            for key, error in (('signs', 'duplicate_sign'), ('cues', 'duplicate_cue'), ('tones', 'duplicate_tone')):
                with self.subTest(key=key):
                    document = draft()
                    document[key].append(document[key][0].copy())
                    self.assertEqual(expect(scene.call('desk', '/freeze', document), 422)['error'], error)
            for pair, error in ((['A', 'A'], 'invalid_pair'), (['A', 'unknown'], 'invalid_pair'),
                                (['B', 'A'], 'duplicate_pair')):
                with self.subTest(pair=pair):
                    document = draft()
                    document['pairs'].append(pair)
                    self.assertEqual(expect(scene.call('desk', '/freeze', document), 422)['error'], error)
            document = draft()
            document['cues'][0]['sign_id'] = 'missing'
            self.assertEqual(expect(scene.call('desk', '/freeze', document), 422)['error'], 'unknown_sign')
            self.assertEqual(expect(scene.call('desk', query('/editions', edition_id='E1')), 404)['error'], 'unknown_edition')

    def test_edition_pinning(self):
        with Scene() as scene:
            first = draft()
            first['signs'][0]['title'] = '策展员录入的展签'
            second = draft()
            second['edition_id'] = 'E2'
            second['tones'][0]['source'] = 'hall-chime/v2'
            self.assertEqual(first['cues'][0]['label'], second['cues'][0]['label'])
            expect(scene.call('desk', '/freeze', first))
            expect(scene.call('desk', '/freeze', second))
            expect(scene.call('desk', '/start', {'shift_id': 'S1', 'edition_id': 'E1'}))
            scene.reopen('desk')
            self.assertEqual(expect(scene.call('desk', query('/shifts', shift_id='S1')))['edition_id'], 'E1')
            self.assertEqual(expect(scene.call('desk', query('/editions', edition_id='E1'))), first)
            order = scene.issue('A', 'A')
            self.assertEqual((order['edition_id'], order['sign_id'], order['tone_source']),
                             ('E1', 'S-A', 'hall-chime/v1'))
            second['edition_id'] = 'E1'
            self.assertEqual(expect(scene.call('desk', '/freeze', second), 409)['error'], 'edition_already_frozen')
