import sqlite3
from dataclasses import dataclass

from screen.mount import get_mount
from workshop_errors import Conflict, NotFound, WorkshopError, require_text


@dataclass(frozen=True)
class PaperReport:
    paper_id: int
    pending_ref: str | None
    start_ref: str | None
    finish_ref: str | None


@dataclass(frozen=True)
class MountReport:
    mount_id: int
    papers: tuple[PaperReport, ...]

    @property
    def active_papers(self):
        return tuple(row.paper_id for row in self.papers if row.start_ref and not row.finish_ref)

    @property
    def unverified_papers(self):
        return tuple(row.paper_id for row in self.papers
                     if row.pending_ref and not row.start_ref and not row.finish_ref)


def initialize_reports(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS paper_reports (
        mount_id INTEGER NOT NULL REFERENCES mounts(mount_id),
        paper_id INTEGER NOT NULL,
        pending_ref TEXT,
        start_ref TEXT,
        finish_ref TEXT,
        PRIMARY KEY (mount_id, paper_id)
    )''')


def read_mount_report(db, mount_id):
    rows = db.execute('''SELECT paper_id, pending_ref, start_ref, finish_ref
        FROM paper_reports WHERE mount_id = ? ORDER BY paper_id''', (mount_id,))
    return MountReport(mount_id, tuple(PaperReport(**dict(row)) for row in rows))


def record_paper_report(db, mount_id, paper_id, state, reference):
    columns = {'pending': 'pending_ref', 'started': 'start_ref', 'finished': 'finish_ref'}
    column = columns.get(state)
    if column is None:
        raise WorkshopError('未知回报状态')
    require_text(reference, '回报出处')
    mount = get_mount(db, mount_id)
    if mount is None:
        raise NotFound('回报引用了未知任次')
    if state == 'pending' and mount.status != 'mounted':
        raise Conflict('该任次已停止接收首次落印通知')
    db.execute('''INSERT INTO paper_reports (mount_id, paper_id) VALUES (?, ?)
        ON CONFLICT (mount_id, paper_id) DO NOTHING''', (mount_id, paper_id))
    prior = db.execute(f'SELECT {column} FROM paper_reports WHERE mount_id = ? AND paper_id = ?',
                       (mount_id, paper_id)).fetchone()[0]
    if prior is not None and prior != reference:
        raise Conflict('该纸同阶段的回报出处发生变化')
    db.execute(f'UPDATE paper_reports SET {column} = ? WHERE mount_id = ? AND paper_id = ?',
               (reference, mount_id, paper_id))
