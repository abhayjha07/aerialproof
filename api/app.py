from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import tempfile
import uuid
import zipfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import ExifTags, Image

from api.execution import BoundedWorkRoute, WorkCapacity, unavailable

from api.schemas import (
    BenchmarkResponse,
    BundleUploadResponse,
    DAGResponse,
    ForensicsUploadResponse,
    HealthResponse,
    MissionDetailResponse,
    MissionSummary,
    ModelAuditUploadResponse,
    PolicyResponse,
    RunDemoMissionRequest,
    SampleDetailResponse,
    TamperSimulationRequest,
    TamperSimulationResponse,
    TimestampVerificationCapability,
)
from api.store import DEFAULT_MAX_MISSIONS, MissionCapacityError, MissionStore
from engine.attacks.pipeline import _build_visual_maps
from engine.crypto.bundle import verify_bundle
from engine.forensics.analyzer import ForensicsEngine
from engine.model_audit.models import ModelAuditReport
from engine.model_audit.identity import inspect_onnx_model

MAX_UPLOAD_BYTES = 52_428_800
MAX_ONNX_UPLOAD_BYTES = 104_857_600
MAX_IMAGE_PIXELS = 100_000_000
DEFAULT_ANALYSIS_WORKERS = 2
DEFAULT_ANALYSIS_WAITING = 2

CORS_ORIGINS_ENV_VAR = "AERIALPROOF_CORS_ORIGINS"
TSA_CA_ENV_VAR = "AERIALPROOF_TSA_CA"
DEFAULT_DEV_CORS_ORIGINS: tuple[str, ...] = (
    "http://127.0.0.1:5187",
    "http://localhost:5187",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
)


def _normalize_cors_origin(raw: str) -> str:
    candidate = raw.strip()
    if not candidate:
        raise ValueError("CORS origin entries cannot be empty.")
    if "*" in candidate:
        raise ValueError(
            "Wildcard CORS origins ('*') are not allowed; specify an explicit origin allowlist."
        )
    stripped = candidate.rstrip("/")
    parsed = urlsplit(stripped)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid CORS origin {raw!r}: expected http(s)://host[:port].")
    if parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError(
            f"Invalid CORS origin {raw!r}: origin must not include credentials, paths, queries, or fragments."
        )
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError(f"Invalid CORS origin {raw!r}: missing hostname.")
    port = parsed.port
    formatted_host = f"[{host}]" if ":" in host else host
    netloc = f"{formatted_host}:{port}" if port is not None else formatted_host
    return f"{parsed.scheme.lower()}://{netloc}"


def resolve_cors_origins(configured_origins: Sequence[str] | None = None) -> list[str]:
    """Resolve explicit CORS origins from argument, `AERIALPROOF_CORS_ORIGINS`, or local dev defaults."""
    if configured_origins is not None:
        raw_items = list(configured_origins)
    else:
        raw_env = os.environ.get(CORS_ORIGINS_ENV_VAR)
        if raw_env is None or not raw_env.strip():
            return list(DEFAULT_DEV_CORS_ORIGINS)
        raw_items = [item for item in raw_env.split(",") if item.strip()]

    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        normalized = _normalize_cors_origin(item)
        if normalized not in seen:
            seen.add(normalized)
            deduped.append(normalized)
    return deduped


def timestamp_runtime_available() -> bool:
    """Check the local OpenSSL CLI commands once at application startup."""
    try:
        return all(
            subprocess.run(
                ["openssl", command, "-help"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
            ).returncode == 0
            for command in ("ts", "cms")
        )
    except (OSError, subprocess.TimeoutExpired):
        return False


def configured_tsa_ca() -> Path | None:
    value = os.environ.get(TSA_CA_ENV_VAR, "").strip()
    if not value:
        return None
    path = Path(value).resolve()
    if not path.is_file() or not os.access(path, os.R_OK):
        raise ValueError(f"{TSA_CA_ENV_VAR} must name a readable TSA CA PEM file.")
    return path


def create_app(
    storage_dir: Path | None = None,
    *,
    cors_origins: Sequence[str] | None = None,
    analysis_workers: int | None = None,
    analysis_waiting: int | None = None,
    max_missions: int | None = None,
) -> FastAPI:
    """Create and configure the AerialProof FastAPI application delegating to `engine/`."""
    app = FastAPI(
        title="AerialProof Assurance API",
        version="0.1.0",
        description="Tamper-evident evidence integrity and cryptographic provenance workbench API",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolve_cors_origins(cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    tsa_ca = configured_tsa_ca()
    timestamp_verification = TimestampVerificationCapability(
        runtime_available=timestamp_runtime_available(),
        trusted_ca_configured=tsa_ca is not None,
    )

    def setting(override: int | None, name: str, default: int) -> int:
        return override if override is not None else int(os.environ.get(name, str(default)))

    app.state.work_capacity = WorkCapacity(
        setting(analysis_workers, "AERIALPROOF_ANALYSIS_WORKERS", DEFAULT_ANALYSIS_WORKERS),
        setting(analysis_waiting, "AERIALPROOF_ANALYSIS_WAITING", DEFAULT_ANALYSIS_WAITING),
    )
    heavy = APIRouter(route_class=BoundedWorkRoute)
    store = MissionStore(
        storage_dir=storage_dir,
        max_missions=setting(max_missions, "AERIALPROOF_MAX_MISSIONS", DEFAULT_MAX_MISSIONS),
    )
    app.state.store = store

    def read_upload_limited(upload: UploadFile, max_bytes: int | None = None) -> bytes:
        byte_limit = MAX_UPLOAD_BYTES if max_bytes is None else max_bytes
        parts: list[bytes] = []
        total = 0
        while chunk := upload.file.read(1024 * 1024):
            total += len(chunk)
            if total > byte_limit:
                raise HTTPException(status_code=413, detail={"code": "FILE_TOO_LARGE", "reason": f"Upload exceeds {byte_limit} bytes"})
            parts.append(chunk)
        return b"".join(parts)

    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            engine_pure_python=True,
            policy_version=store.policy.policy_version,
            policy_digest=store.policy_digest,
            mission_count=store.mission_count(),
            timestamp_verification=timestamp_verification,
        )

    @app.get("/api/policy", response_model=PolicyResponse)
    async def get_policy() -> PolicyResponse:
        return PolicyResponse(policy=store.policy, policy_digest=store.policy_digest)

    @app.get("/api/missions", response_model=list[MissionSummary])
    async def list_missions() -> list[MissionSummary]:
        return store.list_missions()

    @heavy.post("/api/missions/run-demo", response_model=MissionSummary)
    def run_demo_mission(req: RunDemoMissionRequest) -> MissionSummary:
        try:
            return store.run_demo_mission(
                seed=req.seed,
                enabled_attacks=req.enabled_attacks,
                mission_name=req.mission_name,
            )
        except MissionCapacityError as exc:
            raise unavailable("MISSION_CAPACITY_EXHAUSTED", str(exc)) from exc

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

    @heavy.post(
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

    @heavy.post("/api/forensics/upload", response_model=ForensicsUploadResponse)
    def upload_forensics(file: UploadFile = File(...)) -> ForensicsUploadResponse:
        try:
            raw = read_upload_limited(file)
            return inspect_image(raw, file.filename)
        finally:
            file.file.close()

    def inspect_image(raw: bytes, filename: str | None) -> ForensicsUploadResponse:
        try:
            with Image.open(io.BytesIO(raw)) as image:
                width, height = image.size
                image_format = (image.format or "UNKNOWN").upper()
                if width * height > MAX_IMAGE_PIXELS:
                    raise HTTPException(status_code=413, detail={"code": "PIXEL_LIMIT_EXCEEDED", "reason": f"Image exceeds {MAX_IMAGE_PIXELS} decoded pixels"})
                if image_format not in {"JPEG", "PNG", "WEBP"}:
                    raise HTTPException(status_code=415, detail={"code": "UNSUPPORTED_FORMAT", "reason": "Upload a JPEG, PNG, or WebP image"})
                if min(width, height) < 8:
                    raise HTTPException(status_code=422, detail={"code": "INVALID_IMAGE_DIMENSIONS", "reason": "Spatial inspection needs at least 8 pixels on each axis."})
                exif_values: dict[str, str] = {}
                exif_status = "absent"
                try:
                    for tag, value in image.getexif().items():
                        key = ExifTags.TAGS.get(tag, str(tag))
                        if key in {"Make", "Model", "DateTimeOriginal", "DateTime", "LensModel", "ISOSpeedRatings", "ExposureTime", "FNumber", "GPSInfo", "Orientation"}:
                            exif_values[key] = str(value)
                    exif_status = "present" if exif_values else "absent"
                except Exception:
                    exif_status = "unreadable"
                image.load()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise HTTPException(status_code=413, detail={"code": "PIXEL_LIMIT_EXCEEDED", "reason": str(exc)}) from exc
        except (OSError, ValueError, SyntaxError) as exc:
            raise HTTPException(status_code=422, detail={"code": "INVALID_IMAGE", "reason": "The uploaded bytes are not a decodable image"}) from exc

        report = ForensicsEngine().analyze_image(raw, frame_id=f"upload-{uuid.uuid4().hex}")
        visuals = _build_visual_maps(raw, report, compact_real=True)
        patches = report.patch_quality.patches if report.patch_quality else []
        values = sorted(p.laplacian_var for p in patches)
        p50 = values[(len(values) - 1) // 2] if values else 0.0
        p90 = values[int((len(values) - 1) * 0.9)] if values else 0.0
        sharp_fraction = sum(v >= 50.0 for v in values) / len(values) if values else 0.0
        return ForensicsUploadResponse(
            engine_source="local_python_fastapi", filename=filename or "upload", format=image_format,
            sha256=hashlib.sha256(raw).hexdigest(), width=width, height=height,
            rgb_data_url=f"data:image/jpeg;base64,{visuals.rgb_b64}",
            ela_data_url=f"data:image/png;base64,{visuals.ela_b64}",
            srm_data_url=f"data:image/png;base64,{visuals.srm_b64}",
            ela_label="Python engine ELA (Pillow JPEG encoder)",
            ela_block_max_to_median_ratio=report.spatial_tampering.ela.ela_block_max_to_median_ratio if report.spatial_tampering else 1.0,
            srm_noise_inconsistency_ratio=report.spatial_tampering.srm.noise_inconsistency_ratio if report.spatial_tampering else 1.0,
            container=report.container.model_dump(mode="json"), forensics=report,
            exif=exif_values or None, exif_status=exif_status,
            patch_sharpness={"p90": float(p90), "p50": float(p50), "sharp_fraction": float(sharp_fraction)},
            limitations=["Software image inspection does not authenticate the camera or capture process.", "Statistical image-forensics signals are empirical diagnostics, not proof of authenticity."],
        )

    @heavy.post("/api/bundles/verify-upload", response_model=BundleUploadResponse)
    def verify_uploaded_bundle(file: UploadFile = File(...)) -> BundleUploadResponse:
        try:
            raw = read_upload_limited(file)
            return inspect_bundle(raw)
        finally:
            file.file.close()

    def inspect_bundle(raw: bytes) -> BundleUploadResponse:
        with tempfile.TemporaryDirectory(prefix="aerialproof-upload-") as temp_dir:
            bundle_path = Path(temp_dir) / "upload.aproof"
            bundle_path.write_bytes(raw)
            report = verify_bundle(bundle_path, tsa_ca=tsa_ca)
            nodes: list[dict[str, object]] = []
            if report.verified:
                try:
                    with zipfile.ZipFile(bundle_path) as archive:
                        nodes = json.loads(archive.read("dag_nodes.json").decode("utf-8"))
                except Exception:
                    nodes = []
            return BundleUploadResponse(report=report, nodes=nodes)

    @heavy.post("/api/model-audit/upload", response_model=ModelAuditUploadResponse)
    def upload_model_audit(file: UploadFile = File(...)) -> ModelAuditUploadResponse:
        try:
            raw = read_upload_limited(file, MAX_ONNX_UPLOAD_BYTES)
            return inspect_model(raw)
        finally:
            file.file.close()

    def inspect_model(raw: bytes) -> ModelAuditUploadResponse:
        with tempfile.TemporaryDirectory(prefix="aerialproof-upload-") as temp_dir:
            model_path = Path(temp_dir) / "upload.onnx"
            model_path.write_bytes(raw)
            try:
                identity = inspect_onnx_model(model_path)
            except ValueError as exc:
                if "external tensor data" in str(exc).lower():
                    raise HTTPException(status_code=422, detail={"code": "EXTERNAL_DATA_REJECTED", "reason": str(exc)}) from exc
                raise HTTPException(status_code=422, detail={"code": "INVALID_ONNX", "reason": str(exc)}) from exc
            except Exception as exc:
                raise HTTPException(status_code=422, detail={"code": "INVALID_ONNX", "reason": f"ONNX parsing failed: {exc}"}) from exc
            return ModelAuditUploadResponse(
                identity=identity,
                limitations=["Structural identity is not a proof that model behavior is benign or free of backdoors.", "Custom ONNX operators are not loaded or executed by this endpoint."],
            )

    @heavy.post("/api/benchmark/run", response_model=BenchmarkResponse)
    def run_benchmark(seed: int = 42) -> BenchmarkResponse:
        return BenchmarkResponse(report=store.run_benchmark(seed=seed))

    @heavy.get("/api/benchmark/latest", response_model=BenchmarkResponse)
    def get_latest_benchmark() -> BenchmarkResponse:
        return BenchmarkResponse(report=store.get_latest_benchmark())

    app.include_router(heavy)
    return app


app: FastAPI = create_app()
