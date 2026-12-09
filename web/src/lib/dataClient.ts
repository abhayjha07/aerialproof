import type {
  BenchmarkResponse,
  BenchmarkReport,
  DAGResponse,
  HealthResponse,
  MissionDetailResponse,
  MissionSummary,
  ModelAuditReport,
  PolicyConfig,
  PolicyResponse,
  SampleDetailResponse,
  StaticDemoSnapshot,
  TamperSimulationResponse,
  TamperType,
} from '../types/aerialproof';
import {
  simulateLocalTamper,
  validateLoadedNodes,
  verifyProvenanceChainLocally,
  type ClientVerificationReport,
} from './cryptoVerify';
import { parseStrictJson } from './jcs';

export type WorkbenchMode = 'LIVE ENGINE' | 'STATIC DEMO';

export interface ActiveWorkspaceData {
  mode: WorkbenchMode;
  apiBaseUrl: string | null;
  policy: PolicyConfig;
  policyDigest: string;
  missions: MissionSummary[];
  currentMissionId: string;
  missionDetail: MissionDetailResponse;
  samplesById: Record<string, SampleDetailResponse>;
  dag: DAGResponse;
  modelAudit: ModelAuditReport;
  benchmark: BenchmarkReport;
  bundleDownloadUrl: string;
}

const DEFAULT_API_URL = 'http://127.0.0.1:8000';

export function resolveApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_URL;
  if (typeof configured === 'string' && configured.trim().length > 0) {
    return configured.trim().replace(/\/+$/, '');
  }
  return DEFAULT_API_URL;
}

async function fetchJson<T>(url: string, init?: RequestInit, timeoutMs = 8000): Promise<T> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const resp = await fetch(url, { ...init, signal: controller.signal });
    if (!resp.ok) {
      const detail = await resp.text().catch(() => resp.statusText);
      throw new Error(`HTTP ${resp.status} (${url}): ${detail}`);
    }
    return parseStrictJson(await resp.text()) as T;
  } finally {
    window.clearTimeout(timer);
  }
}

export async function probeLiveBackend(apiBaseUrl: string, timeoutMs = 800): Promise<HealthResponse | null> {
  try {
    const health = await fetchJson<HealthResponse>(`${apiBaseUrl}/api/health`, undefined, timeoutMs);
    if (health && health.status === 'ok') {
      return health;
    }
    return null;
  } catch {
    return null;
  }
}

export async function loadMissionBundleFromLiveApi(
  apiBaseUrl: string,
  missionId: string,
  policy: PolicyConfig,
  policyDigest: string,
  missions: MissionSummary[],
  benchmark?: BenchmarkReport,
): Promise<ActiveWorkspaceData> {
  const [missionDetail, dag, modelAudit, benchResp] = await Promise.all([
    fetchJson<MissionDetailResponse>(`${apiBaseUrl}/api/missions/${missionId}`),
    fetchJson<DAGResponse>(`${apiBaseUrl}/api/missions/${missionId}/dag`),
    fetchJson<ModelAuditReport>(`${apiBaseUrl}/api/missions/${missionId}/model-audit`),
    benchmark
      ? Promise.resolve({ report: benchmark } satisfies BenchmarkResponse)
      : fetchJson<BenchmarkResponse>(`${apiBaseUrl}/api/benchmark/latest`, undefined, 30000),
  ]);

  await validateLoadedNodes(dag.nodes);
  const sampleIds = missionDetail.samples_overview.map((s) => s.sample_id);
  const sampleDetails = await Promise.all(
    sampleIds.map((sid) =>
      fetchJson<SampleDetailResponse>(`${apiBaseUrl}/api/missions/${missionId}/samples/${sid}`),
    ),
  );
  const samplesById: Record<string, SampleDetailResponse> = {};
  for (const s of sampleDetails) {
    samplesById[s.sample_id] = s;
  }

  return {
    mode: 'LIVE ENGINE',
    apiBaseUrl,
    policy,
    policyDigest,
    missions,
    currentMissionId: missionId,
    missionDetail,
    samplesById,
    dag,
    modelAudit,
    benchmark: benchResp.report,
    bundleDownloadUrl: `${apiBaseUrl}/api/missions/${missionId}/bundle`,
  };
}

export async function initializeWorkspace(): Promise<ActiveWorkspaceData> {
  const apiBaseUrl = resolveApiBaseUrl();
  const health = await probeLiveBackend(apiBaseUrl, 800);

  if (health !== null) {
    const [policyResp, existingMissions] = await Promise.all([
      fetchJson<PolicyResponse>(`${apiBaseUrl}/api/policy`),
      fetchJson<MissionSummary[]>(`${apiBaseUrl}/api/missions`),
    ]);

    let missions = existingMissions;
    if (missions.length === 0) {
      const created = await fetchJson<MissionSummary>(
        `${apiBaseUrl}/api/missions/run-demo`,
        {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            seed: 42,
            enabled_attacks: [
              'splice',
              'trailing_bytes',
              'telemetry_spoof',
              'near_dup_flood',
              'ood_injection',
              'label_flip',
            ],
            mission_name: 'floodnet-uav-demo',
          }),
        },
        30000,
      );
      missions = [created];
    }

    const activeMission = missions[0];
    if (!activeMission) {
      throw new Error('Live backend returned no missions');
    }

    return loadMissionBundleFromLiveApi(
      apiBaseUrl,
      activeMission.mission_id,
      policyResp.policy,
      policyResp.policy_digest,
      missions,
    );
  }

  // Static Demo Mode fallback (Netlify / Vercel / GitHub Pages / offline static host)
  const snapshot = await fetchJson<StaticDemoSnapshot>('./demo/demo_snapshot.json', undefined, 15000);
  await validateLoadedNodes(snapshot.dag.nodes);
  return {
    mode: 'STATIC DEMO',
    apiBaseUrl: null,
    policy: snapshot.policy,
    policyDigest: snapshot.policy_digest,
    missions: [snapshot.mission_summary],
    currentMissionId: snapshot.mission_summary.mission_id,
    missionDetail: snapshot.mission_detail,
    samplesById: snapshot.samples,
    dag: snapshot.dag,
    modelAudit: snapshot.model_audit,
    benchmark: snapshot.benchmark,
    bundleDownloadUrl: `./demo/${snapshot.bundle_filename}`,
  };
}

export async function runLiveDemoMission(
  current: ActiveWorkspaceData,
  options: {
    seed: number;
    enabledAttacks: string[];
    missionName: string;
  },
): Promise<ActiveWorkspaceData> {
  if (current.mode !== 'LIVE ENGINE' || !current.apiBaseUrl) {
    throw new Error('Live mission execution requires a reachable FastAPI backend');
  }
  const summary = await fetchJson<MissionSummary>(
    `${current.apiBaseUrl}/api/missions/run-demo`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        seed: options.seed,
        enabled_attacks: options.enabledAttacks,
        mission_name: options.missionName,
      }),
    },
    30000,
  );
  const updatedMissions = await fetchJson<MissionSummary[]>(`${current.apiBaseUrl}/api/missions`);
  return loadMissionBundleFromLiveApi(
    current.apiBaseUrl,
    summary.mission_id,
    current.policy,
    current.policyDigest,
    updatedMissions,
    current.benchmark,
  );
}

export async function runLiveBenchmark(current: ActiveWorkspaceData, seed = 42): Promise<BenchmarkReport> {
  if (current.mode !== 'LIVE ENGINE' || !current.apiBaseUrl) {
    throw new Error('Live benchmark execution requires a reachable FastAPI backend');
  }
  const resp = await fetchJson<BenchmarkResponse>(
    `${current.apiBaseUrl}/api/benchmark/run?seed=${seed}`,
    { method: 'POST' },
    45000,
  );
  return resp.report;
}

export interface UnifiedTamperOutcome {
  description: string;
  targetNodeHash: string | null;
  activeDag: DAGResponse;
  clientReport: ClientVerificationReport;
  serverReportSummary: {
    beforeStatus: string;
    afterStatus: string;
    bundleSignatureValid: boolean;
    dagIntegrityValid: boolean;
    merkleProofsValid: boolean;
    failedNodeHashes: string[];
    failureReasons: string[];
  } | null;
}

export async function executeTamperSimulation(
  current: ActiveWorkspaceData,
  tamperType: TamperType,
  targetNodeHash?: string,
): Promise<UnifiedTamperOutcome> {
  const localSim = simulateLocalTamper(current.dag, tamperType, targetNodeHash);
  const clientReport = await verifyProvenanceChainLocally(
    localSim.mutatedDag,
    current.dag.public_key_pem,
  );

  let serverReportSummary: UnifiedTamperOutcome['serverReportSummary'] = null;
  if (current.mode === 'LIVE ENGINE' && current.apiBaseUrl) {
    const apiRes = await fetchJson<TamperSimulationResponse>(
      `${current.apiBaseUrl}/api/missions/${current.currentMissionId}/tamper-simulate`,
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          tamper_type: tamperType,
          target_node_hash: targetNodeHash ?? null,
        }),
      },
      10000,
    );
    serverReportSummary = {
      beforeStatus: apiRes.before_report.status,
      afterStatus: apiRes.after_report.status,
      bundleSignatureValid: apiRes.after_report.bundle_signature_valid,
      dagIntegrityValid: apiRes.after_report.dag_integrity_valid,
      merkleProofsValid: apiRes.after_report.merkle_proofs_valid,
      failedNodeHashes: apiRes.after_report.failed_node_hashes,
      failureReasons: apiRes.after_report.failures.map((f) => f.reason),
    };
  }

  return {
    description: localSim.description,
    targetNodeHash: localSim.targetNodeHash,
    activeDag: localSim.mutatedDag,
    clientReport,
    serverReportSummary,
  };
}
