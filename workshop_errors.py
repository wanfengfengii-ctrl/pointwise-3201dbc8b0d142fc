class WorkshopError(Exception):
    status = 400
    code = 'invalid_input'


class NotFound(WorkshopError):
    status = 404
    code = 'not_found'


class Conflict(WorkshopError):
    status = 409
    code = 'conflict'


def require_text(value, label, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise WorkshopError(f'{label}须为非空文字且不超过 {limit} 字')
    if not value.isprintable():
        raise WorkshopError(f'{label}含不可打印字符')
    return value
