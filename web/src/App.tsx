import { Loader2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { HeroLanding } from './components/HeroLanding';
import {
  WorkbenchHeader,
  type WorkbenchTabId,
} from './components/WorkbenchHeader';
import { BenchmarkPolicyTab } from './components/tabs/BenchmarkPolicyTab';
import { DatasetAuditTab } from './components/tabs/DatasetAuditTab';
import { ForensicsInspectorTab } from './components/tabs/ForensicsInspectorTab';
import { MissionTriageTab } from './components/tabs/MissionTriageTab';
import { LiveInspectTab, type UploadIntent } from './components/tabs/LiveInspectTab';
import { ModelAuditTab } from './components/tabs/ModelAuditTab';
import { ProvenanceDagTab } from './components/tabs/ProvenanceDagTab';
import {
  initializeWorkspace,
  loadMissionBundleFromLiveApi,
  runLiveBenchmark,
  runLiveDemoMission,
  type ActiveWorkspaceData,
} from './lib/dataClient';

export function App() {
  const [workspace, setWorkspace] = useState<ActiveWorkspaceData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<'hero' | 'workspace'>('hero');
  const [uploadIntent, setUploadIntent] = useState<UploadIntent>();
  const [activeTab, setActiveTab] = useState<WorkbenchTabId>('triage');
  const [selectedSampleId, setSelectedSampleId] = useState<string>('');
  const [busyAction, setBusyAction] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    void initializeWorkspace()
      .then((data) => {
        if (cancelled) return;
        setWorkspace(data);
        const firstTriage = data.missionDetail.policy_report.triage_queue[0]?.sample_id;
        setSelectedSampleId(
          firstTriage ?? data.missionDetail.samples_overview[0]?.sample_id ?? '',
        );
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : 'Failed to load AerialProof workspace');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (viewMode === 'workspace') document.getElementById('workspace-title')?.focus();
  }, [viewMode]);

  const handleInspectSample = (sampleId: string) => {
    setSelectedSampleId(sampleId);
    setViewMode('workspace');
    setActiveTab('forensics');
  };

  const handleEnterWorkspace = (initialTab: WorkbenchTabId = 'triage') => {
    setActiveTab(initialTab);
    setViewMode('workspace');
  };

  const handleSelectMission = async (missionId: string) => {
    if (!workspace || workspace.mode !== 'LIVE ENGINE' || !workspace.apiBaseUrl) {
      return;
    }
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
      setWorkspace(next);
      const firstTriage = next.missionDetail.policy_report.triage_queue[0]?.sample_id;
      setSelectedSampleId(
        firstTriage ?? next.missionDetail.samples_overview[0]?.sample_id ?? '',
      );
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Failed to switch mission');
    } finally {
      setBusyAction(null);
    }
  };

  const handleRunPresetMission = async (preset: 'clean' | 'multi' | 'model_swap') => {
    if (!workspace || workspace.mode !== 'LIVE ENGINE') return;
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
      setWorkspace(next);
      const firstTriage = next.missionDetail.policy_report.triage_queue[0]?.sample_id;
      setSelectedSampleId(
        firstTriage ?? next.missionDetail.samples_overview[0]?.sample_id ?? '',
      );
      if (preset === 'model_swap') {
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

  if (viewMode === 'hero') {
    return (
      <HeroLanding
        onOpenUpload={(intent) => {
          setUploadIntent(intent);
          handleEnterWorkspace('live-inspect');
        }}
        onExploreMission={() => handleEnterWorkspace('triage')}
      />
    );
  }

  return (
    <div className="min-h-screen bg-[#05090E] text-[#DCEAF2]">
      <WorkbenchHeader
        workspace={workspace}
        activeTab={activeTab}
        titleOverride={activeTab === 'live-inspect' ? (
          uploadIntent === 'image' ? 'Inspect image'
            : uploadIntent === 'bundle' ? 'Verify evidence bundle'
            : undefined
        ) : undefined}
        onSelectTab={(tab) => {
          if (tab === 'live-inspect' && activeTab !== tab) setUploadIntent(undefined);
          setActiveTab(tab);
        }}
        onSelectMission={(id) => void handleSelectMission(id)}
        onRunPresetMission={(preset) => void handleRunPresetMission(preset)}
        onOpenHero={() => setViewMode('hero')}
        busyAction={busyAction}
      />

      <main className="mx-auto max-w-[1600px] px-4 py-5 sm:px-6">
        {error && (workspace || activeTab !== 'live-inspect') ? (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-4 py-2.5 font-mono-tech text-xs text-[#DCEAF2]"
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
          {!workspace && !error && activeTab !== 'live-inspect' && (
            <p role="status" className="flex items-center gap-2 text-sm text-[#A9B8C5]">
              <Loader2 className="h-4 w-4 animate-spin text-[#13C8E8]" aria-hidden="true" />
              Loading sample mission…
            </p>
          )}
          {workspace && activeTab === 'triage' ? (
            <MissionTriageTab
              mission={workspace.missionDetail}
              samplesById={workspace.samplesById}
              onInspectSample={handleInspectSample}
            />
          ) : null}

          {workspace && activeTab === 'forensics' ? (
            <ForensicsInspectorTab
              samplesOverview={workspace.missionDetail.samples_overview}
              samplesById={workspace.samplesById}
              selectedSampleId={selectedSampleId}
              onSelectSample={setSelectedSampleId}
            />
          ) : null}

          {workspace && activeTab === 'provenance' ? <ProvenanceDagTab workspace={workspace} /> : null}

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

          {activeTab === 'live-inspect' ? (
            <LiveInspectTab mode={workspace?.mode ?? 'STATIC DEMO'} apiBaseUrl={workspace?.apiBaseUrl ?? null} intent={uploadIntent} />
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
