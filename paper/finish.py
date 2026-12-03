import sqlite3
from dataclasses import dataclass

from paper.binding import read_bound_proof
from paper.progress import get_progress, mark_finished
from press.duos import held_duo_for_paper
from press.receipts import read_receipt
from sample.coverage_check import check_sample_coverage
from sample.provenance import collect_provenance
from sample.seal import seal_sample
from workshop_errors import Conflict, NotFound, require_text


@dataclass(frozen=True)
class FinishResult:
    request_id: str
    paper_id: int
    status: str
    sample_id: int | None


def initialize_finishes(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS finish_requests (
        request_id TEXT PRIMARY KEY,
        paper_id INTEGER NOT NULL REFERENCES papers(paper_id),
        sample_id INTEGER REFERENCES samples(sample_id)
    )''')


def _finish_row(db, request_id):
    return db.execute('SELECT * FROM finish_requests WHERE request_id = ?', (request_id,)).fetchone()


def get_finish_result(db, request_id):
    row = _finish_row(db, request_id)
    if row is None:
        raise NotFound('没有该完印请求')
    status = 'finished' if row['sample_id'] is not None else 'incomplete'
    return FinishResult(request_id, row['paper_id'], status, row['sample_id'])


def finish_paper(db, paper_id, request_id):
    require_text(request_id, '完印请求号')
    previous = _finish_row(db, request_id)
    if previous is not None:
        if previous['paper_id'] != paper_id:
            raise Conflict('完印请求号已绑定另一原纸')
        if previous['sample_id'] is not None:
            return get_finish_result(db, request_id)

    progress = get_progress(db, paper_id)
    # A paper held by an unreconciled duo cannot be sealed before that result.
    if held_duo_for_paper(db, paper_id) is not None and progress.paper.status != 'finished':
        raise Conflict('该纸在双纸单待核，不能完印')
    if previous is None:
        db.execute('INSERT INTO finish_requests (request_id, paper_id) VALUES (?, ?)',
                   (request_id, paper_id))
    if progress.paper.status == 'finished':
        row = db.execute('SELECT sample_id FROM samples WHERE paper_id = ?', (paper_id,)).fetchone()
        if row is None:
            raise Conflict('完印记录缺少固定样件')
        sample_id = row['sample_id']
    else:
        proof = read_bound_proof(db, progress.paper)
        receipts = tuple(read_receipt(db, layer.receipt_id) for layer in progress.layers)
        covered = check_sample_coverage(proof, receipts)
        if covered is None:
            return get_finish_result(db, request_id)
        provenance = collect_provenance(progress.paper, proof, covered)
        mark_finished(db, paper_id)
        sample_id = seal_sample(db, progress.paper, proof, provenance).sample_id

    db.execute('UPDATE finish_requests SET sample_id = ? WHERE request_id = ?', (sample_id, request_id))
    return get_finish_result(db, request_id)
