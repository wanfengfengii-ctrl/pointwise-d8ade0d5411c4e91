from dataclasses import dataclass

from cue_service import Problem, array, fields, text
from program.signs import SignDefinition
from program.tones import require_tone


@dataclass(frozen=True)
class CueDefinition:
    cue_id: str
    sign_id: str
    tone_id: str
    label: str


def validate_cues(raw, signs: dict[str, SignDefinition], tones):
    cues = {}
    for item in array(raw, 'cues'):
        cue_id, sign_id, tone_id, label = fields(item, 'cue_id', 'sign_id', 'tone_id', 'label')
        cue = CueDefinition(text(cue_id, 'cue_id'), text(sign_id, 'sign_id'),
                            text(tone_id, 'tone_id'), text(label, 'label'))
        if cue.cue_id in cues:
            raise Problem(422, 'duplicate_cue', cue.cue_id)
        if cue.sign_id not in signs:
            raise Problem(422, 'unknown_sign', cue.sign_id)
        require_tone(tones, cue.tone_id)
        cues[cue.cue_id] = cue
    return cues


def require_cue(cues, cue_id):
    try:
        return cues[cue_id]
    except KeyError as error:
        raise Problem(404, 'unknown_cue', cue_id) from error
