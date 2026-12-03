from proof.issue import ProofRevision
from press.receipts import PrintReceipt
from workshop_errors import Conflict


def check_sample_coverage(proof: ProofRevision, receipts: tuple[PrintReceipt, ...]):
    by_layer = {receipt.layer: receipt for receipt in receipts}
    names = {layer.name for layer in proof.layers}
    if len(by_layer) != len(receipts) or by_layer.keys() - names:
        raise Conflict('实印记录含重复或额外图层')
    ordered = []
    for layer in proof.layers:
        receipt = by_layer.get(layer.name)
        if receipt is None:
            return None
        if set(layer.cells) != set(receipt.cells):
            raise Conflict(f'图层 {layer.name} 的实际覆盖与固定校样不符')
        ordered.append(receipt)
    return tuple(ordered)
