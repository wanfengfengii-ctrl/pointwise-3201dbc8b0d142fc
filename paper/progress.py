import sqlite3
from dataclasses import dataclass

from paper.binding import read_bound_proof
from paper.issue import PaperUse, get_paper
from workshop_errors import Conflict


@dataclass(frozen=True)
class PrintedLayer:
    layer: str
    receipt_id: int


@dataclass(frozen=True)
class PaperProgress:
    paper: PaperUse
    layers: tuple[PrintedLayer, ...]
    next_layer: str | None


def initialize_progress(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS paper_layers (
        paper_id INTEGER NOT NULL REFERENCES papers(paper_id),
        position INTEGER NOT NULL,
        layer TEXT NOT NULL,
        receipt_id INTEGER NOT NULL UNIQUE REFERENCES print_receipts(receipt_id),
        PRIMARY KEY (paper_id, position),
        UNIQUE (paper_id, layer)
    )''')


def get_progress(db, paper_id):
    paper = get_paper(db, paper_id)
    proof = read_bound_proof(db, paper)
    layers = tuple(PrintedLayer(**dict(row)) for row in db.execute(
        'SELECT layer, receipt_id FROM paper_layers WHERE paper_id = ? ORDER BY position',
        (paper_id,),
    ))
    next_layer = None
    if paper.status != 'finished' and len(layers) < len(proof.layers):
        next_layer = proof.layers[len(layers)].name
    return PaperProgress(paper, layers, next_layer)


def record_layer(db, paper_id, layer, receipt_id):
    progress = get_progress(db, paper_id)
    if progress.next_layer != layer:
        raise Conflict('该层当前不可登记')
    db.execute('INSERT INTO paper_layers VALUES (?, ?, ?, ?)',
               (paper_id, len(progress.layers), layer, receipt_id))
    if progress.paper.status == 'issued':
        db.execute('UPDATE papers SET status = ? WHERE paper_id = ?', ('printing', paper_id))
    return get_progress(db, paper_id)


def mark_finished(db, paper_id):
    cursor = db.execute('UPDATE papers SET status = ? WHERE paper_id = ? AND status = ?',
                        ('finished', paper_id, 'printing'))
    if cursor.rowcount != 1:
        raise Conflict('该纸当前不可完印')
