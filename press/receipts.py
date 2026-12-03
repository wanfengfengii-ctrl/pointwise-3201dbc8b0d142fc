import json
import sqlite3
from dataclasses import dataclass

from workshop_errors import NotFound


@dataclass(frozen=True)
class PrintReceipt:
    receipt_id: int
    request_id: str
    paper_id: int
    proof_id: int
    mount_id: int
    layer: str
    cells: tuple[tuple[int, int], ...]


def initialize_receipts(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS print_receipts (
        receipt_id INTEGER PRIMARY KEY,
        request_id TEXT NOT NULL UNIQUE REFERENCES print_requests(request_id),
        paper_id INTEGER NOT NULL REFERENCES papers(paper_id),
        proof_id INTEGER NOT NULL REFERENCES proofs(proof_id),
        mount_id INTEGER NOT NULL,
        layer TEXT NOT NULL,
        cells TEXT NOT NULL,
        UNIQUE (paper_id, layer)
    )''')


def _receipt(row):
    fields = dict(row)
    fields['cells'] = tuple(tuple(cell) for cell in json.loads(fields['cells']))
    return PrintReceipt(**fields)


def read_receipt(db, receipt_id):
    row = db.execute('SELECT * FROM print_receipts WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        raise NotFound('没有该实印原执')
    return _receipt(row)


def receipt_for_request(db, request_id):
    row = db.execute('SELECT * FROM print_receipts WHERE request_id = ?', (request_id,)).fetchone()
    return None if row is None else _receipt(row)


def record_receipt(db, request_id, paper, proof, layer):
    cursor = db.execute('''INSERT INTO print_receipts
        (request_id, paper_id, proof_id, mount_id, layer, cells) VALUES (?, ?, ?, ?, ?, ?)''',
        (request_id, paper.paper_id, proof.proof_id, proof.mount_id, layer.name, json.dumps(layer.cells)),
    )
    return read_receipt(db, cursor.lastrowid)
