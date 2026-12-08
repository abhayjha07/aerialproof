import {
  Activity,
  Cpu,
  Download,
  FileSearch,
  GitBranch,
  Play,
  ShieldAlert,
  ShieldCheck,
  TableProperties,
} from 'lucide-react';
import { useRef, useState } from 'react';
import type { WorkbenchMode } from '../lib/dataClient';
import type { MissionSummary } from '../types/aerialproof';

export type WorkbenchTabId =
  | 'triage'
  | 'forensics'
  | 'provenance'
  | 'dataset'
  | 'model'
  | 'benchmark';

interface TabDef {
  id: WorkbenchTabId;
  label: string;
  icon: typeof ShieldCheck;
}

export const WORKBENCH_TABS: TabDef[] = [
  { id: 'triage', label: 'Mission Triage & Confidence Map', icon: ShieldCheck },
  { id: 'forensics', label: 'Image Forensics Inspector', icon: FileSearch },
  { id: 'provenance', label: 'Provenance DAG & Tamper Lab', icon: GitBranch },
  { id: 'dataset', label: 'Dataset OOD & Shift Lab', icon: Activity },
  { id: 'model', label: 'ONNX Model Audit', icon: Cpu },
  { id: 'benchmark', label: '8-Attack Benchmark & Policy', icon: TableProperties },
];

export function WorkbenchHeader({
  mode,
  policyVersion,
  policyDigest,
  auditNotice,
  missions,
  currentMissionId,
  bundleDownloadUrl,
  activeTab,
  onSelectTab,
  onSelectMission,
  onRunPresetMission,
  busyAction,
}: {
  mode: WorkbenchMode;
  policyVersion: string;
  policyDigest: string;
  auditNotice: string;
  missions: MissionSummary[];
  currentMissionId: string;
  bundleDownloadUrl: string;
  activeTab: WorkbenchTabId;
  onSelectTab: (tab: WorkbenchTabId) => void;
  onSelectMission: (missionId: string) => void;
  onRunPresetMission: (preset: 'clean' | 'multi' | 'model_swap') => void;
  busyAction: string | null;
}) {
  const [presetChoice, setPresetChoice] = useState<'clean' | 'multi' | 'model_swap'>('multi');
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleTabKeyDown = (idx: number, key: string) => {
    let next = idx;
    if (key === 'ArrowRight') {
      next = (idx + 1) % WORKBENCH_TABS.length;
    } else if (key === 'ArrowLeft') {
      next = (idx - 1 + WORKBENCH_TABS.length) % WORKBENCH_TABS.length;
    } else if (key === 'Home') {
      next = 0;
    } else if (key === 'End') {
      next = WORKBENCH_TABS.length - 1;
    } else {
      return;
    }
    const targetTab = WORKBENCH_TABS[next];
    if (targetTab) {
      onSelectTab(targetTab.id);
      tabRefs.current[next]?.focus();
    }
  };

  return (
    <header className="sticky top-0 z-30 border-b border-slate-800/90 bg-[#0B0F17]/95 backdrop-blur">
      <div className="mx-auto max-w-[1600px] px-4 pt-3 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-2.5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-sky-500/40 bg-sky-500/10 text-sky-300">
              <ShieldAlert className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="text-base font-semibold tracking-tight text-slate-100">
                  AerialProof
                </h1>
                {mode === 'LIVE ENGINE' ? (
                  <span
                    className="inline-flex items-center gap-1.5 rounded border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-emerald-300"
                    title="Connected to live local FastAPI + Python engine backend"
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
                    LIVE ENGINE
                  </span>
                ) : (
                  <span
                    className="inline-flex items-center gap-1.5 rounded border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-sky-300"
                    title="Local FastAPI backend unreachable; running from signed static demo snapshot + WebCrypto verification"
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-sky-400" aria-hidden="true" />
                    STATIC DEMO
                  </span>
                )}
                <span className="rounded border border-slate-800 bg-[#111827] px-2 py-0.5 font-mono-tech text-[11px] text-slate-300">
                  policy v{policyVersion} · {policyDigest.slice(0, 10)}…
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-400">
                Software Audit Workbench — Audit statuses are analytical evidence checks, not
                operational intelligence certifications.
                <span className="hidden xl:inline text-slate-500"> ({auditNotice})</span>
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label htmlFor="mission-select" className="visually-hidden">
              Select Mission
            </label>
            <select
              id="mission-select"
              value={currentMissionId}
              onChange={(e) => onSelectMission(e.target.value)}
              className="h-8 rounded border border-slate-700/80 bg-[#111827] px-2.5 font-mono-tech text-xs text-slate-100"
            >
              {missions.map((m) => (
                <option key={m.mission_id} value={m.mission_id}>
                  {m.mission_id} ({m.mission_name} · {m.total_samples} smp)
                </option>
              ))}
            </select>

            {mode === 'LIVE ENGINE' ? (
              <div className="flex items-center gap-1.5">
                <label htmlFor="preset-select" className="visually-hidden">
                  Mission scenario preset
                </label>
                <select
                  id="preset-select"
                  value={presetChoice}
                  onChange={(e) =>
                    setPresetChoice(e.target.value as 'clean' | 'multi' | 'model_swap')
                  }
                  className="h-8 rounded border border-slate-700/80 bg-[#111827] px-2 font-mono-tech text-xs text-slate-200"
                >
                  <option value="multi">6 Evidence Attacks</option>
                  <option value="clean">Clean Baseline</option>
                  <option value="model_swap">Silent Model Swap</option>
                </select>
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => onRunPresetMission(presetChoice)}
                  className="inline-flex h-8 items-center gap-1.5 rounded border border-sky-500/50 bg-sky-500/15 px-2.5 font-mono-tech text-xs font-medium text-sky-200 hover:bg-sky-500/25 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  {busyAction === 'run-mission' ? 'Running…' : 'Run Live'}
                </button>
              </div>
            ) : null}

            <a
              href={bundleDownloadUrl}
              download={`${currentMissionId}.aproof`}
              className="inline-flex h-8 items-center gap-1.5 rounded border border-slate-700 bg-[#161F2E] px-3 font-mono-tech text-xs font-medium text-slate-100 hover:border-sky-500/50 hover:text-sky-200"
            >
              <Download className="h-3.5 w-3.5 text-sky-400" />
              Download .aproof
            </a>
          </div>
        </div>

        <nav aria-label="Forensic Workbench Views">
          <div
            role="tablist"
            aria-label="Workbench Sections"
            className="flex gap-1 overflow-x-auto border-t border-slate-800/80 pt-1"
          >
            {WORKBENCH_TABS.map((tab, idx) => {
              const Icon = tab.icon;
              const selected = activeTab === tab.id;
              return (
                <button
                  key={tab.id}
                  ref={(el) => {
                    tabRefs.current[idx] = el;
                  }}
                  id={`tab-${tab.id}`}
                  role="tab"
                  type="button"
                  aria-selected={selected}
                  tabIndex={selected ? 0 : -1}
                  onClick={() => onSelectTab(tab.id)}
                  onKeyDown={(e) => handleTabKeyDown(idx, e.key)}
                  className={`flex flex-none items-center gap-1.5 px-3 py-2 text-xs font-medium transition-colors whitespace-nowrap ${
                    selected
                      ? 'text-sky-300'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{tab.label}</span>
                </button>
              );
            })}
          </div>
        </nav>
      </div>
    </header>
  );
}
