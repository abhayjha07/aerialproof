from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from api.schemas import (
    BenchmarkResponse,
    DAGResponse,
    HealthResponse,
    MissionDetailResponse,
    MissionSummary,
    PolicyResponse,
    RunDemoMissionRequest,
    SampleDetailResponse,
    TamperSimulationRequest,
    TamperSimulationResponse,
)
from api.store import MissionStore
from engine.model_audit.models import ModelAuditReport


def create_app(storage_dir: Path | None = None) -> FastAPI:
    """Create and configure the AerialProof FastAPI application delegating to `engine/`."""
    app = FastAPI(
        title="AerialProof Assurance API",
        version="0.1.0",
        description="Tamper-evident evidence integrity and cryptographic provenance workbench API",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    store = MissionStore(storage_dir=storage_dir)
    app.state.store = store

    @app.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            engine_pure_python=True,
            policy_version=store.policy.policy_version,
            policy_digest=store.policy_digest,
            mission_count=store.mission_count(),
        )

    @app.get("/api/policy", response_model=PolicyResponse)
    def get_policy() -> PolicyResponse:
        return PolicyResponse(policy=store.policy, policy_digest=store.policy_digest)

    @app.get("/api/missions", response_model=list[MissionSummary])
    def list_missions() -> list[MissionSummary]:
        return store.list_missions()

    @app.post("/api/missions/run-demo", response_model=MissionSummary)
    def run_demo_mission(req: RunDemoMissionRequest) -> MissionSummary:
        return store.run_demo_mission(
            seed=req.seed,
            enabled_attacks=req.enabled_attacks,
            mission_name=req.mission_name,
        )

    @app.get("/api/missions/{mission_id}", response_model=MissionDetailResponse)
    def get_mission_detail(mission_id: str) -> MissionDetailResponse:
        try:
            return store.get_mission_detail(mission_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get(
        "/api/missions/{mission_id}/samples/{sample_id}",
        response_model=SampleDetailResponse,
    )
    def get_sample_detail(mission_id: str, sample_id: str) -> SampleDetailResponse:
        try:
            return store.get_sample_detail(mission_id, sample_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/missions/{mission_id}/dag", response_model=DAGResponse)
    def get_mission_dag(mission_id: str) -> DAGResponse:
        try:
            return store.get_dag(mission_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/missions/{mission_id}/model-audit", response_model=ModelAuditReport)
    def get_model_audit(mission_id: str) -> ModelAuditReport:
        try:
            return store.get_model_audit(mission_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post(
        "/api/missions/{mission_id}/tamper-simulate",
        response_model=TamperSimulationResponse,
    )
    def simulate_tamper(
        mission_id: str,
        req: TamperSimulationRequest,
    ) -> TamperSimulationResponse:
        try:
            return store.simulate_tamper(
                mission_id,
                tamper_type=req.tamper_type,
                target_node_hash=req.target_node_hash,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/missions/{mission_id}/bundle")
    def download_bundle(mission_id: str) -> Response:
        try:
            bundle_bytes = store.get_bundle_bytes(mission_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return Response(
            content=bundle_bytes,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{mission_id}.aproof"'
            },
        )

    @app.post("/api/benchmark/run", response_model=BenchmarkResponse)
    def run_benchmark(seed: int = 42) -> BenchmarkResponse:
        return BenchmarkResponse(report=store.run_benchmark(seed=seed))

    @app.get("/api/benchmark/latest", response_model=BenchmarkResponse)
    def get_latest_benchmark() -> BenchmarkResponse:
        return BenchmarkResponse(report=store.get_latest_benchmark())

    return app


app: FastAPI = create_app()
