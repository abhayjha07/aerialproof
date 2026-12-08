import { AlertOctagon, Loader2 } from 'lucide-react';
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
import { LiveInspectTab } from './components/tabs/LiveInspectTab';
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

  if (error && !workspace) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#05090E] p-6">
        <div
          role="alert"
          className="max-w-lg rounded-lg border border-[#E35D5B]/45 bg-[#0A1119] p-6 text-sm text-[#DCEAF2]"
        >
          <div className="flex items-center gap-2 font-semibold text-[#E35D5B]">
            <AlertOctagon className="h-5 w-5" />
            Unable to Initialize AerialProof Workstation
          </div>
          <p className="mt-2 font-mono-tech text-xs text-[#8194A5]">{error}</p>
        </div>
      </div>
    );
  }

  if (!workspace) {
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-3 bg-[#05090E] p-6 text-[#8194A5]">
        <Loader2 className="h-7 w-7 animate-spin text-[#13C8E8]" />
        <p className="font-mono-tech text-xs">
          Probing Assurance Engine &amp; verifying cryptographic chain…
        </p>
      </div>
    );
  }

  if (viewMode === 'hero') {
    return (
      <HeroLanding
        workspace={workspace}
        onEnterWorkspace={handleEnterWorkspace}
        onSelectMission={(id) => void handleSelectMission(id)}
      />
    );
  }

  return (
    <div className="min-h-screen bg-[#05090E] text-[#DCEAF2]">
      <WorkbenchHeader
        mode={workspace.mode}
        policyVersion={workspace.policy.policy_version}
        policyDigest={workspace.policyDigest}
        auditNotice={workspace.policy.audit_status_notice}
        missions={workspace.missions}
        currentMissionId={workspace.currentMissionId}
        bundleDownloadUrl={workspace.bundleDownloadUrl}
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        onSelectMission={(id) => void handleSelectMission(id)}
        onRunPresetMission={(preset) => void handleRunPresetMission(preset)}
        onOpenHero={() => setViewMode('hero')}
        busyAction={busyAction}
      />

      <main className="mx-auto max-w-[1600px] px-4 py-5 sm:px-6">
        {error ? (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-4 py-2.5 font-mono-tech text-xs text-[#DCEAF2]"
          >
            {error}
          </div>
        ) : null}

        <div role="tabpanel" aria-labelledby={`tab-${activeTab}`}>
          {activeTab === 'triage' ? (
            <MissionTriageTab
              mission={workspace.missionDetail}
              samplesById={workspace.samplesById}
              onInspectSample={handleInspectSample}
            />
          ) : null}

          {activeTab === 'forensics' ? (
            <ForensicsInspectorTab
              samplesOverview={workspace.missionDetail.samples_overview}
              samplesById={workspace.samplesById}
              selectedSampleId={selectedSampleId}
              onSelectSample={setSelectedSampleId}
            />
          ) : null}

          {activeTab === 'provenance' ? <ProvenanceDagTab workspace={workspace} /> : null}

          {activeTab === 'dataset' ? (
            <DatasetAuditTab
              datasetAudit={workspace.missionDetail.dataset_audit}
              onInspectSample={handleInspectSample}
            />
          ) : null}

          {activeTab === 'model' ? <ModelAuditTab modelAudit={workspace.modelAudit} /> : null}

          {activeTab === 'benchmark' ? (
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
            <LiveInspectTab mode={workspace.mode} apiBaseUrl={workspace.apiBaseUrl} />
          ) : null}
        </div>
      </main>
    </div>
  );
}

export default App;
