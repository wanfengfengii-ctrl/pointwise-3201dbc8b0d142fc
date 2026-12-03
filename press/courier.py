"""Signed single-field pieces passed between the workshop and the rig.

A ticket is issued by the workshop's duo entry and loaded at the rig.  A
handoff is produced by the rig's action entry and returned to the workshop.
Both sites ship this protocol code, so a piece can be checked for origin and
for which site produced it, but a piece from another duo is still refused
where it is used by its own duo identity.
"""

import base64
import binascii
import hashlib
import hmac
import json

from workshop_errors import WorkshopError

_KEY = b'double-pull-protocol-v1'
_PREFIX = 'dp1'


def _canonical(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _b64(data):
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


def _unb64(text):
    return base64.urlsafe_b64decode((text + '=' * (-len(text) % 4)).encode('ascii'))


def _sign(payload):
    body = _b64(_canonical(payload).encode('utf-8'))
    tag = hmac.new(_KEY, body.encode('ascii'), hashlib.sha256).digest()
    return f'{_PREFIX}.{body}.{_b64(tag)}'


def _read(text, label):
    if not isinstance(text, str) or not text or len(text) > 20000:
        raise WorkshopError(f'{label}格式不符')
    parts = text.split('.')
    if len(parts) != 3 or parts[0] != _PREFIX:
        raise WorkshopError(f'{label}格式不符')
    body, tag_text = parts[1], parts[2]
    try:
        body_bytes = _unb64(body)
        supplied = _unb64(tag_text)
        expected = hmac.new(_KEY, body.encode('ascii'), hashlib.sha256).digest()
        payload = json.loads(body_bytes.decode('utf-8'))
    except (ValueError, UnicodeError, binascii.Error):
        raise WorkshopError(f'{label}格式不符') from None
    if not isinstance(payload, dict) or not hmac.compare_digest(supplied, expected):
        raise WorkshopError(f'{label}格式不符')
    return payload


def _positive_int(payload, key, label):
    value = payload.get(key)
    if type(value) is not int or value <= 0:
        raise WorkshopError(f'{label}缺少正整数 {key}')
    return value


def duo_ticket(duo):
    return _sign({
        'kind': 'duo-ticket',
        'duo_id': duo.duo_id,
        'proof_id': duo.proof_id,
        'mount_id': duo.mount_id,
        'left_paper_id': duo.left_paper_id,
        'right_paper_id': duo.right_paper_id,
    })


def read_ticket(text):
    """Return the ticket payload, refusing every other kind of piece."""
    payload = _read(text, '领件')
    if payload.get('kind') != 'duo-ticket':
        raise WorkshopError('该件不是工作台签发的双纸领件')
    for key in ('duo_id', 'proof_id', 'mount_id', 'left_paper_id', 'right_paper_id'):
        _positive_int(payload, key, '领件')
    if payload['left_paper_id'] == payload['right_paper_id']:
        raise WorkshopError('领件左右纸号重复')
    return payload


def duo_handoff(duo, outcome, stroke_id):
    return _sign({
        'kind': 'duo-handoff',
        'duo_id': duo.duo_id,
        'proof_id': duo.proof_id,
        'mount_id': duo.mount_id,
        'left_paper_id': duo.left_paper_id,
        'right_paper_id': duo.right_paper_id,
        'outcome': outcome,
        'stroke_id': stroke_id,
    })


def read_handoff(text):
    """Return the handoff payload, refusing tickets and malformed pieces."""
    payload = _read(text, '结果件')
    if payload.get('kind') != 'duo-handoff':
        raise WorkshopError('该件不是台架生成的双纸结果件')
    for key in ('duo_id', 'proof_id', 'mount_id', 'left_paper_id', 'right_paper_id'):
        _positive_int(payload, key, '结果件')
    if payload.get('outcome') not in ('pulled', 'removed'):
        raise WorkshopError('结果件结局不明')
    stroke_id = payload.get('stroke_id')
    if payload['outcome'] == 'pulled':
        if type(stroke_id) is not int or stroke_id <= 0:
            raise WorkshopError('实刮结果件缺少实刮号')
    elif stroke_id is not None:
        raise WorkshopError('撤下结果件不应带实刮号')
    return payload


def digest(payload):
    return _canonical(payload)
