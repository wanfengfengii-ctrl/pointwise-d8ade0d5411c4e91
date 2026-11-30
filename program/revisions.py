import json
from dataclasses import asdict, dataclass

from cue_service import Problem, encode, fields, text, transaction
from program.cues import CueDefinition, validate_cues
from program.pairs import CuePair, validate_pairs
from program.signs import SignDefinition, index_signs
from program.tones import ToneDefinition, index_tones

SCHEMA = '''
CREATE TABLE IF NOT EXISTS editions (
    edition_id TEXT PRIMARY KEY,
    snapshot TEXT NOT NULL
);
'''


@dataclass(frozen=True)
class Edition:
    edition_id: str
    signs: dict[str, SignDefinition]
    tones: dict[str, ToneDefinition]
    cues: dict[str, CueDefinition]
    pairs: frozenset[CuePair]

    def snapshot(self):
        return {
            'edition_id': self.edition_id,
            'signs': [asdict(sign) for sign in self.signs.values()],
            'tones': [asdict(tone) for tone in self.tones.values()],
            'cues': [asdict(cue) for cue in self.cues.values()],
            'pairs': sorted([pair.first, pair.second] for pair in self.pairs),
        }


def _checked_edition(draft):
    edition_id, signs, tones, cues, pairs = fields(draft, 'edition_id', 'signs', 'tones', 'cues', 'pairs')
    edition_id = text(edition_id, 'edition_id')
    signs = index_signs(signs)
    tones = index_tones(tones)
    cues = validate_cues(cues, signs, tones)
    return Edition(edition_id, signs, tones, cues, validate_pairs(pairs, cues))


def freeze(db, draft):
    edition = _checked_edition(draft)
    snapshot = encode(edition.snapshot())
    with transaction(db):
        row = db.execute('SELECT snapshot FROM editions WHERE edition_id = ?', (edition.edition_id,)).fetchone()
        if row is None:
            db.execute('INSERT INTO editions VALUES (?, ?)', (edition.edition_id, snapshot))
        elif row['snapshot'] != snapshot:
            raise Problem(409, 'edition_already_frozen', edition.edition_id)
    return edition


def get_edition(db, edition_id):
    row = db.execute('SELECT snapshot FROM editions WHERE edition_id = ?', (edition_id,)).fetchone()
    if row is None:
        raise Problem(404, 'unknown_edition', edition_id)
    return _checked_edition(json.loads(row['snapshot']))
