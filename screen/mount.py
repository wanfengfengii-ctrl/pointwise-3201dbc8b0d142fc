import sqlite3
from dataclasses import dataclass

from workshop_errors import Conflict, require_text


@dataclass(frozen=True)
class ScreenMount:
    mount_id: int
    mark: str
    status: str
    remounted_from: int | None


def initialize_mounts(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS mounts (
        mount_id INTEGER PRIMARY KEY,
        mark TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('mounted', 'granted', 'washed')),
        remounted_from INTEGER UNIQUE REFERENCES mounts(mount_id)
    )''')


def _mount(row):
    return None if row is None else ScreenMount(**dict(row))


def get_mount(db, mount_id):
    return _mount(db.execute('SELECT * FROM mounts WHERE mount_id = ?', (mount_id,)).fetchone())


def get_current_mount(db):
    return _mount(db.execute('SELECT * FROM mounts ORDER BY mount_id DESC LIMIT 1').fetchone())


def mount_after(db, mount_id):
    return _mount(db.execute('SELECT * FROM mounts WHERE remounted_from = ?', (mount_id,)).fetchone())


def create_mount(db, mark, remounted_from=None):
    require_text(mark, '套准标记')
    cursor = db.execute('INSERT INTO mounts (mark, status, remounted_from) VALUES (?, ?, ?)',
                        (mark, 'mounted', remounted_from))
    return get_mount(db, cursor.lastrowid)


def register_initial_mount(db, mark):
    require_text(mark, '套准标记')
    original = _mount(db.execute('SELECT * FROM mounts WHERE remounted_from IS NULL').fetchone())
    if original is not None:
        if original.mark != mark:
            raise Conflict('已有初次装版，请按当前任次办理交还')
        return original
    return create_mount(db, mark)


def set_mount_status(db, mount_id, status):
    current = get_current_mount(db)
    successor = {'mounted': 'granted', 'granted': 'washed'}
    if (current is None or current.mount_id != mount_id
            or successor.get(current.status) != status):
        raise Conflict('装版任次不允许此状态变化')
    db.execute('UPDATE mounts SET status = ? WHERE mount_id = ?', (status, mount_id))
    return get_mount(db, mount_id)
