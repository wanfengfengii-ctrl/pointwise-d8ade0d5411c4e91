from dataclasses import dataclass

from cue_service import Problem, array, fields, text


@dataclass(frozen=True)
class SignDefinition:
    sign_id: str
    title: str


def index_signs(raw):
    signs = {}
    for item in array(raw, 'signs'):
        sign_id, title = fields(item, 'sign_id', 'title')
        key = text(sign_id, 'sign_id')
        if key in signs:
            raise Problem(422, 'duplicate_sign', key)
        signs[key] = SignDefinition(key, text(title, 'title'))
    return signs
