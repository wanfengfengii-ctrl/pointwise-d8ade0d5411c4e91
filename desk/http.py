import argparse
from dataclasses import asdict
from http.server import ThreadingHTTPServer

from acoustic import service as acoustic
from acoustic import store as acoustic_store
from cue_service import Problem, database, fields, initialize, json_handler, text
from desk import issue, merge, requests, shifts
from handover import archive
from handover.close import close
from handover.read import read_book
from program import revisions
from reconciliation import observations
from reconciliation.pull import TerminalLink
from reconciliation.status import read_status


def _shift_payload(shift):
    return dict(asdict(shift), state='open' if shift.is_open else 'closed')


def _status_query(data):
    if 'order_id' in data:
        order_id, = fields(data, 'order_id')
        return {'order_id': text(order_id, 'order_id')}
    shift_id, cue_id = fields(data, 'shift_id', 'cue_id')
    return {'shift_id': text(shift_id, 'shift_id'), 'cue_id': text(cue_id, 'cue_id')}


def make_desk_handler(db_path, link):
    with database(db_path) as db:
        initialize(db, (revisions.SCHEMA, shifts.SCHEMA, requests.SCHEMA, issue.SCHEMA,
                        merge.SCHEMA, observations.SCHEMA, archive.SCHEMA, acoustic_store.SCHEMA))

    def dispatch(method, path, data):
        with database(db_path) as db:
            match method, path:
                case 'POST', '/freeze':
                    edition = revisions.freeze(db, data)
                    return 200, {'edition_id': edition.edition_id, 'state': 'frozen'}
                case 'GET', '/editions':
                    edition_id, = fields(data, 'edition_id')
                    return 200, revisions.get_edition(db, text(edition_id, 'edition_id')).snapshot()
                case 'POST', '/start':
                    return 200, _shift_payload(shifts.start(db, *fields(data, 'shift_id', 'edition_id')))
                case 'GET', '/shifts':
                    shift_id, = fields(data, 'shift_id')
                    return 200, _shift_payload(shifts.get_shift(db, text(shift_id, 'shift_id')))
                case 'POST', '/issue':
                    arguments = fields(data, 'request_id', 'shift_id', 'cue_id', 'terminal_id')
                    return 200, issue.issue(db, link.endpoints, *arguments).binding()
                case 'POST', '/merge':
                    result = merge.merge(db, link, *fields(data, 'request_id', 'shift_id', 'left_cue_id', 'right_cue_id'))
                    status = {'established': 200, 'pending': 202, 'conflict': 409}[result['merge_state']]
                    return status, result
                case 'GET', '/status':
                    return 200, asdict(read_status(db, link, **_status_query(data)))
                case 'POST', '/close':
                    result = close(db, link, *fields(data, 'request_id', 'shift_id'))
                    return (200 if result['close_state'] == 'closed' else 202), result
                case 'GET', '/books':
                    book_id, = fields(data, 'book_id')
                    return 200, read_book(db, book_id)
                case 'POST', '/acoustic':
                    return acoustic.handle(db, link, data)
                case _:
                    raise Problem(404, 'unknown_route')

    return json_handler(dispatch)


def main():
    parser = argparse.ArgumentParser(description='Run the local guidance desk')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--terminal', action='append', required=True, metavar='ID=URL')
    args = parser.parse_args()
    try:
        endpoints = dict(entry.split('=', 1) for entry in args.terminal)
        if len(endpoints) != len(args.terminal):
            raise ValueError('duplicate terminal identity')
        link = TerminalLink(endpoints)
    except ValueError as error:
        parser.error(str(error))
    with ThreadingHTTPServer(('127.0.0.1', args.port), make_desk_handler(args.db, link)) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
