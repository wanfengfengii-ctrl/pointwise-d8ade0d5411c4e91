import json
from dataclasses import dataclass

from cue_service import Problem, encode, text

SCHEMA = '''
CREATE TABLE IF NOT EXISTS desk_requests (
    operation TEXT NOT NULL,
    request_id TEXT NOT NULL,
    arguments TEXT NOT NULL,
    progress TEXT NOT NULL DEFAULT '{}',
    result TEXT,
    PRIMARY KEY (operation, request_id)
);
'''


@dataclass(frozen=True)
class RequestRecord:
    operation: str
    request_id: str
    arguments: dict
    progress: dict
    result: dict | None


def get_request(db, operation, request_id):
    row = db.execute('SELECT arguments, progress, result FROM desk_requests WHERE operation = ? AND request_id = ?',
                     (operation, request_id)).fetchone()
    if row is None:
        return None
    result = None if row['result'] is None else json.loads(row['result'])
    return RequestRecord(operation, request_id, json.loads(row['arguments']), json.loads(row['progress']), result)


def begin_request(db, operation, request_id, arguments):
    text(request_id, 'request_id')
    record = get_request(db, operation, request_id)
    if record is None:
        db.execute('INSERT INTO desk_requests (operation, request_id, arguments) VALUES (?, ?, ?)',
                   (operation, request_id, encode(arguments)))
        return RequestRecord(operation, request_id, arguments, {}, None)
    if record.arguments != arguments:
        raise Problem(409, 'request_argument_mismatch', request_id)
    return record


def record_progress(db, record, progress):
    db.execute('UPDATE desk_requests SET progress = ? WHERE operation = ? AND request_id = ? AND result IS NULL',
               (encode(progress), record.operation, record.request_id))


def finish_request(db, record, result):
    db.execute('UPDATE desk_requests SET result = ? WHERE operation = ? AND request_id = ? AND result IS NULL',
               (encode(result), record.operation, record.request_id))
    return result
