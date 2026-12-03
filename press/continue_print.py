from paper.binding import read_bound_proof
from paper.progress import record_layer
from press.receipts import record_receipt
from workshop_errors import Conflict


def continue_print(db, request, progress):
    paper = progress.paper
    if paper.status != 'printing' or progress.next_layer != request.layer:
        raise Conflict('只可登记此原纸的下一待印层')
    proof = read_bound_proof(db, paper)
    layer = proof.layers[len(progress.layers)]
    receipt = record_receipt(db, request.request_id, paper, proof, layer)
    record_layer(db, paper.paper_id, layer.name, receipt.receipt_id)
    return receipt
