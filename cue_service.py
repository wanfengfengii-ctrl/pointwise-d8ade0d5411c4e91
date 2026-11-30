import json
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Problem(Exception):
    def __init__(self, status, code, field=None):
        super().__init__(code)
        self.status = status
        self.payload = {'error': code}
        if field is not None:
            self.payload['field'] = field


def text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise Problem(400, 'invalid_text', field)
    return value


def positive_integer(value):
    return type(value) is int and 0 < value <= 2**63 - 1


def fields(data, *names):
    if not isinstance(data, dict) or data.keys() != set(names):
        raise Problem(400, 'invalid_fields', ', '.join(names))
    return tuple(data[name] for name in names)


def array(value, field):
    if not isinstance(value, list):
        raise Problem(400, 'expected_array', field)
    return value


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


@contextmanager
def database(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db, *, write=True):
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(db, schemas):
    db.executescript('\n'.join(schemas))


def request_json(url, body=None, *, timeout=3):
    data = None if body is None else encode(body).encode('utf-8')
    headers = {} if data is None else {'Content-Type': 'application/json'}
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(Request(url, data=data, headers=headers), timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        return response.code, json.load(response)


def json_handler(dispatch):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.handle_json()

        def do_POST(self):
            self.handle_json()

        def log_message(self, format, *args):
            pass

        def handle_json(self):
            try:
                try:
                    parsed = urlsplit(self.path)
                    query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True)
                    if any(len(values) != 1 for values in query.values()):
                        raise ValueError('duplicate query argument')
                    if self.command == 'POST':
                        length = int(self.headers.get('Content-Length', '0'))
                        if query or not 0 < length <= 1024 * 1024:
                            raise ValueError('invalid body length or query')
                        data = json.loads(self.rfile.read(length))
                    else:
                        data = {key: values[0] for key, values in query.items()}
                    if not isinstance(data, dict):
                        raise ValueError('object required')
                except (ValueError, UnicodeError, RecursionError) as error:
                    raise Problem(400, 'invalid_json_request') from error
                status, result = dispatch(self.command, parsed.path, data)
            except Problem as error:
                status, result = error.status, error.payload
            payload = encode(result).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                return

    return Handler
