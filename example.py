import json
import threading
from contextlib import ExitStack
from http.client import RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit

from cue_service import encode, request_json
from desk.http import make_desk_handler
from reconciliation.pull import TerminalLink
from terminal.http import make_terminal_handler


def draft():
    return json.loads(Path(__file__).with_name('sample.json').read_text(encoding='utf-8'))


def query(path, **arguments):
    return path + '?' + urlencode(arguments)


def expect(reply, expected_status=200):
    status, body = reply
    if status != expected_status:
        raise AssertionError(f'Expected HTTP {expected_status}, received {status}: {body}')
    return body


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    if actual != expected or downstream_actual != downstream_expected:
        raise AssertionError((case_id, expected, actual, downstream_expected, downstream_actual))
    print('POINTWISE_SCENARIO ' + encode({'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
                                           'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
                                           'code_paths': code_paths, 'oracle': oracle}))


class LiveHTTP:
    def __init__(self, handler):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.02})
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class Relay:
    def __init__(self, endpoint):
        self.endpoint = endpoint
        self.online = True
        self.drop_next = None
        self.rewrite = {}
        self.reply_transforms = {}
        relay = self

        class Forward(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                self.forward()

            def do_POST(self):
                self.forward()

            def forward(self):
                if relay.online:
                    target = relay.rewrite.get(self.path, self.path)
                    data = None
                    if self.command == 'POST':
                        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                    status, result = request_json(relay.endpoint() + target, data)
                    if self.path in relay.reply_transforms:
                        result = relay.reply_transforms[self.path](result)
                    if relay.drop_next == urlsplit(self.path).path:
                        relay.drop_next = None
                        self.close_connection = True
                        return
                else:
                    status, result = 503, {'error': 'terminal_link_unavailable'}
                payload = encode(result).encode('utf-8')
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.http = LiveHTTP(Forward)


class Scene:
    def __enter__(self):
        self.services = {}
        self.relays = {}
        with ExitStack() as startup:
            self.root = Path(startup.enter_context(TemporaryDirectory(prefix='hall-cues-')))
            startup.callback(self._shutdown)
            for terminal_id in ('A', 'B'):
                self.reopen(terminal_id)
                self.relays[terminal_id] = Relay(lambda terminal_id=terminal_id: self.services[terminal_id].url)
            self.reopen('desk')
            self.cleanup = startup.pop_all()
        return self

    def __exit__(self, *errors):
        return self.cleanup.__exit__(*errors)

    def _shutdown(self):
        for relay in self.relays.values():
            relay.http.close()
        for service in self.services.values():
            service.close()

    def reopen(self, role):
        old = self.services.pop(role, None)
        if old is not None:
            old.close()
        db = self.root / f'{role}.sqlite3'
        if role == 'desk':
            link = TerminalLink({name: relay.http.url for name, relay in self.relays.items()})
            handler = make_desk_handler(db, link)
        else:
            handler = make_terminal_handler(db, role)
        self.services[role] = LiveHTTP(handler)

    def call(self, service, path, body=None):
        return request_json(self.services[service].url + path, body)

    def open_shift(self):
        expect(self.call('desk', '/freeze', draft()))
        return expect(self.call('desk', '/start', {'shift_id': 'S1', 'edition_id': 'E1'}))

    def issue(self, cue_id, terminal_id, *, status=200, request_id=None):
        body = {'request_id': request_id or f'issue-{cue_id}', 'shift_id': 'S1',
                'cue_id': cue_id, 'terminal_id': terminal_id}
        return expect(self.call('desk', '/issue', body), status)

    def deliver(self, order, *, terminal_id=None, status=200):
        return expect(self.call(terminal_id or order['terminal_id'], '/receive', order), status)

    def ring(self, order, position, *, terminal_id=None, status=200):
        body = {'order_id': order['order_id'], 'event_position': position}
        return expect(self.call(terminal_id or order['terminal_id'], '/ring', body), status)

    def lose_ring_reply(self, order, position):
        relay = self.relays[order['terminal_id']]
        relay.drop_next = '/ring'
        try:
            request_json(relay.http.url + '/ring', {'order_id': order['order_id'], 'event_position': position})
        except RemoteDisconnected:
            return
        raise AssertionError('the ring reply was delivered')

    def merged(self, *, status=200, request_id='M1', left='A', right='B'):
        body = {'request_id': request_id, 'shift_id': 'S1', 'left_cue_id': left, 'right_cue_id': right}
        return expect(self.call('desk', '/merge', body), status)

    def status(self, *, cue_id=None, order=None):
        if order is None:
            path = query('/status', shift_id='S1', cue_id=cue_id)
        else:
            path = query('/status', order_id=order['order_id'])
        return expect(self.call('desk', path))

    def terminal_result(self, order):
        return expect(self.call(order['terminal_id'], query('/result', order_id=order['order_id'])))

    def events(self, terminal_id):
        return expect(self.call(terminal_id, '/events'))['events']

    def close_shift(self, *, status=200, request_id='K1'):
        return expect(self.call('desk', '/close', {'request_id': request_id, 'shift_id': 'S1'}), status)

    def book(self, book_id, *, status=200):
        return expect(self.call('desk', query('/books', book_id=book_id)), status)


def acoustic_call(scene, **body):
    return scene.call('desk', '/acoustic', body)


def acoustic_ok(scene, expected_status=200, **body):
    status, body = acoustic_call(scene, **body)
    if status != expected_status:
        raise AssertionError(f'Expected HTTP {expected_status}, received {status}: {body}')
    return body


def acoustic_scenario(scene):
    a, b = scene.issue('A', 'A'), scene.issue('B', 'B')
    scene.deliver(a)
    scene.deliver(b)
    scene.ring(a, 5)
    scene.ring(b, 7)
    acoustic_ok(scene, action='open', shift_id='S1', zones={'ZA': ['A'], 'ZAB': ['A', 'B']})
    acoustic_ok(scene, action='observe', shift_id='S1', piece_id='Pwide', zone='ZAB', tone_id='bell', positions=[3, 9])
    ambiguous = acoustic_ok(scene, action='inspect', shift_id='S1')
    acoustic_ok(scene, action='observe', shift_id='S1', piece_id='Pnarrow', zone='ZA', tone_id='bell', positions=[4, 6])
    decided = acoustic_ok(scene, action='inspect', shift_id='S1')
    seal = acoustic_ok(scene, action='seal', shift_id='S1', request_id='K1')
    book = acoustic_ok(scene, action='read', shift_id='S1', book_id=seal['book_id'])
    scenario(
        'v9.acoustic_determined_first',
        {'originals': {'A': 5, 'B': 7}, 'zones': {'ZA': ['A'], 'ZAB': ['A', 'B']},
         'pieces': {'Pwide': {'zone': 'ZAB', 'positions': [3, 9]},
                    'Pnarrow': {'zone': 'ZA', 'positions': [4, 6]}}},
        {'wide_only_can_seal': False, 'wide_only_closeable': [], 'wide_only_reason': 'ambiguous',
         'both_closeable': [['Pnarrow', 'order:issue-A'], ['Pwide', 'order:issue-B']],
         'book_orders': ['order:issue-A', 'order:issue-B']},
        {'wide_only_can_seal': ambiguous['can_seal'], 'wide_only_closeable':
            [[e['piece_id'], e['order_id']] for e in ambiguous['closeable_entries']],
         'wide_only_reason': ambiguous['unassigned_pieces'][0]['reason'],
         'both_closeable': [[e['piece_id'], e['order_id']] for e in decided['closeable_entries']],
         'book_orders': [e['order_id'] for e in book['entries']]},
        {'sources': {'order:issue-A': 'Pnarrow', 'order:issue-B': 'Pwide'}, 'can_seal_before': False},
        {'sources': {e['order_id']: e['source']['piece_id'] for e in book['entries']},
         'can_seal_before': ambiguous['can_seal']},
        ['acoustic/model.py', 'acoustic/service.py', 'acoustic/store.py', 'desk/http.py'],
        '宽片单独时对甲乙两台都可听、不能分辨出处，不得强配；窄片只可听甲台，锁定了甲的唯一对证，于是甲、乙各自确定，'
        '先来先占不会抢走甲片的对证。结册后出处可查。')


def main():
    with Scene() as scene:
        scene.open_shift()
        left, right = scene.issue('A', 'A'), scene.issue('B', 'B')
        scene.deliver(left)
        scene.lose_ring_reply(left, 1)
        scene.relays['A'].online = False
        merged = scene.merged()
        late = scene.deliver(right)
        rejection = scene.ring(right, 2, status=409)
        scene.close_shift(status=202)
        scene.reopen('A')
        scene.relays['A'].online = True
        a = scene.status(cue_id='A')
        b = scene.status(cue_id='B')
        if a['receipt'] is None or a['receipt'] != b['receipt']:
            raise AssertionError('the original cue numbers must show the same receipt')
        closed = scene.close_shift()['book']
        scene.reopen('desk')
        replay = scene.book(closed['book_id'])
        if closed != replay:
            raise AssertionError('the fixed book changed after restart')
        scenario('v5.retained_rung', {'left_order': left, 'right_order': right, 'event_positions_attempted': [1, 2]},
                 {'merge': 'established', 'at_merge': 'unresolved', 'late_delivery': 'retired', 'late_ring': 'order_retired',
                  'rings': {'A': 1, 'B': 0}},
                 {'merge': merged['merge_state'], 'at_merge': merged['sound_state'], 'late_delivery': late['state'],
                  'late_ring': rejection['error'], 'rings': {name: len(scene.events(name)) for name in ('A', 'B')}},
                 {'source': 'order:issue-A', 'entries': [['A', 'B']], 'edition': 'E1'},
                 {'source': b['source_order_id'], 'entries': [entry['cue_ids'] for entry in replay['entries']],
                  'edition': replay['edition_id']},
                 ['desk/merge.py', 'terminal/disposition.py', 'reconciliation/status.py', 'handover/entries.py'],
                 '甲在链路断开前已提交一次，乙旧单在退出后才投递。只有甲的原执应被归给两个提示并入册一次。')
    with Scene() as scene:
        scene.open_shift()
        acoustic_scenario(scene)


if __name__ == '__main__':
    main()
