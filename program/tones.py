from dataclasses import dataclass

from cue_service import Problem, array, fields, text


@dataclass(frozen=True)
class ToneDefinition:
    tone_id: str
    source: str


def index_tones(raw):
    tones = {}
    for item in array(raw, 'tones'):
        tone_id, source = fields(item, 'tone_id', 'source')
        key = text(tone_id, 'tone_id')
        if key in tones:
            raise Problem(422, 'duplicate_tone', key)
        tones[key] = ToneDefinition(key, text(source, 'source'))
    return tones


def require_tone(tones, tone_id):
    try:
        return tones[tone_id]
    except KeyError as error:
        raise Problem(422, 'unknown_tone', tone_id) from error
