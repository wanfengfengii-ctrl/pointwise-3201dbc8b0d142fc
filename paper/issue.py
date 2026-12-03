import sqlite3
from dataclasses import dataclass

from paper.binding import PaperBinding, bind_proof
from workshop_errors import Conflict, NotFound, require_text


@dataclass(frozen=True)
class PaperUse:
    paper_id: int
    request_id: str
    binding: PaperBinding
    status: str


def initialize_papers(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS papers (
        paper_id INTEGER PRIMARY KEY,
        request_id TEXT NOT NULL UNIQUE,
        proof_id INTEGER NOT NULL REFERENCES proofs(proof_id),
        mount_id INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('issued', 'printing', 'finished'))
    )''')


def _paper(row):
    return PaperUse(row['paper_id'], row['request_id'],
                    PaperBinding(row['proof_id'], row['mount_id']), row['status'])


def get_paper(db, paper_id):
    row = db.execute('SELECT * FROM papers WHERE paper_id = ?', (paper_id,)).fetchone()
    if row is None:
        raise NotFound('没有该原纸')
    return _paper(row)


def issue_paper(db, proof_id, request_id, current_mount):
    require_text(request_id, '领纸请求号')
    prior = db.execute('SELECT * FROM papers WHERE request_id = ?', (request_id,)).fetchone()
    if prior is not None:
        if prior['proof_id'] != proof_id:
            raise Conflict('领纸请求号已绑定另一校样')
        return _paper(prior)
    binding = bind_proof(db, proof_id, current_mount)
    cursor = db.execute(
        'INSERT INTO papers (request_id, proof_id, mount_id, status) VALUES (?, ?, ?, ?)',
        (request_id, binding.proof_id, binding.mount_id, 'issued'),
    )
    return get_paper(db, cursor.lastrowid)
