"""Rig-side business record for double-paper orders.

The rig owns its own directory.  Device media lives in ``rig.sqlite3`` and
is driven only through :class:`press.rig.RawRig`.  The job ledger, ticket
replays and handoff pieces live in ``rig-jobs.sqlite3`` so that a device
stroke and a web retry cannot silently double-ink.
"""

import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from press.courier import duo_handoff, read_ticket
from press.rig import RawRig
from workshop_errors import Conflict, NotFound, WorkshopError, require_text


@dataclass(frozen=True)
class RigJob:
    duo_id: int
    ticket: str
    proof_id: int
    mount_id: int
    left_paper_id: int
    right_paper_id: int
    status: str
    request_id: str | None = None
    action: str | None = None
    stroke_id: int | None = None
    handoff: str | None = None
    strokes_before: int | None = None

    @property
    def terminal(self):
        return self.status in ('pulled', 'removed')


class RigWork:
    def __init__(self, directory, delivery=None):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._device = RawRig(self.directory / 'rig.sqlite3', delivery=delivery)
        with self._ledger(write=True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS rig_jobs (
                duo_id INTEGER PRIMARY KEY,
                ticket TEXT NOT NULL,
                proof_id INTEGER NOT NULL,
                mount_id INTEGER NOT NULL,
                left_paper_id INTEGER NOT NULL,
                right_paper_id INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('ready', 'pending', 'pulled', 'removed')),
                request_id TEXT,
                action TEXT,
                stroke_id INTEGER,
                handoff TEXT,
                strokes_before INTEGER
            )''')
            db.execute('''CREATE UNIQUE INDEX IF NOT EXISTS rig_jobs_request
                ON rig_jobs (request_id) WHERE request_id IS NOT NULL''')

    @contextmanager
    def _ledger(self, write=False):
        with closing(sqlite3.connect(self.directory / 'rig-jobs.sqlite3',
                                     isolation_level=None, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys = ON')
            if not write:
                db.execute('PRAGMA query_only = ON')
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            with db:
                yield db

    @staticmethod
    def _job(row):
        return None if row is None else RigJob(**dict(row))

    def get_job(self, duo_id):
        with self._ledger() as db:
            row = db.execute('SELECT * FROM rig_jobs WHERE duo_id = ?', (duo_id,)).fetchone()
        job = self._job(row)
        if job is None:
            raise NotFound('没有该台架工单')
        return job

    def list_jobs(self):
        with self._ledger() as db:
            rows = db.execute('SELECT * FROM rig_jobs ORDER BY duo_id DESC').fetchall()
        return tuple(self._job(row) for row in rows)

    def load(self, ticket):
        payload = read_ticket(ticket)
        duo_id = payload['duo_id']
        with self._lock, self._ledger(write=True) as db:
            row = db.execute('SELECT * FROM rig_jobs WHERE duo_id = ?', (duo_id,)).fetchone()
            if row is not None:
                if row['ticket'] != ticket:
                    raise Conflict('该双纸单已按另一领件载入')
                return self._job(row)
            db.execute('''INSERT INTO rig_jobs
                (duo_id, ticket, proof_id, mount_id, left_paper_id, right_paper_id, status)
                VALUES (?, ?, ?, ?, ?, ?, 'ready')''',
                (duo_id, ticket, payload['proof_id'], payload['mount_id'],
                 payload['left_paper_id'], payload['right_paper_id']))
            return self._job(db.execute('SELECT * FROM rig_jobs WHERE duo_id = ?',
                                        (duo_id,)).fetchone())

    def _device_state(self):
        return self._device.read()

    def _close_clamp(self):
        clamp, _ = self._device_state()
        if not clamp.closed:
            self._device.set_clamp(clamp.epoch, True)

    def _stroke(self):
        clamp, _ = self._device_state()
        return self._device.stroke(clamp.epoch)

    def _finalize(self, duo_id, outcome, request_id, action, stroke_id=None, strokes_before=None):
        with self._ledger(write=True) as db:
            row = db.execute('SELECT * FROM rig_jobs WHERE duo_id = ?', (duo_id,)).fetchone()
            job = self._job(row)
            handoff = duo_handoff(job, outcome, stroke_id)
            db.execute('''UPDATE rig_jobs SET status = ?, request_id = ?, action = ?,
                stroke_id = ?, handoff = ?, strokes_before = ? WHERE duo_id = ?''',
                (outcome, request_id, action, stroke_id, handoff, strokes_before, duo_id))
            return self._job(db.execute('SELECT * FROM rig_jobs WHERE duo_id = ?',
                                        (duo_id,)).fetchone())

    def _claim(self, job, request_id):
        strokes_before = len(self._device_state()[1])
        with self._ledger(write=True) as db:
            db.execute('''UPDATE rig_jobs SET status = 'pending', request_id = ?,
                action = 'pull', strokes_before = ? WHERE duo_id = ?''',
                (request_id, strokes_before, job.duo_id))
            return self._job(db.execute('SELECT * FROM rig_jobs WHERE duo_id = ?',
                                        (job.duo_id,)).fetchone())

    def _recover(self, job):
        """A pending pull either already inked the device or did not."""
        strokes = self._device_state()[1]
        before = job.strokes_before or 0
        if len(strokes) > before:
            return self._finalize(job.duo_id, 'pulled', job.request_id, 'pull',
                                  stroke_id=strokes[before].number, strokes_before=before)
        return None

    def _pull(self, job, request_id, claimed):
        if not claimed:
            job = self._claim(job, request_id)
        else:
            job = self.get_job(job.duo_id)
        # A lost reply leaves the claim pending; the ink (if committed) is
        # visible on the device, so a retried same request recovers it.
        self._close_clamp()
        stroke = self._stroke()
        return self._finalize(job.duo_id, 'pulled', request_id, 'pull',
                              stroke_id=stroke.number, strokes_before=job.strokes_before)

    def act(self, duo_id, request_id, action):
        require_text(request_id, '台架请求号')
        if action not in ('pull', 'remove'):
            raise WorkshopError('未知台架动作')
        with self._lock:
            job = self.get_job(duo_id)
            if job.terminal:
                if (job.request_id, job.action) != (request_id, action):
                    raise Conflict('该工单的现场动作已经办结')
                return job
            if job.status == 'pending':
                if self._recover(job) is not None:
                    return self.get_job(duo_id)
                # Nothing was committed to the device: removal is still honest.
                if action == 'remove':
                    return self._finalize(duo_id, 'removed', request_id, 'remove')
                if job.request_id != request_id:
                    raise Conflict('该工单另有现场实刮请求待核')
                return self._pull(job, request_id, claimed=True)
            if action == 'remove':
                return self._finalize(duo_id, 'removed', request_id, 'remove')
            return self._pull(job, request_id, claimed=False)


class RigSite:
    """The rig process's whole workspace: one persistent rig directory."""

    def __init__(self, directory, delivery=None):
        self.rig = RigWork(directory, delivery)

    @property
    def directory(self):
        return self.rig.directory


def open_rig_site(directory, delivery=None):
    return RigSite(directory, delivery)


def open_rig_work(directory, delivery=None):
    return RigWork(directory, delivery)
