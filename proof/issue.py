import json
import sqlite3
from dataclasses import asdict, dataclass

from proof.coverage import calculate_coverage
from proof.layers import LayerGrid
from proof.registration import PaperSize, Registration
from screen.mount import ScreenMount
from workshop_errors import Conflict, NotFound


@dataclass(frozen=True)
class ProofRevision:
    proof_id: int
    mount_id: int
    mark: str
    size: PaperSize
    registration: Registration
    layers: tuple[LayerGrid, ...]


def initialize_proofs(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS proofs (
        proof_id INTEGER PRIMARY KEY,
        mount_id INTEGER NOT NULL,
        mark TEXT NOT NULL,
        snapshot TEXT NOT NULL
    )''')


def make_proof(db, mount: ScreenMount | None, size, registration, layers):
    if mount is None or mount.status != 'mounted':
        raise Conflict('请选择当前可用的装版任次')
    coverage = calculate_coverage(layers, size, registration)
    snapshot = {
        'size': asdict(size),
        'registration': asdict(registration),
        'layers': [asdict(layer) for layer in coverage],
    }
    cursor = db.execute(
        'INSERT INTO proofs (mount_id, mark, snapshot) VALUES (?, ?, ?)',
        (mount.mount_id, mount.mark, json.dumps(snapshot, ensure_ascii=False)),
    )
    return ProofRevision(cursor.lastrowid, mount.mount_id, mount.mark, size, registration, coverage)


def get_proof(db, proof_id):
    row = db.execute('SELECT * FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    if row is None:
        raise NotFound('没有该固定校样')
    snapshot = json.loads(row['snapshot'])
    layers = tuple(
        LayerGrid(layer['name'], tuple(tuple(cell) for cell in layer['cells']))
        for layer in snapshot['layers']
    )
    return ProofRevision(
        row['proof_id'], row['mount_id'], row['mark'], PaperSize(**snapshot['size']),
        Registration(**snapshot['registration']), layers,
    )
