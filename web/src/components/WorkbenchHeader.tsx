import {
  Activity,
  Cpu,
  Download,
  FileSearch,
  GitBranch,
  Home,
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
  | 'benchmark'
  | 'live-inspect';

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
  { id: 'benchmark', label: 'Benchmark & Policy', icon: TableProperties },
  { id: 'live-inspect', label: 'Live Inspect', icon: FileSearch },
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
  onOpenHero,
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
  onOpenHero: () => void;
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
    <header className="ws-telemetry-grid sticky top-0 z-30 border-b border-[rgba(19,200,232,0.16)] bg-[#05090E]/96 backdrop-blur">
      <div className="mx-auto max-w-[1600px] px-4 pt-3 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3 pb-2.5">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={onOpenHero}
              title="Return to AerialProof Mission Briefing Hero"
              aria-label="Return to Mission Briefing Hero"
              className="flex h-9 w-9 items-center justify-center rounded border border-[rgba(19,200,232,0.28)] bg-[#0A1119] text-[#13C8E8] transition-colors hover:border-[#13C8E8] hover:bg-[#0E1722]"
            >
              <ShieldAlert className="h-4.5 w-4.5" />
            </button>
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h1 className="font-display text-base font-bold tracking-tight text-[#DCEAF2]">
                  AerialProof
                </h1>
                {mode === 'LIVE ENGINE' ? (
                  <span
                    className="inline-flex items-center gap-1.5 rounded border border-[#18C29C]/45 bg-[#18C29C]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#18C29C]"
                    title="Connected to live local FastAPI + Python engine backend"
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-[#18C29C]" aria-hidden="true" />
                    LIVE ENGINE
                  </span>
                ) : (
                  <span
                    className="inline-flex items-center gap-1.5 rounded border border-[#13C8E8]/40 bg-[#13C8E8]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#13C8E8]"
                    title="Local FastAPI backend unreachable; running from signed static demo snapshot + WebCrypto verification"
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-[#13C8E8]" aria-hidden="true" />
                    STATIC DEMO
                  </span>
                )}
                <span className="rounded border border-[rgba(220,234,242,0.08)] bg-[#0A1119] px-2 py-0.5 font-mono-tech text-[11px] text-[#8194A5]">
                  policy v{policyVersion} · {policyDigest.slice(0, 10)}…
                </span>
              </div>
              <p className="mt-0.5 text-xs text-[#8194A5]">
                Software Audit Workbench — Audit statuses are analytical evidence checks, not
                operational intelligence certifications.
                <span className="hidden xl:inline text-[#8194A5]/75"> ({auditNotice})</span>
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={onOpenHero}
              className="inline-flex h-8 items-center gap-1.5 rounded border border-[rgba(220,234,242,0.1)] bg-[#0A1119] px-2.5 font-mono-tech text-xs text-[#8194A5] transition-colors hover:border-[#13C8E8]/45 hover:text-[#DCEAF2]"
            >
              <Home className="h-3.5 w-3.5 text-[#087F9B]" aria-hidden="true" />
              Overview
            </button>

            <label htmlFor="mission-select" className="visually-hidden">
              Select Mission
            </label>
            <select
              id="mission-select"
              value={currentMissionId}
              onChange={(e) => onSelectMission(e.target.value)}
              className="h-8 rounded border border-[rgba(220,234,242,0.1)] bg-[#0A1119] px-2.5 font-mono-tech text-xs text-[#DCEAF2]"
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
                  className="h-8 rounded border border-[rgba(220,234,242,0.1)] bg-[#0A1119] px-2 font-mono-tech text-xs text-[#DCEAF2]"
                >
                  <option value="multi">6 Evidence Attacks</option>
                  <option value="clean">Clean Baseline</option>
                  <option value="model_swap">Silent Model Swap</option>
                </select>
                <button
                  type="button"
                  disabled={busyAction !== null}
                  onClick={() => onRunPresetMission(presetChoice)}
                  className="inline-flex h-8 items-center gap-1.5 rounded border border-[#13C8E8]/50 bg-[#13C8E8]/15 px-2.5 font-mono-tech text-xs font-medium text-[#DCEAF2] hover:bg-[#13C8E8]/25 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5 text-[#13C8E8]" />
                  {busyAction === 'run-mission' ? 'Running…' : 'Run Live'}
                </button>
              </div>
            ) : null}

            <a
              href={bundleDownloadUrl}
              download={`${currentMissionId}.aproof`}
              className="inline-flex h-8 items-center gap-1.5 rounded border border-[rgba(19,200,232,0.22)] bg-[#0E1722] px-3 font-mono-tech text-xs font-medium text-[#DCEAF2] hover:border-[#13C8E8]"
            >
              <Download className="h-3.5 w-3.5 text-[#13C8E8]" />
              Download .aproof
            </a>
          </div>
        </div>

        <nav aria-label="Forensic Workbench Views">
          <div
            role="tablist"
            aria-label="Workbench Sections"
            className="flex gap-1 overflow-x-auto border-t border-[rgba(220,234,242,0.08)] pt-1"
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
                  className={`flex flex-none items-center gap-1.5 px-3 py-2 text-xs font-medium whitespace-nowrap transition-colors ${
                    selected
                      ? 'text-[#13C8E8]'
                      : 'text-[#8194A5] hover:text-[#DCEAF2]'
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
