import sqlite3
from dataclasses import dataclass
from uuid import uuid4

from paper.progress import get_progress
from press.continue_print import continue_print
from press.duos import blocked_print_request, face_layer_name, held_duo_for_paper
from press.receipts import PrintReceipt, receipt_for_request
from press.start import start_print
from workshop_errors import Conflict, NotFound


@dataclass(frozen=True)
class PrintRequest:
    request_id: str
    paper_id: int
    layer: str
    expired: bool = False


@dataclass(frozen=True)
class PrintResult:
    request_id: str
    paper_id: int
    layer: str
    status: str
    receipt: PrintReceipt | None


def initialize_print_requests(db: sqlite3.Connection):
    db.execute('''CREATE TABLE IF NOT EXISTS print_requests (
        request_id TEXT PRIMARY KEY,
        paper_id INTEGER NOT NULL REFERENCES papers(paper_id),
        layer TEXT NOT NULL,
        expired INTEGER NOT NULL DEFAULT 0 CHECK (expired IN (0, 1)),
        UNIQUE (paper_id, layer)
    )''')


def _request(row):
    return PrintRequest(row['request_id'], row['paper_id'], row['layer'], bool(row['expired']))


def get_print_request(db, request_id):
    if blocked_print_request(db, request_id) is not None:
        raise Conflict('该面色表单已被同组实刮占用，不能以旧单落印')
    row = db.execute('SELECT * FROM print_requests WHERE request_id = ?', (request_id,)).fetchone()
    if row is None:
        raise NotFound('没有该实印请求，请从原纸页打开表单')
    held = held_duo_for_paper(db, row['paper_id'])
    if held is not None and row['layer'] == face_layer_name(db, held):
        raise Conflict(f'该纸在双纸单 {held.duo_id} 待核，旧面色表单不能落印')
    return _request(row)


def open_print_request(db, paper_id, layer):
    if get_progress(db, paper_id).next_layer != layer:
        raise Conflict('该层当前不可开表单')
    held = held_duo_for_paper(db, paper_id)
    if held is not None and layer == face_layer_name(db, held):
        raise Conflict(f'该纸在双纸单 {held.duo_id} 待核，不能以旧单印面色')
    row = db.execute('SELECT * FROM print_requests WHERE paper_id = ? AND layer = ?',
                     (paper_id, layer)).fetchone()
    if row is not None:
        return _request(row)
    request_id = uuid4().hex
    db.execute('INSERT INTO print_requests (request_id, paper_id, layer) VALUES (?, ?, ?)',
               (request_id, paper_id, layer))
    return get_print_request(db, request_id)


def check_print_replay(db, paper_id, layer, request_id):
    request = get_print_request(db, request_id)
    if (request.paper_id, request.layer) != (paper_id, layer):
        raise Conflict('原实印请求的纸号或图层发生变化')
    receipt = receipt_for_request(db, request_id)
    if receipt is not None:
        return PrintResult(request_id, paper_id, layer, 'printed', receipt)
    if request.expired:
        return PrintResult(request_id, paper_id, layer, 'expired', None)
    return None


def print_layer(db, paper_id, layer, request_id, mount):
    previous = check_print_replay(db, paper_id, layer, request_id)
    if previous is not None:
        return previous
    request = get_print_request(db, request_id)
    progress = get_progress(db, paper_id)
    if progress.paper.status == 'issued':
        status, receipt = start_print(db, request, progress, mount)
        if status == 'expired':
            db.execute('UPDATE print_requests SET expired = 1 WHERE request_id = ?', (request_id,))
    else:
        receipt = continue_print(db, request, progress)
        status = 'printed'
    return PrintResult(request_id, paper_id, layer, status, receipt)
