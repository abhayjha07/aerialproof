from __future__ import annotations

import copy
import heapq
import hmac
from collections.abc import Sequence
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field

from engine.crypto.signing import compute_key_id, verify_signature
from engine.crypto.key_manifest import KeyManifest, verify_key_manifest
from engine.provenance.models import ProvenanceNode


class ProvenanceError(ValueError):
    """Base error for Provenance DAG structural or verification failures."""


class MissingParentError(ProvenanceError):
    """Raised when a node references a parent hash absent from the DAG."""


class DuplicateNodeError(ProvenanceError):
    """Raised when a duplicate node_hash conflicts with an existing node."""


class CycleError(ProvenanceError):
    """Raised when adding or loading nodes would introduce a cycle."""


class NodeVerificationFailure(BaseModel):
    """Exact verification error pinpointing a single ProvenanceNode."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    node_hash: str
    node_type: str
    reason: str


class DAGVerificationResult(BaseModel):
    """Structured audit report returned by `ProvenanceDAG.verify_all()`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    verified: bool
    node_count: int
    has_cycle: bool = False
    cycle_nodes: list[str] = Field(default_factory=list)
    failed_nodes: list[NodeVerificationFailure] = Field(default_factory=list)
    hashes_verified: int | None = None
    signatures_verified: int | None = None


def tamper_node_payload(node: ProvenanceNode, key: str, new_value: Any) -> ProvenanceNode:
    """Return a copy of `node` with `payload[key]` mutated while keeping stale hash/signature."""
    mutated_payload = copy.deepcopy(node.payload)
    mutated_payload[key] = new_value
    return node.model_copy(update={"payload": mutated_payload})


class ProvenanceDAG:
    """Content-addressed, cycle-free Directed Acyclic Graph of signed provenance nodes."""

    def __init__(self) -> None:
        self._nodes: dict[str, ProvenanceNode] = {}
        self._insertion_order: list[str] = []

    def __len__(self) -> int:
        return len(self._nodes)

    def __contains__(self, node_hash: str) -> bool:
        return node_hash in self._nodes

    def get_node(self, node_hash: str) -> ProvenanceNode:
        """Fetch a node by `node_hash`, raising KeyError if absent."""
        if node_hash not in self._nodes:
            raise KeyError(f"Unknown node_hash: {node_hash}")
        return self._nodes[node_hash]

    @property
    def nodes(self) -> list[ProvenanceNode]:
        """Return nodes in insertion order."""
        return [self._nodes[h] for h in self._insertion_order]

    def topological_order(self) -> list[ProvenanceNode]:
        """Return all DAG nodes in deterministic topological order (roots first)."""
        cycle_nodes = self._detect_cycle_nodes()
        if cycle_nodes:
            raise CycleError(f"Cycle detected involving nodes: {cycle_nodes}")

        children: dict[str, list[str]] = {h: [] for h in self._nodes}
        in_degree: dict[str, int] = {}
        for node_hash, node in self._nodes.items():
            unique_parents = set(node.parent_hashes)
            in_degree[node_hash] = len(unique_parents)
            for p_hash in unique_parents:
                if p_hash not in self._nodes:
                    raise MissingParentError(
                        f"Node {node_hash} references missing parent {p_hash}"
                    )
                children[p_hash].append(node_hash)

        heap: list[tuple[str, str]] = [
            (self._nodes[h].timestamp_utc, h) for h, deg in in_degree.items() if deg == 0
        ]
        heapq.heapify(heap)

        ordered: list[ProvenanceNode] = []
        while heap:
            _, current_hash = heapq.heappop(heap)
            ordered.append(self._nodes[current_hash])
            for child_hash in children[current_hash]:
                in_degree[child_hash] -= 1
                if in_degree[child_hash] == 0:
                    heapq.heappush(heap, (self._nodes[child_hash].timestamp_utc, child_hash))

        if len(ordered) != len(self._nodes):
            raise CycleError("Cycle detected during topological sort")
        return ordered

    def _detect_cycle_nodes(self) -> list[str]:
        """Return sorted node hashes participating in or reachable along a cycle."""
        state: dict[str, int] = {}
        cycle_members: set[str] = set()
        for start in sorted(self._nodes):
            if state.get(start):
                continue
            path = [start]
            stack = [iter(self._nodes[start].parent_hashes)]
            state[start] = 1
            while stack:
                parent = next(stack[-1], None)
                if parent is None:
                    stack.pop()
                    state[path.pop()] = 2
                elif state.get(parent) == 1:
                    cycle_members.update(path[path.index(parent):])
                elif parent in self._nodes and not state.get(parent):
                    state[parent] = 1
                    path.append(parent)
                    stack.append(iter(self._nodes[parent].parent_hashes))
        return sorted(cycle_members)

    def _would_create_cycle(self, candidate: ProvenanceNode) -> bool:
        """Check whether adding `candidate` introduces a self-loop or indirect cycle."""
        if candidate.node_hash in candidate.parent_hashes:
            return True
        # Check if any existing node already lists candidate.node_hash as a parent and is an ancestor.
        reverse_parents: dict[str, list[str]] = {h: list(n.parent_hashes) for h, n in self._nodes.items()}
        reverse_parents[candidate.node_hash] = list(candidate.parent_hashes)

        visited: set[str] = set()
        stack = list(candidate.parent_hashes)
        while stack:
            curr = stack.pop()
            if curr == candidate.node_hash:
                return True
            if curr in visited or curr not in reverse_parents:
                continue
            visited.add(curr)
            stack.extend(reverse_parents[curr])
        return False

    def add_node(self, node: ProvenanceNode) -> None:
        """Insert a node after enforcing cycle freedom, parent existence, and non-conflicting hashes."""
        if node.node_hash in self._nodes:
            existing = self._nodes[node.node_hash]
            if existing.model_dump() != node.model_dump():
                raise DuplicateNodeError(
                    f"Conflicting node already registered for node_hash={node.node_hash}"
                )
            return

        if self._would_create_cycle(node):
            raise CycleError(f"Adding node {node.node_hash} introduces a cycle in the Provenance DAG")

        for parent_hash in node.parent_hashes:
            if parent_hash not in self._nodes:
                raise MissingParentError(
                    f"Node {node.node_hash} ({node.node_type}) references missing parent {parent_hash}"
                )

        self._nodes[node.node_hash] = node
        self._insertion_order.append(node.node_hash)

    @classmethod
    def from_nodes(
        cls,
        nodes: Sequence[ProvenanceNode],
        *,
        strict: bool = True,
    ) -> ProvenanceDAG:
        """Construct a DAG from an arbitrary-order sequence of nodes.

        When `strict=True`, rejects conflicting duplicates, missing parents, and cycles.
        """
        dag = cls()
        for node in nodes:
            if node.node_hash in dag._nodes:
                raise DuplicateNodeError(f"Duplicate or conflicting node_hash={node.node_hash}")
            dag._nodes[node.node_hash] = node
            dag._insertion_order.append(node.node_hash)

        if strict:
            cycle_nodes = dag._detect_cycle_nodes()
            if cycle_nodes:
                raise CycleError(f"Cycle detected in DAG nodes: {cycle_nodes}")
            for node in dag.nodes:
                for parent_hash in node.parent_hashes:
                    if parent_hash not in dag._nodes:
                        raise MissingParentError(
                            f"Node {node.node_hash} references missing parent {parent_hash}"
                        )
            for node in dag.nodes:
                if not node.verify_hash():
                    raise ProvenanceError(f"Invalid node_hash for {node.node_hash}")
        return dag

    def trace_lineage(self, node_hash: str) -> list[ProvenanceNode]:
        """Return deterministic topological upstream lineage from root artifacts to `node_hash`."""
        if node_hash not in self._nodes:
            raise KeyError(f"Unknown node_hash: {node_hash}")

        cycle_nodes = self._detect_cycle_nodes()
        if cycle_nodes:
            raise CycleError(f"Cannot trace lineage on cyclic DAG: {cycle_nodes}")

        # Collect upstream ancestor closure.
        ancestors: set[str] = set()
        stack: list[str] = [node_hash]
        while stack:
            current = stack.pop()
            if current in ancestors:
                continue
            if current not in self._nodes:
                raise MissingParentError(f"Missing ancestor node {current} during lineage trace")
            ancestors.add(current)
            for parent_hash in self._nodes[current].parent_hashes:
                if parent_hash not in self._nodes:
                    raise MissingParentError(
                        f"Node {current} references missing parent {parent_hash}"
                    )
                stack.append(parent_hash)

        # Deterministic Kahn topological sort restricted to `ancestors`.
        children: dict[str, list[str]] = {h: [] for h in ancestors}
        in_degree: dict[str, int] = {}
        for h in ancestors:
            parents_in_sub = {p for p in self._nodes[h].parent_hashes if p in ancestors}
            in_degree[h] = len(parents_in_sub)
            for p in parents_in_sub:
                children[p].append(h)

        heap: list[tuple[str, str]] = [
            (self._nodes[h].timestamp_utc, h) for h, deg in in_degree.items() if deg == 0
        ]
        heapq.heapify(heap)

        lineage: list[ProvenanceNode] = []
        while heap:
            _, h = heapq.heappop(heap)
            lineage.append(self._nodes[h])
            for child_hash in children[h]:
                in_degree[child_hash] -= 1
                if in_degree[child_hash] == 0:
                    heapq.heappush(heap, (self._nodes[child_hash].timestamp_utc, child_hash))

        return lineage

    def verify_all(
        self,
        public_keys: dict[str, Ed25519PublicKey],
        *,
        key_manifest: KeyManifest | dict[str, object] | None = None,
        authority_public_key: Ed25519PublicKey | None = None,
    ) -> DAGVerificationResult:
        """Exhaustively verify hashes, Ed25519 signatures, parent links, and acyclicity."""
        failures: list[NodeVerificationFailure] = []
        cycle_nodes = self._detect_cycle_nodes()
        cycle_set = set(cycle_nodes)
        hashes_verified = 0
        signatures_verified = 0

        for node in self.nodes:
            if node.node_hash in cycle_set:
                failures.append(
                    NodeVerificationFailure(
                        node_hash=node.node_hash,
                        node_type=str(node.node_type),
                        reason="Node participates in a DAG cycle",
                    )
                )

            if node.verify_hash():
                hashes_verified += 1
            else:
                failures.append(
                    NodeVerificationFailure(
                        node_hash=node.node_hash,
                        node_type=str(node.node_type),
                        reason="node_hash mismatch after RFC 8785 re-canonicalization",
                    )
                )
            if not node.verify_dual_digests():
                failures.append(
                    NodeVerificationFailure(
                        node_hash=node.node_hash,
                        node_type=str(node.node_type),
                        reason="Dual digest downgrade or malformed digest: both sha256 and blake3 are required",
                    )
                )

            pub_key = public_keys.get(node.key_id)
            if pub_key is None:
                failures.append(
                    NodeVerificationFailure(
                        node_hash=node.node_hash,
                        node_type=str(node.node_type),
                        reason=f"Untrusted or missing public key for key_id={node.key_id}",
                    )
                )
            else:
                expected_kid = compute_key_id(pub_key)
                if not hmac.compare_digest(expected_kid, node.key_id):
                    failures.append(
                        NodeVerificationFailure(
                            node_hash=node.node_hash,
                            node_type=str(node.node_type),
                            reason=(
                                f"Key fingerprint mismatch for key_id={node.key_id} "
                                f"(resolved {expected_kid})"
                            ),
                        )
                    )
                elif not verify_signature(pub_key, node.node_hash.encode("utf-8"), node.signature, context=str(node.node_type)):
                    failures.append(
                        NodeVerificationFailure(
                            node_hash=node.node_hash,
                            node_type=str(node.node_type),
                            reason="Ed25519 signature verification failed",
                        )
                    )
                elif key_manifest is not None and (
                    authority_public_key is None
                    or not verify_key_manifest(key_manifest, authority_public_key, key_id=node.key_id, signed_at=node.timestamp_utc)
                ):
                    failures.append(
                        NodeVerificationFailure(
                            node_hash=node.node_hash,
                            node_type=str(node.node_type),
                            reason="Signing key is not valid at node timestamp according to key manifest",
                        )
                    )
                else:
                    signatures_verified += 1

            for parent_hash in node.parent_hashes:
                if parent_hash == node.node_hash:
                    failures.append(
                        NodeVerificationFailure(
                            node_hash=node.node_hash,
                            node_type=str(node.node_type),
                            reason="Self-referential parent_hash cycle",
                        )
                    )
                elif parent_hash not in self._nodes:
                    failures.append(
                        NodeVerificationFailure(
                            node_hash=node.node_hash,
                            node_type=str(node.node_type),
                            reason=f"Missing parent node_hash={parent_hash}",
                        )
                    )

        return DAGVerificationResult(
            verified=(len(failures) == 0 and not cycle_nodes),
            node_count=len(self._nodes),
            has_cycle=bool(cycle_nodes),
            cycle_nodes=cycle_nodes,
            failed_nodes=failures,
            hashes_verified=hashes_verified,
            signatures_verified=signatures_verified,
        )
