import json
import sqlite3
from dataclasses import asdict, dataclass

from sample.provenance import LayerProvenance
from workshop_errors import Conflict, NotFound


@dataclass(frozen=True)
class SealedSample:
    sample_id: int
    paper_id: int
    proof_id: int
    mount_id: int
    mark: str
    layers: tuple[LayerProvenance, ...]


def initialize_samples(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS samples (
        sample_id INTEGER PRIMARY KEY,
        paper_id INTEGER NOT NULL UNIQUE REFERENCES papers(paper_id),
        proof_id INTEGER NOT NULL REFERENCES proofs(proof_id),
        mount_id INTEGER NOT NULL,
        mark TEXT NOT NULL,
        layers TEXT NOT NULL
    )''')


def get_sealed_sample(db, sample_id):
    row = db.execute('SELECT * FROM samples WHERE sample_id = ?', (sample_id,)).fetchone()
    if row is None:
        raise NotFound('没有该固定样件')
    fields = dict(row)
    layers = []
    for layer in json.loads(fields['layers']):
        layer['cells'] = tuple(tuple(cell) for cell in layer['cells'])
        layers.append(LayerProvenance(**layer))
    fields['layers'] = tuple(layers)
    return SealedSample(**fields)


def seal_sample(db, paper, proof, layers):
    stored = db.execute('SELECT status FROM papers WHERE paper_id = ?', (paper.paper_id,)).fetchone()
    if stored is None or stored['status'] != 'finished':
        raise Conflict('原纸尚未完印，不能封样')
    cursor = db.execute('''INSERT INTO samples (paper_id, proof_id, mount_id, mark, layers)
        VALUES (?, ?, ?, ?, ?)''', (paper.paper_id, proof.proof_id, proof.mount_id, proof.mark,
                                   json.dumps([asdict(layer) for layer in layers], ensure_ascii=False)))
    return get_sealed_sample(db, cursor.lastrowid)
