from __future__ import annotations

import json
import shutil
import tempfile
import threading
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from api.schemas import (
    DAGResponse,
    MissionDetailResponse,
    MissionSampleOverview,
    MissionSummary,
    SampleDetailResponse,
    TamperSimulationResponse,
    TamperType,
)
from engine.attacks.benchmark import run_adversarial_benchmark
from engine.attacks.models import BenchmarkReport, MissionRunArtifact
from engine.attacks.pipeline import MissionRunner
from engine.crypto.bundle import verify_bundle
from engine.model_audit.models import ModelAuditReport
from engine.policy.loader import load_policy
from engine.policy.models import PolicyConfig


DEFAULT_MAX_MISSIONS = 4


class MissionCapacityError(RuntimeError):
    """Every retention slot is pinned or reserved by a running operation."""


class MissionStore:
    """Thread-safe local mission workspace store backed by disk bundles and SQLite ledgers."""

    def __init__(self, storage_dir: Path | None = None, *, max_missions: int = DEFAULT_MAX_MISSIONS) -> None:
        if max_missions < 1:
            raise ValueError("Mission retention must be at least 1")
        self._max_missions = max_missions
        if storage_dir is None:
            self._temp_ctx = tempfile.TemporaryDirectory(prefix="aerialproof_api_")
            self._root = Path(self._temp_ctx.name)
        else:
            self._temp_ctx = None
            self._root = Path(storage_dir)
            self._root.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._mission_root = self._root / "missions"
        self._runner = MissionRunner(self._mission_root)
        self._creating = 0
        self._leases: dict[str, int] = {}
        self._benchmark_lock = threading.Lock()
        self._policy, self._policy_digest = load_policy()
        self._missions: dict[str, MissionRunArtifact] = {}
        self._latest_benchmark: BenchmarkReport | None = None

    @property
    def storage_dir(self) -> Path:
        return self._root

    @property
    def policy(self) -> PolicyConfig:
        return self._policy

    @property
    def policy_digest(self) -> str:
        return self._policy_digest

    def mission_count(self) -> int:
        with self._lock:
            return len(self._missions)

    def run_demo_mission(
        self,
        *,
        seed: int = 42,
        enabled_attacks: list[str] | None = None,
        mission_name: str = "floodnet-uav-demo",
        real_images_dir: Path | None = None,
        samples_per_class: int = 3,
    ) -> MissionSummary:
        """Execute a live 6-stage mission and register it in the store."""
        # Reserve capacity before expensive generation. The dict preserves
        # registration order, and leased missions cannot be selected for eviction.
        with self._lock:
            evicted_id = None
            if len(self._missions) + self._creating >= self._max_missions:
                evicted_id = next((mid for mid in self._missions if mid not in self._leases), None)
                if evicted_id is None:
                    raise MissionCapacityError("All mission slots are in use. Retry shortly.")
                del self._missions[evicted_id]
            self._creating += 1

        mission_dir = None
        try:
            if evicted_id is not None:
                shutil.rmtree(self._mission_root / evicted_id)
            mission_dir = Path(tempfile.mkdtemp(prefix="msn-", dir=self._mission_root))
            artifact = self._runner.run_mission(
                mission_id=mission_dir.name,
                mission_name=mission_name,
                seed=seed,
                enabled_attacks=enabled_attacks or [],
                real_images_dir=real_images_dir,
                samples_per_class=samples_per_class,
            )
            summary = self._to_summary(artifact)
            with self._lock:
                self._missions[mission_dir.name] = artifact
                self._creating -= 1
        except BaseException:
            try:
                # A local real-image run may have committed receipts before failing.
                if mission_dir is not None and (
                    real_images_dir is None or not (mission_dir / "custody.db").is_file()
                ):
                    shutil.rmtree(mission_dir)
            finally:
                with self._lock:
                    self._creating -= 1
            raise
        return summary

    def list_missions(self) -> list[MissionSummary]:
        with self._lock:
            return [self._to_summary(a) for a in self._missions.values()]

    @contextmanager
    def lease_mission(self, mission_id: str) -> Iterator[MissionRunArtifact]:
        with self._lock:
            try:
                artifact = self._missions[mission_id]
            except KeyError:
                raise KeyError(f"Unknown mission_id: {mission_id}") from None
            self._leases[mission_id] = self._leases.get(mission_id, 0) + 1
        try:
            yield artifact
        finally:
            with self._lock:
                self._leases[mission_id] -= 1
                if not self._leases[mission_id]:
                    del self._leases[mission_id]

    def get_mission_detail(self, mission_id: str) -> MissionDetailResponse:
        with self.lease_mission(mission_id) as art:
            return self._get_mission_detail(art)

    @staticmethod
    def _get_mission_detail(art: MissionRunArtifact) -> MissionDetailResponse:
        maps_by_id = {m.sample_id: m for m in art.policy_report.sample_maps}
        overview = [
            MissionSampleOverview(
                sample_id=s.sample_id,
                contributor_id=s.contributor_id,
                uav_id=s.uav_id,
                label=s.label,
                predicted_label=s.predicted_label,
                predicted_probs=s.predicted_probs,
                is_attacked=s.is_attacked,
                attack_tag=s.attack_tag,
                decision=maps_by_id[s.sample_id].decision,
                thumbnail_rgb_b64=s.visuals.thumbnail_b64 or s.visuals.rgb_b64,
            )
            for s in art.samples
        ]
        return MissionDetailResponse(
            mission_id=art.mission_id,
            mission_name=art.mission_name,
            seed=art.seed,
            enabled_attacks=art.enabled_attacks,
            policy_report=art.policy_report,
            dataset_audit=art.dataset_audit,
            bundle_verification=art.bundle_verification,
            ledger_verified=art.ledger_verified,
            ledger_event_count=art.ledger_event_count,
            stage_timings_ms=art.stage_timings_ms,
            samples_overview=overview,
        )

    def get_sample_detail(self, mission_id: str, sample_id: str) -> SampleDetailResponse:
        with self.lease_mission(mission_id) as art:
            return self._get_sample_detail(art, sample_id)

    @staticmethod
    def _get_sample_detail(art: MissionRunArtifact, sample_id: str) -> SampleDetailResponse:
        sample = next((s for s in art.samples if s.sample_id == sample_id), None)
        if sample is None:
            raise KeyError(f"Unknown sample_id {sample_id!r} in mission {mission_id!r}")

        ood_item = next(
            (o for o in art.dataset_audit.ood_scores if o.sample_id == sample_id), None
        )
        lbl_item = (
            next(
                (i for i in art.dataset_audit.label_audit.items if i.sample_id == sample_id),
                None,
            )
            if art.dataset_audit.label_audit is not None
            else None
        )
        conf_map = next(
            m for m in art.policy_report.sample_maps if m.sample_id == sample_id
        )
        nodes_by_hash = {str(n["node_hash"]): n for n in art.dag_nodes}
        lineage_nodes = [
            nodes_by_hash[h] for h in sample.lineage_node_hashes if h in nodes_by_hash
        ]

        return SampleDetailResponse(
            mission_id=art.mission_id,
            sample_id=sample.sample_id,
            contributor_id=sample.contributor_id,
            uav_id=sample.uav_id,
            label=sample.label,
            predicted_label=sample.predicted_label,
            predicted_probs=sample.predicted_probs,
            is_attacked=sample.is_attacked,
            attack_tag=sample.attack_tag,
            telemetry=sample.telemetry,
            forensics=sample.forensics,
            visuals=sample.visuals,
            ood_score=ood_item,
            label_audit_item=lbl_item,
            confidence_map=conf_map,
            lineage_nodes=lineage_nodes,
        )

    def get_dag(self, mission_id: str) -> DAGResponse:
        with self.lease_mission(mission_id) as art:
            return self._get_dag(art)

    @staticmethod
    def _get_dag(art: MissionRunArtifact) -> DAGResponse:
        merkle_proofs: list[dict[str, Any]] = []
        key_manifest: dict[str, Any] = {}
        signed_tree_heads: list[dict[str, Any]] = []
        consistency_proofs: list[list[str]] = []
        custody_tree_heads: list[dict[str, Any]] = []
        custody_leaf_hashes: list[str] = []
        bundle_p = Path(art.bundle_path)
        if bundle_p.is_file():
            with zipfile.ZipFile(bundle_p, "r") as zf:
                if "merkle_proofs.json" in zf.namelist():
                    merkle_proofs = json.loads(zf.read("merkle_proofs.json").decode("utf-8"))
                if "key_manifest.json" in zf.namelist():
                    key_manifest = json.loads(zf.read("key_manifest.json").decode("utf-8"))
                if "signed_tree_heads.json" in zf.namelist():
                    sth_record = json.loads(zf.read("signed_tree_heads.json").decode("utf-8"))
                    signed_tree_heads = sth_record.get("history", [])
                    consistency_proofs = sth_record.get("consistency_proofs", [])
                    custody_tree_heads = sth_record.get("custody_history", [])
                    custody_leaf_hashes = sth_record.get("custody_leaf_hashes", [])
        return DAGResponse(
            mission_id=art.mission_id,
            nodes=art.dag_nodes,
            edges=art.dag_edges,
            merkle_proofs=merkle_proofs,
            bundle_verification=art.bundle_verification,
            ledger_verified=art.ledger_verified,
            ledger_event_count=art.ledger_event_count,
            public_key_pem=art.public_key_pem,
            key_manifest=key_manifest,
            signed_tree_heads=signed_tree_heads,
            consistency_proofs=consistency_proofs,
            custody_tree_heads=custody_tree_heads,
            custody_leaf_hashes=custody_leaf_hashes,
        )

    def get_model_audit(self, mission_id: str) -> ModelAuditReport:
        with self.lease_mission(mission_id) as art:
            return art.model_audit

    def get_bundle_bytes(self, mission_id: str) -> bytes:
        with self.lease_mission(mission_id) as art:
            return Path(art.bundle_path).read_bytes()

    def simulate_tamper(
        self,
        mission_id: str,
        *,
        tamper_type: TamperType,
        target_node_hash: str | None = None,
    ) -> TamperSimulationResponse:
        """Clone `.aproof` bundle in temp storage, apply tamper mutation, and verify without mutating original."""
        with self.lease_mission(mission_id) as art:
            return self._simulate_tamper(art, tamper_type, target_node_hash)

    def _simulate_tamper(
        self, art: MissionRunArtifact, tamper_type: TamperType, target_node_hash: str | None,
    ) -> TamperSimulationResponse:
        orig_bundle = Path(art.bundle_path)
        pub_path = orig_bundle.parent / "public_key.pem"
        before_report = verify_bundle(orig_bundle, trusted_pubkey_path=pub_path)

        with tempfile.TemporaryDirectory(prefix="aerialproof_tamper_") as tmp_dir:
            cloned_path = Path(tmp_dir) / "simulated_tamper.aproof"
            mutated_hash: str | None = target_node_hash
            description = ""

            if tamper_type == "flip_raw_byte":
                with zipfile.ZipFile(orig_bundle, "r") as zin, zipfile.ZipFile(
                    cloned_path, "w"
                ) as zout:
                    for item in zin.infolist():
                        data = zin.read(item.filename)
                        if item.filename == "bundle.sig":
                            sig_bytes = bytearray(data)
                            sig_bytes[0] = ord("f") if sig_bytes[0] != ord("f") else ord("e")
                            data = bytes(sig_bytes)
                        zout.writestr(item, data)
                description = "Flipped 1 raw byte inside archive member bundle.sig"
            else:
                with zipfile.ZipFile(orig_bundle, "r") as zin, zipfile.ZipFile(
                    cloned_path, "w"
                ) as zout:
                    for item in zin.infolist():
                        data = zin.read(item.filename)
                        if item.filename == "dag_nodes.json":
                            nodes: list[dict[str, Any]] = json.loads(data.decode("utf-8"))
                            chosen = self._pick_target_node(nodes, tamper_type, target_node_hash)
                            mutated_hash = str(chosen["node_hash"])

                            if tamper_type == "mutate_confidence":
                                old_val = chosen["payload"].get("confidence_summary", 0.9)
                                chosen["payload"]["confidence_summary"] = 0.01
                                description = (
                                    f"Mutated InferenceRecord confidence_summary "
                                    f"({old_val} -> 0.01) on node {mutated_hash}"
                                )
                            elif tamper_type == "swap_model_hash":
                                old_h = chosen["payload"].get("model_registration_hash", "")
                                chosen["payload"]["model_registration_hash"] = "f" * 64
                                description = (
                                    f"Swapped model_registration_hash "
                                    f"({str(old_h)[:12]}... -> ffff...) on node {mutated_hash}"
                                )
                            elif tamper_type == "alter_timestamp":
                                old_ts = chosen["timestamp_utc"]
                                chosen["timestamp_utc"] = "1999-01-01T00:00:00+00:00"
                                description = (
                                    f"Altered timestamp_utc ({old_ts} -> 1999-01-01T00:00:00+00:00) "
                                    f"on node {mutated_hash}"
                                )

                            data = json.dumps(nodes, indent=2, sort_keys=True).encode("utf-8")
                        zout.writestr(item, data)

            after_report = verify_bundle(cloned_path, trusted_pubkey_path=pub_path)

        diff_summary = {
            "before_status": before_report.status,
            "after_status": after_report.status,
            "bundle_signature_valid": after_report.bundle_signature_valid,
            "dag_integrity_valid": after_report.dag_integrity_valid,
            "merkle_proofs_valid": after_report.merkle_proofs_valid,
            "failed_node_hashes": after_report.failed_node_hashes,
            "failed_proof_indices": after_report.failed_proof_indices,
            "failure_reasons": [f.reason for f in after_report.failures],
        }
        return TamperSimulationResponse(
            mission_id=art.mission_id,
            tamper_type=tamper_type,
            target_node_hash=mutated_hash,
            mutation_description=description,
            before_report=before_report,
            after_report=after_report,
            diff_summary=diff_summary,
        )

    def run_benchmark(self, seed: int = 42) -> BenchmarkReport:
        with self._benchmark_lock:
            report = run_adversarial_benchmark(seed=seed)
            self._latest_benchmark = report
            return report

    def get_latest_benchmark(self) -> BenchmarkReport:
        if (cached := self._latest_benchmark) is not None:
            return cached
        with self._benchmark_lock:
            if self._latest_benchmark is None:
                self._latest_benchmark = run_adversarial_benchmark(seed=42)
            return self._latest_benchmark

    @staticmethod
    def _pick_target_node(
        nodes: list[dict[str, Any]],
        tamper_type: TamperType,
        target_node_hash: str | None,
    ) -> dict[str, Any]:
        if target_node_hash is not None:
            for node in nodes:
                if node.get("node_hash") == target_node_hash:
                    return node
            raise KeyError(f"Unknown target_node_hash: {target_node_hash}")

        preferred_type = (
            "InferenceRecord"
            if tamper_type in ("mutate_confidence", "swap_model_hash")
            else "FinalReport"
        )
        for node in nodes:
            if node.get("node_type") == preferred_type:
                return node
        return nodes[-1]

    @staticmethod
    def _to_summary(art: MissionRunArtifact) -> MissionSummary:
        return MissionSummary(
            mission_id=art.mission_id,
            mission_name=art.mission_name,
            seed=art.seed,
            enabled_attacks=art.enabled_attacks,
            total_samples=art.policy_report.total_samples,
            decision_counts=art.policy_report.decision_counts,
            bundle_status=art.bundle_verification.status,
            ledger_verified=art.ledger_verified,
            quarantined_contributors=art.policy_report.quarantined_contributors,
            model_reliability_score=art.model_audit.model_reliability_score,
        )
