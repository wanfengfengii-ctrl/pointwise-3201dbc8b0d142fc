from dataclasses import dataclass

from paper.binding import PaperBinding
from press.receipts import PrintReceipt
from workshop_errors import Conflict


@dataclass(frozen=True)
class LayerProvenance:
    layer: str
    cells: tuple[tuple[int, int], ...]
    receipt_id: int
    request_id: str
    paper_id: int
    proof_id: int
    mount_id: int


def collect_provenance(paper, proof, receipts: tuple[PrintReceipt, ...]):
    binding: PaperBinding = paper.binding
    if (proof.proof_id, proof.mount_id) != (binding.proof_id, binding.mount_id):
        raise Conflict('样件的固定校样与原纸绑定不符')
    if tuple(receipt.layer for receipt in receipts) != tuple(layer.name for layer in proof.layers):
        raise Conflict('样件缺少按校样排序的图层出处')
    if len({receipt.receipt_id for receipt in receipts}) != len(receipts):
        raise Conflict('各层须有独立实印原执')
    provenance = []
    for layer, receipt in zip(proof.layers, receipts, strict=True):
        if (receipt.paper_id, receipt.proof_id, receipt.mount_id) != (
            paper.paper_id, proof.proof_id, proof.mount_id
        ):
            raise Conflict(f'图层 {layer.name} 的原执不属于此纸及校样')
        provenance.append(LayerProvenance(
            layer.name, layer.cells, receipt.receipt_id, receipt.request_id,
            receipt.paper_id, receipt.proof_id, receipt.mount_id,
        ))
    return tuple(provenance)
