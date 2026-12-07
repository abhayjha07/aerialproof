from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, field_validator

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_LEAF_PREFIX = b"\x00"
_INTERNAL_PREFIX = b"\x01"


def _hash_leaf(leaf_bytes: bytes) -> bytes:
    """RFC 6962 domain-separated leaf hash: SHA-256(0x00 || leaf_bytes)."""
    return hashlib.sha256(_LEAF_PREFIX + leaf_bytes).digest()


def _hash_internal(left_hash: bytes, right_hash: bytes) -> bytes:
    """RFC 6962 domain-separated internal node hash: SHA-256(0x01 || left || right)."""
    return hashlib.sha256(_INTERNAL_PREFIX + left_hash + right_hash).digest()


def _largest_power_of_two_less_than(n: int) -> int:
    """Return k = 2^floor(log2(n-1)), the largest power of 2 strictly less than n (n > 1)."""
    return 1 << ((n - 1).bit_length() - 1)


def _expected_directions(index: int, tree_size: int) -> list[bool]:
    """Compute bottom-up sequence of is_left_sibling flags for (index, tree_size)."""
    if tree_size < 1 or index < 0 or index >= tree_size:
        raise ValueError(f"Invalid (index={index}, tree_size={tree_size})")
    directions: list[bool] = []
    idx = index
    size = tree_size
    while size > 1:
        k = _largest_power_of_two_less_than(size)
        if idx < k:
            directions.append(False)
            size = k
        else:
            directions.append(True)
            idx -= k
            size -= k
    directions.reverse()
    return directions


class ProofStep(BaseModel):
    """Single sibling step along a Merkle inclusion path."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    sibling_hash: str
    is_left_sibling: bool

    @field_validator("sibling_hash")
    @classmethod
    def _validate_hash(cls, value: str) -> str:
        if not _HEX64_RE.fullmatch(value):
            raise ValueError("sibling_hash must be a 64-character lowercase hex digest")
        return value


class MerkleProof(BaseModel):
    """Stateless RFC 6962 inclusion proof for a single leaf."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    leaf_index: int = Field(ge=0)
    tree_size: int = Field(ge=1)
    leaf_hash: str
    steps: list[ProofStep]

    @field_validator("leaf_hash")
    @classmethod
    def _validate_leaf_hash(cls, value: str) -> str:
        if not _HEX64_RE.fullmatch(value):
            raise ValueError("leaf_hash must be a 64-character lowercase hex digest")
        return value


@dataclass(frozen=True, slots=True)
class _TreeNode:
    digest: bytes
    size: int
    left: _TreeNode | None = None
    right: _TreeNode | None = None


def _build_subtree(leaf_digests: Sequence[bytes]) -> _TreeNode:
    n = len(leaf_digests)
    if n == 1:
        return _TreeNode(digest=leaf_digests[0], size=1)
    k = _largest_power_of_two_less_than(n)
    left = _build_subtree(leaf_digests[:k])
    right = _build_subtree(leaf_digests[k:])
    return _TreeNode(
        digest=_hash_internal(left.digest, right.digest),
        size=n,
        left=left,
        right=right,
    )


class MerkleTree:
    """RFC 6962 domain-separated SHA-256 Merkle Tree supporting arbitrary positive leaf counts."""

    def __init__(self, leaves: Sequence[bytes]) -> None:
        if len(leaves) == 0:
            raise ValueError("MerkleTree requires at least one leaf")
        self._leaves: list[bytes] = [bytes(item) for item in leaves]
        self._leaf_digests: list[bytes] = [_hash_leaf(item) for item in self._leaves]
        self._root: _TreeNode = _build_subtree(self._leaf_digests)

    @property
    def size(self) -> int:
        return len(self._leaves)

    @property
    def root_bytes(self) -> bytes:
        return self._root.digest

    @property
    def root_hex(self) -> str:
        return self._root.digest.hex()

    def get_proof(self, index: int) -> MerkleProof:
        """Build an RFC 6962 inclusion proof for the leaf at `index`."""
        if index < 0 or index >= self.size:
            raise IndexError(f"Leaf index {index} out of range [0, {self.size})")

        top_down_steps: list[ProofStep] = []
        node = self._root
        idx = index
        while node.size > 1:
            assert node.left is not None and node.right is not None
            left_size = node.left.size
            if idx < left_size:
                top_down_steps.append(
                    ProofStep(sibling_hash=node.right.digest.hex(), is_left_sibling=False)
                )
                node = node.left
            else:
                top_down_steps.append(
                    ProofStep(sibling_hash=node.left.digest.hex(), is_left_sibling=True)
                )
                idx -= left_size
                node = node.right

        top_down_steps.reverse()
        return MerkleProof(
            leaf_index=index,
            tree_size=self.size,
            leaf_hash=self._leaf_digests[index].hex(),
            steps=top_down_steps,
        )


def verify_proof(leaf_bytes: bytes, proof: MerkleProof, expected_root: str) -> bool:
    """Statelessly verify an RFC 6962 Merkle inclusion proof against an expected hex root."""
    if not isinstance(leaf_bytes, (bytes, bytearray, memoryview)):
        return False
    if not isinstance(expected_root, str) or not _HEX64_RE.fullmatch(expected_root):
        return False
    if not isinstance(proof, MerkleProof):
        return False

    try:
        expected_dirs = _expected_directions(proof.leaf_index, proof.tree_size)
        if [step.is_left_sibling for step in proof.steps] != expected_dirs:
            return False

        current = _hash_leaf(bytes(leaf_bytes))
        if not hmac.compare_digest(current.hex(), proof.leaf_hash):
            return False

        for step in proof.steps:
            if not _HEX64_RE.fullmatch(step.sibling_hash):
                return False
            sibling_bytes = bytes.fromhex(step.sibling_hash)
            if step.is_left_sibling:
                current = _hash_internal(sibling_bytes, current)
            else:
                current = _hash_internal(current, sibling_bytes)

        return hmac.compare_digest(current.hex(), expected_root)
    except Exception:
        return False
