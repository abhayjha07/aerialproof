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
  verifyBundleViaApi,
  verifyUploadedBundle,
  type BundleUploadVerificationResult,
} from './bundleUpload';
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

export interface SnapshotLoadChecks {
  status: 'passed' | 'failed';
  nodesChecked: number;
  reason: string | null;
}

export type BundleMissionAssociation = 'matched' | 'standalone';

export interface MissionSampleBundleVerification {
  missionId: string;
  status: 'verified' | 'mismatch_standalone' | 'failed' | 'unavailable';
  association: BundleMissionAssociation | null;
  associationReason: string;
  bundleUrl: string;
  verifierEngine: 'browser' | 'live_api';
  verifiedAtUtc: string;
  result: BundleUploadVerificationResult | null;
  errorMessage: string | null;
}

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
  snapshotLoadChecks: SnapshotLoadChecks;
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
  const snapshotLoadChecks: SnapshotLoadChecks = {
    status: 'passed',
    nodesChecked: dag.nodes.length,
    reason: null,
  };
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
    snapshotLoadChecks,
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
  const snapshotLoadChecks: SnapshotLoadChecks = {
    status: 'passed',
    nodesChecked: snapshot.dag.nodes.length,
    reason: null,
  };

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
    snapshotLoadChecks,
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

export interface BundleAssociationResult {
  associated: boolean;
  reason: string;
}

export function evaluateBundleMissionAssociation(
  result: BundleUploadVerificationResult,
  mission: MissionDetailResponse,
  dag: DAGResponse,
): BundleAssociationResult {
  if (
    !result.verified ||
    !result.bundle_signature_valid ||
    !result.dag_integrity_valid ||
    !result.merkle_proofs_valid
  ) {
    return {
      associated: false,
      reason:
        'Bundle verification did not pass, so signed metadata could not be matched to this mission.',
    };
  }

  const recorded = mission.bundle_verification;
  const mismatches: string[] = [];

  if (!recorded.bundle_id || !result.bundle_id || result.bundle_id !== recorded.bundle_id) {
    mismatches.push(
      `bundle_id (${result.bundle_id ?? 'missing'} vs expected ${recorded.bundle_id ?? 'missing'})`,
    );
  }
  if (
    !recorded.merkle_root ||
    !result.merkle_root ||
    result.merkle_root !== recorded.merkle_root
  ) {
    mismatches.push(
      `merkle_root (${result.merkle_root ?? 'missing'} vs expected ${recorded.merkle_root ?? 'missing'})`,
    );
  }
  if (recorded.signer_key_id && result.signer_key_id !== recorded.signer_key_id) {
    mismatches.push(
      `signer_key_id (${result.signer_key_id ?? 'missing'} vs expected ${recorded.signer_key_id})`,
    );
  }

  if (result.nodes.length === 0 || result.nodes.length !== dag.nodes.length) {
    mismatches.push(`node_count (${result.nodes.length} vs expected ${dag.nodes.length})`);
  } else {
    const hashMismatchIndex = dag.nodes.findIndex(
      (node, index) => result.nodes[index]?.node_hash !== node.node_hash,
    );
    if (hashMismatchIndex >= 0) {
      mismatches.push(`DAG node hash at index ${hashMismatchIndex}`);
    }
  }

  const finalNodes = result.nodes.filter((n) => n.node_type === 'FinalReport');
  const recordedFinals = dag.nodes.filter((n) => n.node_type === 'FinalReport');
  const verifiedMissionId =
    typeof finalNodes[0]?.payload?.mission_id === 'string'
      ? finalNodes[0].payload.mission_id
      : null;
  const dagMissionId =
    typeof recordedFinals[0]?.payload?.mission_id === 'string'
      ? recordedFinals[0].payload.mission_id
      : null;

  if (verifiedMissionId !== null && verifiedMissionId !== mission.mission_id) {
    mismatches.push(
      `FinalReport mission_id (${verifiedMissionId} vs expected ${mission.mission_id})`,
    );
  } else if (
    verifiedMissionId === null &&
    (dagMissionId !== null || recordedFinals.length !== finalNodes.length)
  ) {
    mismatches.push('FinalReport mission_id missing in verified bundle');
  }

  if (mismatches.length > 0) {
    return {
      associated: false,
      reason: `Signed bundle metadata does not match this mission (${mismatches.join('; ')}). Displayed as standalone result.`,
    };
  }

  return {
    associated: true,
    reason:
      'Verified signed metadata (bundle_id, merkle_root, signer_key_id, and DAG node hashes) matches the loaded mission.',
  };
}

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  );
}

export async function verifyMissionSampleBundle(
  workspace: ActiveWorkspaceData,
  options?: {
    signal?: AbortSignal;
    trustedPublicKeyPem?: string | null;
    fetchFn?: typeof fetch;
  },
): Promise<MissionSampleBundleVerification> {
  const fetchImpl = options?.fetchFn ?? fetch;
  const missionId = workspace.currentMissionId;
  const bundleUrl = workspace.bundleDownloadUrl;
  const useLiveApi = workspace.mode === 'LIVE ENGINE' && Boolean(workspace.apiBaseUrl);
  const verifierEngine: 'browser' | 'live_api' = useLiveApi ? 'live_api' : 'browser';
  const verifiedAtUtc = new Date().toISOString();

  try {
    const response = await fetchImpl(bundleUrl, { signal: options?.signal });
    if (!response.ok) {
      return {
        missionId,
        status: 'unavailable',
        association: null,
        associationReason: `Bundle unavailable (HTTP ${response.status} from ${bundleUrl}).`,
        bundleUrl,
        verifierEngine,
        verifiedAtUtc,
        result: null,
        errorMessage: `Sample bundle could not be loaded (HTTP ${response.status}). The loaded snapshot remains usable.`,
      };
    }

    const bytes = new Uint8Array(await response.arrayBuffer());
    let result: BundleUploadVerificationResult;
    if (useLiveApi && workspace.apiBaseUrl) {
      const file = new File([bytes], 'mission.aproof', { type: 'application/zip' });
      result = await verifyBundleViaApi(workspace.apiBaseUrl, file, fetchImpl);
    } else {
      result = await verifyUploadedBundle(
        bytes,
        options?.trustedPublicKeyPem !== undefined
          ? { trustedPublicKeyPem: options.trustedPublicKeyPem }
          : undefined,
      );
    }

    if (!result.verified) {
      return {
        missionId,
        status: 'failed',
        association: 'standalone',
        associationReason:
          'Bundle verification failed, so signed metadata could not be matched to this mission. Shown as standalone result.',
        bundleUrl,
        verifierEngine,
        verifiedAtUtc,
        result,
        errorMessage: result.reasons[0] ?? `Verification status: ${result.status}`,
      };
    }

    const match = evaluateBundleMissionAssociation(
      result,
      workspace.missionDetail,
      workspace.dag,
    );
    return {
      missionId,
      status: match.associated ? 'verified' : 'mismatch_standalone',
      association: match.associated ? 'matched' : 'standalone',
      associationReason: match.reason,
      bundleUrl,
      verifierEngine,
      verifiedAtUtc,
      result,
      errorMessage: null,
    };
  } catch (err: unknown) {
    if (isAbortError(err)) {
      throw err;
    }
    const message =
      err instanceof Error ? err.message : 'Unable to fetch or verify the associated bundle.';
    return {
      missionId,
      status: 'unavailable',
      association: null,
      associationReason: `Bundle unavailable: ${message}`,
      bundleUrl,
      verifierEngine,
      verifiedAtUtc,
      result: null,
      errorMessage: `${message} The loaded snapshot remains usable.`,
    };
  }
}
