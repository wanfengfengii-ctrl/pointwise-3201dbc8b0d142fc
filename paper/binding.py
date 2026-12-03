from dataclasses import dataclass

from proof.issue import get_proof
from workshop_errors import Conflict


@dataclass(frozen=True)
class PaperBinding:
    proof_id: int
    mount_id: int


def bind_proof(db, proof_id, current_mount):
    proof = get_proof(db, proof_id)
    if (current_mount is None or current_mount.mount_id != proof.mount_id
            or current_mount.status != 'mounted'):
        raise Conflict('该校样已不适用于当前领纸')
    return PaperBinding(proof.proof_id, proof.mount_id)


def read_bound_proof(db, paper):
    proof = get_proof(db, paper.binding.proof_id)
    if proof.mount_id != paper.binding.mount_id:
        raise Conflict('纸次的装版依据与固定校样不符')
    return proof
