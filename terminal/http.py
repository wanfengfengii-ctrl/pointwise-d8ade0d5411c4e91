import argparse
from http.server import ThreadingHTTPServer

from cue_service import Problem, database, fields, initialize, json_handler, text, transaction
from terminal import disposition, receipts
from terminal.inbox import accept_order
from terminal.ring import read_order_result, ring

IDENTITY_SCHEMA = '''
CREATE TABLE IF NOT EXISTS terminal_identity (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    terminal_id TEXT NOT NULL
);
'''


def make_terminal_handler(db_path, terminal_id):
    text(terminal_id, 'terminal_id')
    with database(db_path) as db:
        initialize(db, (IDENTITY_SCHEMA, disposition.SCHEMA, receipts.SCHEMA))
        with transaction(db):
            db.execute('INSERT OR IGNORE INTO terminal_identity VALUES (1, ?)', (terminal_id,))
            row = db.execute('SELECT terminal_id FROM terminal_identity WHERE singleton = 1').fetchone()
            if row['terminal_id'] != terminal_id:
                raise Problem(409, 'terminal_database_mismatch', terminal_id)

    def dispatch(method, path, data):
        with database(db_path) as db:
            match method, path:
                case 'POST', '/receive':
                    return 200, accept_order(db, terminal_id, data)
                case 'POST', '/ring':
                    return 200, ring(db, *fields(data, 'order_id', 'event_position')).payload()
                case 'POST', '/retire':
                    return 200, disposition.retire_order(db, terminal_id, data)
                case 'GET', '/result':
                    order_id, = fields(data, 'order_id')
                    return 200, read_order_result(db, terminal_id, order_id)
                case 'GET', '/events':
                    fields(data)
                    return 200, {'events': [receipt.payload() for receipt in receipts.list_ring_events(db)]}
                case _:
                    raise Problem(404, 'unknown_route')

    return json_handler(dispatch)


def main():
    parser = argparse.ArgumentParser(description='Run one local guidance terminal')
    parser.add_argument('--db', required=True)
    parser.add_argument('--id', required=True)
    parser.add_argument('--port', type=int, required=True)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), make_terminal_handler(args.db, args.id)) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
