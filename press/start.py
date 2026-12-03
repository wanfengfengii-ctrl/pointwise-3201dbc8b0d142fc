from paper.binding import read_bound_proof
from paper.progress import record_layer
from press.receipts import record_receipt
from workshop_errors import Conflict


def first_print_status(paper, mount):
    if mount is None:
        return 'pending'
    if mount.mount_id != paper.binding.mount_id or mount.status != 'mounted':
        return 'expired'
    return 'ready'


def start_print(db, request, progress, mount):
    paper = progress.paper
    proof = read_bound_proof(db, paper)
    first = proof.layers[0]
    if paper.status != 'issued' or request.layer != first.name:
        raise Conflict('首次实作只受理原校样首层')
    status = first_print_status(paper, mount)
    if status != 'ready':
        return status, None
    receipt = record_receipt(db, request.request_id, paper, proof, first)
    record_layer(db, paper.paper_id, first.name, receipt.receipt_id)
    return 'printed', receipt
