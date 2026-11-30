from http.client import HTTPException
from urllib.parse import urlencode, urlsplit

from cue_service import request_json, transaction
from reconciliation.binding import expected_binding
from reconciliation.evidence import interpret_terminal_reply
from reconciliation.observations import get_observation, record_observation


class TerminalLink:
    def __init__(self, endpoints, timeout=1):
        self.endpoints = {}
        self.timeout = timeout
        for terminal_id, url in endpoints.items():
            parts = urlsplit(url)
            if (not terminal_id or parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost')
                    or parts.username is not None or parts.path not in ('', '/') or parts.query or parts.fragment):
                raise ValueError('terminal endpoints must be local HTTP origins')
            self.endpoints[terminal_id] = url.rstrip('/')

    def _exchange(self, terminal_id, path, body=None):
        endpoint = self.endpoints.get(terminal_id)
        if endpoint is None:
            return None
        try:
            status, reply = request_json(endpoint + path, body, timeout=self.timeout)
        except (OSError, HTTPException, ValueError):
            return None
        return reply if status == 200 else None

    def result(self, order):
        return self._exchange(order.terminal_id, '/result?' + urlencode({'order_id': order.order_id}))

    def retire(self, order):
        return self._exchange(order.terminal_id, '/retire', order.binding())


def _observe(db, order, reply):
    verified = interpret_terminal_reply(expected_binding(order), reply)
    if verified is not None and verified.final:
        with transaction(db):
            return record_observation(db, order.order_id, verified)
    return get_observation(db, order.order_id) or verified


def pull_order_result(db, link, order):
    cached = get_observation(db, order.order_id)
    if cached is not None:
        return cached
    return _observe(db, order, link.result(order))


def request_retirement(db, link, order):
    cached = get_observation(db, order.order_id)
    if cached is not None:
        return cached
    return _observe(db, order, link.retire(order))
