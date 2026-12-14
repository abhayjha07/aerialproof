import { Activity, Cpu, Download, FileSearch, GitBranch, Map, Play, ShieldCheck, TableProperties } from 'lucide-react';
import { useLayoutEffect, useRef, useState } from 'react';
import type { ActiveWorkspaceData, WorkspaceConnection } from '../lib/dataClient';

const WORKBENCH_TABS = [
  { id: 'triage', label: 'Mission triage', icon: Map },
  { id: 'forensics', label: 'Image forensics', icon: FileSearch },
  { id: 'provenance', label: 'Provenance', icon: GitBranch },
  { id: 'dataset', label: 'Dataset audit', icon: Activity },
  { id: 'model', label: 'Model audit', icon: Cpu },
  { id: 'benchmark', label: 'Benchmark & policy', icon: TableProperties },
  { id: 'live-inspect', label: 'File inspection', icon: ShieldCheck },
] as const;

export type WorkbenchTabId = (typeof WORKBENCH_TABS)[number]['id'];
type MissionPreset = 'clean' | 'multi' | 'model_swap';

const control = 'min-h-10 rounded-md border border-white/15 bg-[#111923] px-3 text-sm text-[#DCEAF2] hover:border-[#13C8E8]/60';

export function WorkbenchHeader({
  workspace,
  connection,
  activeTab,
  titleOverride,
  onSelectTab,
  onSelectMission,
  onRunPresetMission,
  onOpenHero,
  busyAction,
}: {
  workspace: ActiveWorkspaceData | null;
  connection: WorkspaceConnection | null;
  activeTab: WorkbenchTabId;
  titleOverride?: string;
  onSelectTab: (tab: WorkbenchTabId) => void;
  onSelectMission: (missionId: string) => void;
  onRunPresetMission: (preset: MissionPreset) => void;
  onOpenHero: () => void;
  busyAction: string | null;
}) {
  const [presetChoice, setPresetChoice] = useState<MissionPreset>('multi');
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);
  const tabListRef = useRef<HTMLDivElement>(null);
  const indicatorRef = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const list = tabListRef.current;
    const tab = tabRefs.current[WORKBENCH_TABS.findIndex(({ id }) => id === activeTab)];
    const indicator = indicatorRef.current;
    if (!list || !tab || !indicator) return;
    const positionIndicator = () => {
      const bounds = tab.getBoundingClientRect();
      if (bounds.width === 0) return;
      if(tab.offsetLeft < list.scrollLeft || tab.offsetLeft + tab.offsetWidth > list.clientWidth + list.scrollLeft) list.scrollLeft = Math.max(0,tab.offsetLeft - 20);
      indicator.style.transform = `translate(${tab.offsetLeft}px, ${tab.offsetTop}px)`;
      indicator.style.width = `${bounds.width}px`;
      indicator.style.height = `${bounds.height}px`;
      list.dataset.hasIndicator = 'true';
    };
    positionIndicator();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(positionIndicator);
    observer.observe(list);
    for (const item of tabRefs.current) if (item) observer.observe(item);
    return () => observer.disconnect();
  }, [activeTab]);
  const live = workspace?.mode === 'LIVE ENGINE';
  const missionView = activeTab !== 'live-inspect';
  const forensicsView = activeTab === 'forensics';
  const title = titleOverride ?? WORKBENCH_TABS.find((tab) => tab.id === activeTab)?.label;
  const missionActions = missionView && workspace ? (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      {live && (
        <>
          <select
            disabled={busyAction !== null} aria-label="Sample mission"
            value={workspace.currentMissionId}
            onChange={(event) => onSelectMission(event.target.value)}
            className={`${control} max-w-full sm:max-w-56`}
          >
            {workspace.missions.map((mission) => (
              <option key={mission.mission_id} value={mission.mission_id}>{mission.mission_name}</option>
            ))}
          </select>
          <div className="flex max-w-full flex-wrap gap-2">
            <select
              aria-label="Mission scenario preset"
              value={presetChoice}
              onChange={(event) => setPresetChoice(event.target.value as MissionPreset)}
              className={`${control} max-w-full`}
            >
              <option value="multi">Six evidence attacks</option>
              <option value="clean">Clean baseline</option>
              <option value="model_swap">Silent model swap</option>
            </select>
            <button
              type="button"
              disabled={busyAction !== null}
              onClick={() => onRunPresetMission(presetChoice)}
              className={`${control} inline-flex items-center gap-1.5 disabled:opacity-50`}
            >
              <Play className="h-4 w-4 text-[#13C8E8]" aria-hidden="true" />
              {busyAction === 'run-mission' ? 'Running…' : 'Run scenario'}
            </button>
          </div>
        </>
      )}
      <a
        href={workspace.bundleDownloadUrl}
        download={`${workspace.currentMissionId}.aproof`}
        className={`${control} inline-flex items-center gap-2`}
      >
        <Download className="h-4 w-4 text-[#13C8E8]" aria-hidden="true" />
        Download bundle
      </a>
    </div>
  ) : null;

  return (
    <>
      <header className="border-b border-white/10 bg-[#0B1016]">
        <div className="mx-auto max-w-[1600px] px-4 sm:px-6">
          <div className="flex flex-wrap items-center justify-between gap-3 py-3">
            <button
              type="button"
              onClick={onOpenHero}
              aria-label="AerialProof home"
              className="font-display inline-flex min-h-10 items-center gap-2 text-lg font-bold hover:text-[#13C8E8]"
            >
              <img src="./mark.svg" width="25" height="25" alt="" />
              AerialProof
            </button>
            <button className={control} onClick={()=>window.dispatchEvent(new Event('open-lab'))}>Model Lab ↗</button><WorkspaceStatusBadge connection={connection} />
          </div>

          <nav aria-label="Evidence workspace">
            <div ref={tabListRef} role="tablist" aria-label="Workbench sections" className="workspace-tabs relative flex flex-wrap gap-1 pb-2">
              <span ref={indicatorRef} aria-hidden="true" className="workspace-tab-indicator" />
              {WORKBENCH_TABS.map(({ id, label, icon: Icon }, idx) => {
                const selected = activeTab === id;
                return (
                  <button
                    key={id}
                    ref={(el) => { tabRefs.current[idx] = el; }}
                    id={`tab-${id}`}
                    role="tab"
                    type="button"
                    aria-selected={selected}
                    aria-controls={selected ? `panel-${id}` : undefined}
                    tabIndex={selected ? 0 : -1}
                    onClick={(event) => {
                      event.currentTarget.focus();
                      onSelectTab(id);
                    }}
                    onKeyDown={(event) => {
                      const last = WORKBENCH_TABS.length - 1;
                      const next = {
                        ArrowLeft: (idx + last) % WORKBENCH_TABS.length,
                        ArrowRight: (idx + 1) % WORKBENCH_TABS.length,
                        Home: 0,
                        End: last,
                      }[event.key];
                      if (next === undefined) return;
                      event.preventDefault();
                      onSelectTab(WORKBENCH_TABS[next]!.id);
                      tabRefs.current[next]?.focus();
                    }}
                    className="workspace-tab flex min-h-10 items-center gap-1.5 rounded-full px-2.5 text-xs font-semibold sm:px-3 sm:text-sm"
                  >
                    <Icon className="hidden h-4 w-4 sm:inline-block" aria-hidden="true" />
                    {label}
                  </button>
                );
              })}
            </div>
          </nav>
        </div>
      </header>
      <div role="region" aria-labelledby="workspace-title" className="mx-auto max-w-[1600px] px-4 sm:px-6">
        <div className={`flex flex-wrap items-end justify-between border-b border-white/10 ${forensicsView ? 'gap-2 py-2.5' : 'gap-4 py-5 sm:py-6'}`}>
          <div className="min-w-0">
            {missionView && workspace && (
              <p className="mb-1 text-sm text-[#A9B8C5]">Sample mission{!forensicsView && <> <span aria-hidden="true">·</span> Simulated telemetry</>}</p>
            )}
            <h1 id="workspace-title" tabIndex={-1} className={`font-display font-bold ${forensicsView ? 'text-xl sm:text-2xl' : 'text-2xl sm:text-3xl'}`}>{title}</h1>
          </div>
          {missionActions && (forensicsView ? (
            <details className="min-w-0 max-w-full">
              <summary className="w-fit cursor-pointer rounded-md px-2 py-2 text-sm text-[#A9B8C5] hover:bg-white/5">Mission actions</summary>
              <div className="mt-2">{missionActions}</div>
            </details>
          ) : missionActions)}
        </div>
      </div>
    </>
  );
}

function WorkspaceStatusBadge({ connection }: { connection: WorkspaceConnection | null }) {
  if (!connection) {
    return null;
  }

  const isConnected = connection.apiStatus === 'connected' || connection.mode === 'LIVE ENGINE';
  if (isConnected) {
    return (
      <div
        role="status"
        data-testid="workspace-status"
        className="inline-flex items-center gap-2 text-xs text-[#A9B8C5]"
      >
        <span className="h-2 w-2 rounded-full bg-[#18C29C]" aria-hidden="true" />
        <span className="font-medium text-[#DCEAF2]">API connected</span>
        {connection.apiBaseUrl ? (
          <span className="hidden min-w-0 break-all font-mono-tech text-[#8194A5] sm:inline">
            {connection.apiBaseUrl}
          </span>
        ) : null}
      </div>
    );
  }

  if (connection.apiStatus === 'fallback') {
    return (
      <div
        role="status"
        data-testid="workspace-status"
        className="flex flex-wrap items-center justify-end gap-x-2 gap-y-0.5 text-right text-xs"
      >
        <span className="inline-flex items-center gap-1.5 font-medium text-[#E6A74B]">
          <span className="h-2 w-2 rounded-full bg-[#E6A74B]" aria-hidden="true" />
          Static mode
        </span>
        <span className="min-w-0 text-[#A9B8C5] [overflow-wrap:anywhere]">
          {connection.apiFallbackNotice ?? 'Configured API is unreachable — showing the sample.'}
        </span>
      </div>
    );
  }

  return (
    <div
      role="status"
      data-testid="workspace-status"
      className="inline-flex items-center gap-2 text-xs text-[#A9B8C5]"
    >
      <span className="h-2 w-2 rounded-full bg-[#8194A5]/70" aria-hidden="true" />
      <span>Static mode</span>
    </div>
  );
}
