"""Double-paper orders: two papers share one fixed face stroke.

A duo is issued by the workshop against one fixed two-layer proof.  Both
papers must already carry their own base-layer receipt and must be waiting
for the face layer.  The workshop holds both papers from the moment the duo
is issued until it reconciles the rig's result.  While held, neither paper
may print its face on its own, join another duo or be finished.
"""

import sqlite3
from dataclasses import dataclass

from paper.binding import read_bound_proof
from paper.issue import get_paper
from paper.progress import get_progress, record_layer
from press.courier import duo_ticket, read_handoff
from press.receipts import record_receipt
from proof.issue import get_proof
from workshop_errors import Conflict, NotFound, require_text

@dataclass(frozen=True)
class Duo:
    duo_id: int
    request_id: str
    proof_id: int
    mount_id: int
    left_paper_id: int
    right_paper_id: int
    status: str
    stroke_id: int | None = None
    handoff: str | None = None

    def ticket(self):
        return duo_ticket(self)

    def slot_for(self, paper_id):
        if paper_id == self.left_paper_id:
            return 'left'
        if paper_id == self.right_paper_id:
            return 'right'
        raise NotFound('该纸不在本双纸单')


def initialize_duos(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS duos (
        duo_id INTEGER PRIMARY KEY,
        request_id TEXT NOT NULL UNIQUE,
        proof_id INTEGER NOT NULL REFERENCES proofs(proof_id),
        mount_id INTEGER NOT NULL,
        left_paper_id INTEGER NOT NULL REFERENCES papers(paper_id),
        right_paper_id INTEGER NOT NULL REFERENCES papers(paper_id),
        status TEXT NOT NULL CHECK (status IN ('pending', 'pulled', 'removed')),
        stroke_id INTEGER,
        handoff TEXT
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS blocked_print_requests (
        request_id TEXT PRIMARY KEY,
        paper_id INTEGER NOT NULL,
        reason TEXT NOT NULL
    )''')
    db.execute('''CREATE INDEX IF NOT EXISTS duos_left ON duos (left_paper_id, status)''')
    db.execute('''CREATE INDEX IF NOT EXISTS duos_right ON duos (right_paper_id, status)''')


def _duo(row):
    return Duo(row['duo_id'], row['request_id'], row['proof_id'], row['mount_id'],
               row['left_paper_id'], row['right_paper_id'], row['status'],
               row['stroke_id'], row['handoff'])


def get_duo(db, duo_id):
    row = db.execute('SELECT * FROM duos WHERE duo_id = ?', (duo_id,)).fetchone()
    if row is None:
        raise NotFound('没有该双纸单')
    return _duo(row)


def duo_for_request(db, request_id):
    row = db.execute('SELECT * FROM duos WHERE request_id = ?', (request_id,)).fetchone()
    return None if row is None else _duo(row)


def held_duo_for_paper(db, paper_id):
    """The un-reconciled duo occupying this paper, if any."""
    row = db.execute('''SELECT * FROM duos WHERE status = 'pending'
        AND (left_paper_id = ? OR right_paper_id = ?)''', (paper_id, paper_id)).fetchone()
    return None if row is None else _duo(row)


def pulled_duo_for_paper(db, paper_id):
    row = db.execute('''SELECT * FROM duos WHERE status = 'pulled'
        AND (left_paper_id = ? OR right_paper_id = ?)''', (paper_id, paper_id)).fetchone()
    return None if row is None else _duo(row)


def face_layer_name(db, duo):
    """The duo's fixed face layer; also the paper's next layer while held."""
    return get_proof(db, duo.proof_id).layers[1].name



def blocked_print_request(db, request_id):
    row = db.execute('SELECT * FROM blocked_print_requests WHERE request_id = ?',
                     (request_id,)).fetchone()
    return None if row is None else row['reason']


def _checked_paper(db, paper_id, proof, face_name, own_duo_id=None):
    paper = get_paper(db, paper_id)
    if paper.binding.proof_id != proof.proof_id:
        raise Conflict('双纸须用同一固定校样')
    progress = get_progress(db, paper_id)
    if paper.status != 'printing' or progress.next_layer != face_name:
        raise Conflict(f'原纸 {paper_id} 须已印底色且只待面色')
    if tuple(item.layer for item in progress.layers) != (proof.layers[0].name,):
        raise Conflict(f'原纸 {paper_id} 的底色原执不完整')
    held = held_duo_for_paper(db, paper_id)
    if held is not None and held.duo_id != own_duo_id:
        raise Conflict(f'原纸 {paper_id} 已在另一双纸单待核')
    return paper


def issue_duo(db, request_id, left_paper_id, right_paper_id):
    require_text(request_id, '双纸请求号')
    prior = duo_for_request(db, request_id)
    if prior is not None:
        if (prior.left_paper_id, prior.right_paper_id) != (left_paper_id, right_paper_id):
            raise Conflict('双纸请求号已绑定另一对纸')
        return prior
    if left_paper_id == right_paper_id:
        raise Conflict('左右纸号须互异')
    for paper_id in (left_paper_id, right_paper_id):
        holder = pulled_duo_for_paper(db, paper_id)
        if holder is not None:
            raise Conflict(f'原纸 {paper_id} 已在双纸单 {holder.duo_id} 实刮记账')
    left = get_paper(db, left_paper_id)
    right = get_paper(db, right_paper_id)
    if left.binding.proof_id != right.binding.proof_id:
        raise Conflict('两张原纸须用同一固定校样')
    proof = read_bound_proof(db, left)
    if len(proof.layers) != 2:
        raise Conflict('双纸只办理恰有两层的固定校样')
    face = proof.layers[1]
    _checked_paper(db, left_paper_id, proof, face.name)
    _checked_paper(db, right_paper_id, proof, face.name)
    cursor = db.execute('''INSERT INTO duos
        (request_id, proof_id, mount_id, left_paper_id, right_paper_id, status)
        VALUES (?, ?, ?, ?, ?, 'pending')''',
        (request_id, proof.proof_id, proof.mount_id, left_paper_id, right_paper_id))
    return get_duo(db, cursor.lastrowid)


def _drop_old_face_request(db, paper_id, face_name):
    old = db.execute('SELECT request_id FROM print_requests WHERE paper_id = ? AND layer = ?',
                     (paper_id, face_name)).fetchone()
    if old is None:
        return
    db.execute('DELETE FROM print_requests WHERE request_id = ?', (old['request_id'],))
    db.execute('''INSERT OR REPLACE INTO blocked_print_requests
        (request_id, paper_id, reason) VALUES (?, ?, ?)''',
        (old['request_id'], paper_id, '旧单纸面色表单已被本双纸单占用'))


def _account_pulled(db, duo):
    proof = get_proof(db, duo.proof_id)
    face = proof.layers[1]
    for slot, paper_id in (('left', duo.left_paper_id), ('right', duo.right_paper_id)):
        paper = _checked_paper(db, paper_id, proof, face.name, own_duo_id=duo.duo_id)
        _drop_old_face_request(db, paper_id, face.name)
        request_id = f'duo-{duo.duo_id}-{slot}'
        db.execute('INSERT INTO print_requests (request_id, paper_id, layer) VALUES (?, ?, ?)',
                   (request_id, paper_id, face.name))
        receipt = record_receipt(db, request_id, paper, proof, face)
        record_layer(db, paper_id, face.name, receipt.receipt_id)


def _account_removed(db, duo):
    proof = get_proof(db, duo.proof_id)
    face = proof.layers[1]
    for paper_id in (duo.left_paper_id, duo.right_paper_id):
        _drop_old_face_request(db, paper_id, face.name)


def reconcile_duo(db, duo_id, handoff_text):
    duo = get_duo(db, duo_id)
    payload = read_handoff(handoff_text)
    expected = (duo.duo_id, duo.proof_id, duo.mount_id, duo.left_paper_id, duo.right_paper_id)
    supplied = (payload['duo_id'], payload['proof_id'], payload['mount_id'],
                payload['left_paper_id'], payload['right_paper_id'])
    if supplied != expected:
        raise Conflict('结果件不属于本双纸单')
    if duo.handoff is not None:
        if duo.handoff != handoff_text:
            raise Conflict('本双纸单已核回另一结果件')
        return duo
    outcome = payload['outcome']
    stroke_id = payload['stroke_id']
    if outcome == 'pulled':
        _account_pulled(db, duo)
    else:
        _account_removed(db, duo)
    db.execute('UPDATE duos SET status = ?, stroke_id = ?, handoff = ? WHERE duo_id = ?',
               (outcome, stroke_id, handoff_text, duo.duo_id))
    return get_duo(db, duo.duo_id)
