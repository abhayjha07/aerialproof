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
export type ApiConnectionStatus = 'connected' | 'static' | 'fallback';
export type ApiFallbackReason = 'configured_unreachable' | 'session_lost' | null;

export interface ActiveWorkspaceData {
  mode: WorkbenchMode;
  apiBaseUrl: string | null;
  apiStatus: ApiConnectionStatus;
  attemptedApiUrl: string | null;
  apiFallbackReason: ApiFallbackReason;
  apiFallbackNotice: string | null;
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
const LIVE_API_SESSION_STORAGE_KEY = 'aerialproof.lastConnectedApiUrl';

export function resolveConfiguredApiBaseUrl(): string | null {
  const configured = import.meta.env.VITE_API_URL;
  if (typeof configured === 'string' && configured.trim().length > 0) {
    return configured.trim().replace(/\/+$/, '');
  }
  return null;
}

export function resolveApiBaseUrl(): string {
  return resolveConfiguredApiBaseUrl() ?? DEFAULT_API_URL;
}

function readPreviousLiveApiUrl(): string | null {
  try {
    return window.sessionStorage?.getItem(LIVE_API_SESSION_STORAGE_KEY) ?? null;
  } catch {
    return null;
  }
}

function recordConnectedApiUrl(url: string): void {
  try {
    window.sessionStorage?.setItem(LIVE_API_SESSION_STORAGE_KEY, url);
  } catch {
    // Ignore storage unavailability in restricted browser contexts.
  }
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
    apiStatus: 'connected',
    attemptedApiUrl: apiBaseUrl,
    apiFallbackReason: null,
    apiFallbackNotice: null,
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
  const configuredApiUrl = resolveConfiguredApiBaseUrl();
  const apiBaseUrl = configuredApiUrl ?? DEFAULT_API_URL;
  const previousLiveUrl = readPreviousLiveApiUrl();
  const health = await probeLiveBackend(apiBaseUrl, 800);
  let liveLoadFailed = false;

  if (health !== null) {
    try {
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

      const loaded = await loadMissionBundleFromLiveApi(
        apiBaseUrl,
        activeMission.mission_id,
        policyResp.policy,
        policyResp.policy_digest,
        missions,
      );
      recordConnectedApiUrl(apiBaseUrl);
      return loaded;
    } catch {
      liveLoadFailed = true;
    }
  }

  // Static Demo Mode fallback (Netlify / Vercel / GitHub Pages / offline static host)
  const snapshot = await fetchJson<StaticDemoSnapshot>('./demo/demo_snapshot.json', undefined, 15000);
  await validateLoadedNodes(snapshot.dag.nodes);

  let apiStatus: ApiConnectionStatus = 'static';
  let attemptedApiUrl: string | null = null;
  let apiFallbackReason: ApiFallbackReason = null;
  let apiFallbackNotice: string | null = null;

  if (configuredApiUrl !== null) {
    apiStatus = 'fallback';
    attemptedApiUrl = configuredApiUrl;
    apiFallbackReason = 'configured_unreachable';
    apiFallbackNotice = `Configured API (${configuredApiUrl}) is unreachable — showing the sample.`;
  } else if (previousLiveUrl === apiBaseUrl || liveLoadFailed) {
    apiStatus = 'fallback';
    attemptedApiUrl = apiBaseUrl;
    apiFallbackReason = 'session_lost';
    apiFallbackNotice = `Local API (${apiBaseUrl}) is unreachable — showing the sample.`;
  }

  return {
    mode: 'STATIC DEMO',
    apiBaseUrl: null,
    apiStatus,
    attemptedApiUrl,
    apiFallbackReason,
    apiFallbackNotice,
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
