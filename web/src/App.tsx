import { Loader2 } from 'lucide-react';
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { HeroLanding } from './components/HeroLanding';
import {
  WorkbenchHeader,
  type WorkbenchTabId,
} from './components/WorkbenchHeader';
import { ForensicsInspectorTab } from './components/tabs/ForensicsInspectorTab';
import { MissionTriageTab } from './components/tabs/MissionTriageTab';
import { LiveInspectTab, type UploadIntent } from './components/tabs/LiveInspectTab';
import {
  discoverWorkspaceConnection,
  loadWorkspaceMission,
  loadMissionBundleFromLiveApi,
  runLiveBenchmark,
  runLiveDemoMission,
  verifyMissionSampleBundle,
  type ActiveWorkspaceData,
  type WorkspaceConnection,
  type MissionSampleBundleVerification,
} from './lib/dataClient';

const BenchmarkPolicyTab = lazy(() => import('./components/tabs/BenchmarkPolicyTab').then(module => ({default:module.BenchmarkPolicyTab})));
const DatasetAuditTab = lazy(() => import('./components/tabs/DatasetAuditTab').then(module => ({default:module.DatasetAuditTab})));
const ModelAuditTab = lazy(() => import('./components/tabs/ModelAuditTab').then(module => ({default:module.ModelAuditTab})));
const ProvenanceDagTab = lazy(() => import('./components/tabs/ProvenanceDagTab').then(module => ({default:module.ProvenanceDagTab})));

function isAbortError(err: unknown): boolean {
  return (
    (err instanceof DOMException && err.name === 'AbortError') ||
    (err instanceof Error && err.name === 'AbortError')
  );
}

export function App() {
  const [connection, setConnection] = useState<WorkspaceConnection | null>(null);
  const [missionLoadError, setMissionLoadError] = useState<string | null>(null);
  const [workspace, setWorkspace] = useState<ActiveWorkspaceData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [headingNavigation, setHeadingNavigation] = useState(0);
  const [viewMode, setViewMode] = useState<'hero' | 'workspace'>('hero');
  const [uploadIntent, setUploadIntent] = useState<UploadIntent>();
  const [activeTab, setActiveTab] = useState<WorkbenchTabId>('triage');
  const [selectedSampleId, setSelectedSampleId] = useState<string>('');
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [bundleCheck, setBundleCheck] = useState<MissionSampleBundleVerification | null>(null);
  const [verifyingBundle, setVerifyingBundle] = useState(false);
  const connectionRequest = useRef<Promise<WorkspaceConnection> | null>(null);
  const initialMissionRequest = useRef<AbortController | null>(null);
  const navigationRevision = useRef(0);
  const activeMissionIdRef = useRef<string | null>(null);
  const bundleReqSeqRef = useRef(0);
  const bundleAbortRef = useRef<AbortController | null>(null);

  const resetSessionBundleCheck = () => {
    bundleAbortRef.current?.abort();
    bundleAbortRef.current = null;
    bundleReqSeqRef.current += 1;
    setBundleCheck(null);
    setVerifyingBundle(false);
  };

  useEffect(() => {
    const controller = new AbortController();
    const discovery = discoverWorkspaceConnection(controller.signal);
    connectionRequest.current = discovery;
    void discovery.then((next) => {
      if (!controller.signal.aborted) setConnection(next);
    }, () => {
      // The discovery promise only rejects if startup was cancelled.
    });
    return () => {
      controller.abort();
      initialMissionRequest.current?.abort();
      bundleAbortRef.current?.abort();
    };
  }, []);

  const applyMission = (next: ActiveWorkspaceData) => {
    activeMissionIdRef.current = next.currentMissionId;
    resetSessionBundleCheck();
    setWorkspace(next);
    const firstTriage = next.missionDetail.policy_report.triage_queue[0]?.sample_id;
    setSelectedSampleId(
      firstTriage ?? next.missionDetail.samples_overview[0]?.sample_id ?? '',
    );
  };

  const startMissionLoad = async () => {
    const discovery = connectionRequest.current;
    if (activeMissionIdRef.current || initialMissionRequest.current || !discovery) return;
    const controller = new AbortController();
    initialMissionRequest.current = controller;
    setMissionLoadError(null);
    try {
      const availableConnection = await discovery;
      const next = await loadWorkspaceMission(availableConnection, controller.signal);
      // Cache the loaded mission without changing the user's current view.
      if (!controller.signal.aborted) applyMission(next);
    } catch (err: unknown) {
      if (!controller.signal.aborted) {
        setMissionLoadError(err instanceof Error ? err.message : 'Mission data is unavailable.');
      }
    } finally {
      controller.abort();
      if (initialMissionRequest.current === controller) initialMissionRequest.current = null;
    }
  };

  useLayoutEffect(() => {
    if (headingNavigation > 0) {
      document.getElementById(viewMode === 'workspace' ? 'workspace-title' : 'landing-title')?.focus();
    }
  }, [viewMode, headingNavigation]);

  const handleEnterWorkspace = (initialTab: WorkbenchTabId = 'triage') => {
    navigationRevision.current += 1;
    if (initialTab !== 'live-inspect') void startMissionLoad();
    setActiveTab(initialTab);
    setViewMode('workspace');
    setHeadingNavigation(value => value + 1);
  };

  const handleInspectSample = (sampleId: string) => {
    handleEnterWorkspace('forensics');
    setSelectedSampleId(sampleId);
  };

  const handleSelectMission = async (missionId: string) => {
    if (!workspace || workspace.mode !== 'LIVE ENGINE' || !workspace.apiBaseUrl) {
      return;
    }
    resetSessionBundleCheck();
    setBusyAction('load-mission');
    setError(null);
    try {
      const next = await loadMissionBundleFromLiveApi(
        workspace.apiBaseUrl,
        missionId,
        workspace.policy,
        workspace.policyDigest,
        workspace.missions,
        workspace.benchmark,
      );
      applyMission(next);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to switch mission');
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunPresetMission = async (preset: 'clean' | 'multi' | 'model_swap') => {
    if (!workspace || workspace.mode !== 'LIVE ENGINE') return;
    resetSessionBundleCheck();
    const revision = navigationRevision.current;
    setBusyAction('run-mission');
    setError(null);
    try {
      const attacks =
        preset === 'clean'
          ? []
          : preset === 'model_swap'
            ? ['silent_model_swap']
            : [
                'splice',
                'trailing_bytes',
                'telemetry_spoof',
                'near_dup_flood',
                'ood_injection',
                'label_flip',
              ];
      const next = await runLiveDemoMission(workspace, {
        seed: 42,
        enabledAttacks: attacks,
        missionName: `live-${preset}`,
      });
      applyMission(next);
      if (preset === 'model_swap' && navigationRevision.current === revision) {
        setActiveTab('model');
      }
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Live mission execution failed');
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunBenchmark = async () => {
    if (!workspace || workspace.mode !== 'LIVE ENGINE') return;
    setBusyAction('run-benchmark');
    setError(null);
    try {
      const report = await runLiveBenchmark(workspace, 42);
      setWorkspace((prev) => (prev ? { ...prev, benchmark: report } : prev));
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Live benchmark run failed');
    } finally {
      setBusyAction(null);
    }
  };

  const handleVerifyMissionSampleBundle = async () => {
    if (!workspace) return;
    const expectedMissionId = workspace.currentMissionId;
    bundleAbortRef.current?.abort();
    const controller = new AbortController();
    bundleAbortRef.current = controller;
    const seq = ++bundleReqSeqRef.current;
    setVerifyingBundle(true);
    try {
      const verification = await verifyMissionSampleBundle(workspace, {
        signal: controller.signal,
      });
      if (
        seq !== bundleReqSeqRef.current ||
        activeMissionIdRef.current !== expectedMissionId
      ) {
        return;
      }
      setBundleCheck(verification);
    } catch (err: unknown) {
      if (isAbortError(err)) {
        return;
      }
      if (
        seq !== bundleReqSeqRef.current ||
        activeMissionIdRef.current !== expectedMissionId
      ) {
        return;
      }
      setBundleCheck({
        missionId: expectedMissionId,
        status: 'unavailable',
        association: null,
        associationReason: 'Sample bundle check failed unexpectedly.',
        bundleUrl: workspace.bundleDownloadUrl,
        verifierEngine: workspace.mode === 'LIVE ENGINE' ? 'live_api' : 'browser',
        verifiedAtUtc: new Date().toISOString(),
        result: null,
        errorMessage:
          err instanceof Error
            ? `${err.message} The loaded snapshot remains usable.`
            : 'Sample bundle unavailable. The loaded snapshot remains usable.',
      });
    } finally {
      if (
        seq === bundleReqSeqRef.current &&
        activeMissionIdRef.current === expectedMissionId
      ) {
        setVerifyingBundle(false);
      }
    }
  };

  if (viewMode === 'hero') {
    return (
      <HeroLanding
        onOpenUpload={(intent) => {
          setUploadIntent(intent);
          handleEnterWorkspace('live-inspect');
        }}
        onExploreMission={(tab = 'triage') => handleEnterWorkspace(tab)}
      />
    );
  }

  return (
    <div className="evidence-workspace min-h-screen bg-[#05090E] text-[#DCEAF2]" data-workspace-section={activeTab}>
      <WorkbenchHeader
        workspace={workspace}
        connection={connection}
        activeTab={activeTab}
        titleOverride={activeTab === 'live-inspect' ? (
          uploadIntent === 'image' ? 'Inspect image'
            : uploadIntent === 'bundle' ? 'Verify evidence bundle'
            : undefined
        ) : undefined}
        onSelectTab={(tab) => {
          if (activeTab !== tab) navigationRevision.current += 1;
          if (tab === 'live-inspect' && activeTab !== tab) setUploadIntent(undefined);
          if (tab !== 'live-inspect' && !missionLoadError) void startMissionLoad();
          setActiveTab(tab);
        }}
        onSelectMission={(id) => void handleSelectMission(id)}
        onRunPresetMission={(preset) => void handleRunPresetMission(preset)}
        onOpenHero={() => {
          navigationRevision.current += 1;
          setViewMode('hero');
          setHeadingNavigation(value => value + 1);
        }}
        busyAction={busyAction}
      />

      <main className="mx-auto min-w-0 max-w-[1600px] px-4 py-5 sm:px-6">
        <p role="status" aria-atomic="true" className="sr-only">
          {activeTab !== 'live-inspect' && !error && !missionLoadError && (workspace ? 'Mission data ready.' : 'Loading sample mission.')}
        </p>
        {error && activeTab !== 'live-inspect' ? (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-4 py-2.5 font-mono-tech text-xs text-[#DCEAF2] [overflow-wrap:anywhere]"
          >
            {error}
          </div>
        ) : null}

        <div
          id={`panel-${activeTab}`}
          role="tabpanel"
          aria-labelledby={`tab-${activeTab}`}
          tabIndex={0}
          className="min-w-0"
        >
          {activeTab !== 'live-inspect' && workspace?.apiFallbackReason === 'mission_load_failed' && (
            <p className="mb-4 text-sm text-[#E6A74B]">{workspace.apiFallbackNotice}</p>
          )}

          {!workspace && missionLoadError && activeTab !== 'live-inspect' && (
            <div className="space-y-3">
              <p role="alert" className="text-sm text-[#E35D5B] [overflow-wrap:anywhere]">
                Could not load the sample mission. {missionLoadError}
              </p>
              <button type="button" onClick={() => void startMissionLoad()}
                className="min-h-10 rounded-md border border-[#13C8E8]/45 px-3 text-sm text-[#83E8F8]">
                Retry loading sample mission
              </button>
            </div>
          )}

          {!workspace && !missionLoadError && activeTab !== 'live-inspect' && (
            <p className="flex items-center gap-2 text-sm text-[#A9B8C5]">
              <Loader2 className="h-4 w-4 animate-spin text-[#13C8E8]" aria-hidden="true" />
              Loading sample mission…
            </p>
          )}

          {workspace && activeTab === 'triage' ? (
            <MissionTriageTab
              mission={workspace.missionDetail}
              samplesById={workspace.samplesById}
              onInspectSample={handleInspectSample}
              snapshotLoadChecks={workspace.snapshotLoadChecks}
              bundleCheck={bundleCheck}
              verifyingBundle={verifyingBundle}
              onVerifySampleBundle={() => void handleVerifyMissionSampleBundle()}
            />
          ) : null}

          {workspace && activeTab === 'forensics' ? (
            <ForensicsInspectorTab
              samplesOverview={workspace.missionDetail.samples_overview}
              samplesById={workspace.samplesById}
              selectedSampleId={selectedSampleId}
              onSelectSample={setSelectedSampleId}
              onBackToTriage={() => handleEnterWorkspace('triage')}
            />
          ) : null}

          <Suspense fallback={<p role="status">Opening analysis tools…</p>}>
          {workspace && activeTab === 'provenance'  ? <ProvenanceDagTab workspace={workspace} /> : null}

          {workspace && activeTab === 'dataset' ? (
            <DatasetAuditTab
              datasetAudit={workspace.missionDetail.dataset_audit}
              onInspectSample={handleInspectSample}
            />
          ) : null}

          {workspace && activeTab === 'model' ? <ModelAuditTab modelAudit={workspace.modelAudit} /> : null}

          {workspace && activeTab === 'benchmark' ? (
            <BenchmarkPolicyTab
              mode={workspace.mode}
              benchmark={workspace.benchmark}
              policy={workspace.policy}
              policyDigest={workspace.policyDigest}
              onRunBenchmark={() => void handleRunBenchmark()}
              busyAction={busyAction}
            />
          ) : null}

          </Suspense>
          {activeTab === 'live-inspect' ? (
            <LiveInspectTab mode={connection?.mode ?? 'STATIC DEMO'} apiBaseUrl={connection?.apiBaseUrl ?? null} intent={uploadIntent} />
          ) : null}
        </div>
        {workspace && activeTab !== 'live-inspect' && (
          <p className="mt-6 border-t border-white/10 pt-3 text-xs text-[#A9B8C5]">
            {workspace.policy.audit_status_notice}
          </p>
        )}
      </main>
    </div>
  );
}

export default App;
