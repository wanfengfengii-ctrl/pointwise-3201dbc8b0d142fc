import sqlite3
from dataclasses import dataclass

from screen.eligibility import WashEligibility, assess_wash_eligibility
from screen.mount import get_current_mount, get_mount, set_mount_status
from workshop_errors import Conflict, NotFound, WorkshopError, require_text


@dataclass(frozen=True)
class WashPermission:
    request_id: str
    mount_id: int
    status: str
    reason: str | None
    permission_id: str | None
    wash_id: str | None


def initialize_washes(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS wash_requests (
        request_id TEXT PRIMARY KEY,
        mount_id INTEGER NOT NULL REFERENCES mounts(mount_id),
        status TEXT NOT NULL CHECK (status IN ('pending', 'rejected', 'granted', 'washed')),
        reason TEXT,
        permission_id TEXT UNIQUE,
        wash_id TEXT UNIQUE
    )''')


def _lookup(db, request_id):
    row = db.execute('SELECT * FROM wash_requests WHERE request_id = ?', (request_id,)).fetchone()
    return None if row is None else WashPermission(**dict(row))


def read_wash_result(db, request_id):
    result = _lookup(db, request_id)
    if result is None:
        raise NotFound('没有该清洗请求')
    return result


def _apply(db, mount_id, request_id, result):
    if result is not None and result.status != 'pending':
        return result
    if result is None:
        if get_mount(db, mount_id) is None:
            raise NotFound('没有该装版任次')
        db.execute('INSERT INTO wash_requests (request_id, mount_id, status) VALUES (?, ?, ?)',
                   (request_id, mount_id, 'pending'))
    eligibility = assess_wash_eligibility(db, mount_id)
    if eligibility == WashEligibility.CLEAR:
        status, permission_id = 'granted', f'permit-{mount_id}'
        set_mount_status(db, mount_id, 'granted')
    elif eligibility == WashEligibility.UNVERIFIED:
        status, permission_id = 'pending', None
    else:
        status, permission_id = 'rejected', None
    db.execute('''UPDATE wash_requests SET status = ?, reason = ?, permission_id = ?
        WHERE request_id = ?''', (status, eligibility.value, permission_id, request_id))
    return read_wash_result(db, request_id)


def _perform(db, mount_id, request_id, result):
    if result is not None and result.status == 'washed':
        return result
    if result is None or result.status != 'granted':
        raise Conflict('实际清洗须凭该请求的正式许可')
    set_mount_status(db, mount_id, 'washed')
    db.execute('UPDATE wash_requests SET status = ?, wash_id = ? WHERE request_id = ?',
               ('washed', f'wash-{mount_id}', request_id))
    return read_wash_result(db, request_id)


def wash_screen(db, mount_id, request_id, action='apply'):
    require_text(request_id, '清洗请求号')
    if action not in {'apply', 'perform'}:
        raise WorkshopError('未知清洗动作')
    result = _lookup(db, request_id)
    if result is not None and result.mount_id != mount_id:
        raise Conflict('清洗请求号已绑定另一任次')
    if action == 'apply':
        return _apply(db, mount_id, request_id, result)
    return _perform(db, mount_id, request_id, result)


def washed_current_mount(db, mount_id):
    current = get_current_mount(db)
    if current is None or current.mount_id != mount_id or current.status != 'washed':
        raise Conflict('当前网版尚未实洗交还')
    recorded = db.execute('SELECT wash_id FROM wash_requests WHERE mount_id = ? AND status = ?',
                          (mount_id, 'washed')).fetchone()
    if recorded is None or not recorded['wash_id']:
        raise Conflict('当前任次缺少实际清洗原执')
    return current
