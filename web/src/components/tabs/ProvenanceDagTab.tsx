import {
  Background,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import {
  AlertOctagon,
  GitBranch,
  RotateCcw,
  ShieldCheck,
  Zap,
} from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import {
  verifyProvenanceChainLocally,
  type ClientVerificationReport,
} from '../../lib/cryptoVerify';
import {
  executeTamperSimulation,
  type ActiveWorkspaceData,
  type UnifiedTamperOutcome,
} from '../../lib/dataClient';
import type { DAGResponse, ProvenanceNode, TamperType } from '../../types/aerialproof';
import { TruncatedHash } from '../StatusBadges';

interface DagFlowNodeData extends Record<string, unknown> {
  node: ProvenanceNode;
  visualState: 'verified' | 'tampered' | 'downstream';
  selected: boolean;
}

const NODE_TYPE_COLUMN: Record<ProvenanceNode['node_type'], number> = {
  RawArtifact: 0,
  ModelRegistration: 0,
  ForensicAudit: 1,
  ModelAudit: 1,
  PreprocessTransform: 2,
  InferenceRecord: 3,
  HumanReview: 4,
  FinalReport: 5,
};

function ProvenanceNodeCard({ data }: NodeProps<Node<DagFlowNodeData>>) {
  const { node, visualState, selected } = data;
  const borderCls =
    visualState === 'tampered'
      ? 'dag-node-tampered border-red-500 bg-red-950/50 text-red-100'
      : visualState === 'downstream'
        ? 'border-dashed border-amber-500 bg-amber-950/30 text-amber-100'
        : selected
          ? 'border-sky-400 bg-[#161F2E] text-slate-100'
          : 'border-emerald-500/45 bg-[#111827] text-slate-200';

  const statusTag =
    visualState === 'tampered'
      ? { text: 'TAMPERED', cls: 'bg-red-500/20 text-red-300 border-red-500/40' }
      : visualState === 'downstream'
        ? { text: 'TAINTED', cls: 'bg-amber-500/20 text-amber-300 border-amber-500/40' }
        : { text: 'SIGNED', cls: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/35' };

  return (
    <div className={`w-52 rounded-lg border px-2.5 py-2 shadow-sm transition-colors ${borderCls}`}>
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !bg-slate-400" />
      <div className="flex items-center justify-between gap-1">
        <span className="truncate font-mono-tech text-[11px] font-semibold">
          {node.node_type}
        </span>
        <span
          className={`rounded border px-1 py-0.5 font-mono-tech text-[9px] font-semibold ${statusTag.cls}`}
        >
          {statusTag.text}
        </span>
      </div>
      <div className="mt-1 truncate font-mono-tech text-[10px] text-slate-400">
        {node.actor_id} · {node.node_hash.slice(0, 10)}…
      </div>
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !bg-sky-400" />
    </div>
  );
}

const NODE_TYPES = { provenanceNode: ProvenanceNodeCard };

export function ProvenanceDagTab({
  workspace,
}: {
  workspace: ActiveWorkspaceData;
}) {
  const [activeDag, setActiveDag] = useState<DAGResponse>(workspace.dag);
  const [clientReport, setClientReport] = useState<ClientVerificationReport | null>(null);
  const [tamperOutcome, setTamperOutcome] = useState<UnifiedTamperOutcome | null>(null);
  const [selectedNodeHash, setSelectedNodeHash] = useState<string>(
    () => workspace.dag.nodes[workspace.dag.nodes.length - 1]?.node_hash ?? '',
  );
  const [viewScope, setViewScope] = useState<'spine' | 'all'>('spine');
  const [running, setRunning] = useState<boolean>(false);

  // Sync cleanly when the active mission switches
  useEffect(() => {
    setActiveDag(workspace.dag);
    setTamperOutcome(null);
    setSelectedNodeHash(workspace.dag.nodes[workspace.dag.nodes.length - 1]?.node_hash ?? '');
    let cancelled = false;
    void verifyProvenanceChainLocally(workspace.dag, workspace.dag.public_key_pem).then((res) => {
      if (!cancelled) {
        setClientReport(res);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [workspace.currentMissionId, workspace.dag]);

  const handleVerifyLocally = async () => {
    setRunning(true);
    try {
      const report = await verifyProvenanceChainLocally(activeDag, activeDag.public_key_pem);
      setClientReport(report);
    } finally {
      setRunning(false);
    }
  };

  const handleTamper = async (tamperType: TamperType) => {
    setRunning(true);
    try {
      const outcome = await executeTamperSimulation(workspace, tamperType);
      setTamperOutcome(outcome);
      setActiveDag(outcome.activeDag);
      setClientReport(outcome.clientReport);
      if (outcome.targetNodeHash) {
        setSelectedNodeHash(outcome.targetNodeHash);
      }
    } finally {
      setRunning(false);
    }
  };

  const handleReset = async () => {
    setRunning(true);
    try {
      setTamperOutcome(null);
      setActiveDag(workspace.dag);
      const report = await verifyProvenanceChainLocally(workspace.dag, workspace.dag.public_key_pem);
      setClientReport(report);
    } finally {
      setRunning(false);
    }
  };

  // Compute React Flow nodes + edges with deterministic left-to-right stage layout
  const { flowNodes, flowEdges } = useMemo(() => {
    const failedSet = new Set(clientReport?.failed_node_hashes ?? []);
    const downstreamSet = new Set(clientReport?.downstream_affected_hashes ?? []);

    // In spine mode, show Model chain + HumanReview/FinalReport + first 3 sample chains + any tampered node chains
    let visibleNodes = activeDag.nodes;
    if (viewScope === 'spine' && activeDag.nodes.length > 30) {
      const include = new Set<string>();
      const coreTypes = new Set(['ModelRegistration', 'ModelAudit', 'HumanReview', 'FinalReport']);
      let sampleRawCount = 0;
      const traceDown = new Map<string, string[]>();
      const traceUp = new Map<string, string[]>();
      for (const n of activeDag.nodes) {
        traceUp.set(n.node_hash, n.parent_hashes);
        for (const p of n.parent_hashes) {
          const arr = traceDown.get(p) ?? [];
          arr.push(n.node_hash);
          traceDown.set(p, arr);
        }
      }

      const addLineage = (startHash: string) => {
        const upStack = [startHash];
        while (upStack.length > 0) {
          const h = upStack.pop();
          if (!h || include.has(h)) continue;
          include.add(h);
          for (const p of traceUp.get(h) ?? []) upStack.push(p);
        }
      };

      for (const n of activeDag.nodes) {
        if (coreTypes.has(n.node_type)) {
          include.add(n.node_hash);
        } else if (n.node_type === 'RawArtifact' && sampleRawCount < 3) {
          sampleRawCount += 1;
          const downStack = [n.node_hash];
          while (downStack.length > 0) {
            const h = downStack.pop();
            if (!h || include.has(h)) continue;
            include.add(h);
            for (const c of traceDown.get(h) ?? []) downStack.push(c);
          }
        }
        if (failedSet.has(n.node_hash) || downstreamSet.has(n.node_hash) || n.node_hash === selectedNodeHash) {
          addLineage(n.node_hash);
        }
      }
      visibleNodes = activeDag.nodes.filter((n) => include.has(n.node_hash));
    }

    const colBuckets = new Map<number, ProvenanceNode[]>();
    for (const n of visibleNodes) {
      const col = NODE_TYPE_COLUMN[n.node_type] ?? 2;
      const bucket = colBuckets.get(col) ?? [];
      bucket.push(n);
      colBuckets.set(col, bucket);
    }

    const rfNodes: Node<DagFlowNodeData>[] = [];
    for (const [col, bucket] of colBuckets.entries()) {
      bucket.forEach((node, rowIdx) => {
        const visualState: DagFlowNodeData['visualState'] = failedSet.has(node.node_hash)
          ? 'tampered'
          : downstreamSet.has(node.node_hash)
            ? 'downstream'
            : 'verified';
        rfNodes.push({
          id: node.node_hash,
          type: 'provenanceNode',
          position: { x: col * 265, y: rowIdx * 92 },
          data: {
            node,
            visualState,
            selected: node.node_hash === selectedNodeHash,
          },
        });
      });
    }

    const visibleSet = new Set(visibleNodes.map((n) => n.node_hash));
    const rfEdges: Edge[] = activeDag.edges
      .filter((e) => visibleSet.has(e.source) && visibleSet.has(e.target))
      .map((e, idx) => {
        const isCompromised = failedSet.has(e.source) || failedSet.has(e.target);
        const isTainted = downstreamSet.has(e.target);
        return {
          id: `e-${e.source}-${e.target}-${idx}`,
          source: e.source,
          target: e.target,
          animated: isCompromised || isTainted,
          style: {
            stroke: isCompromised ? '#ef4444' : isTainted ? '#f59e0b' : '#334155',
            strokeWidth: isCompromised ? 2.2 : 1.3,
          },
        };
      });

    return { flowNodes: rfNodes, flowEdges: rfEdges };
  }, [activeDag, clientReport, selectedNodeHash, viewScope]);

  const selectedNode = useMemo(
    () => activeDag.nodes.find((n) => n.node_hash === selectedNodeHash) ?? activeDag.nodes[0],
    [activeDag.nodes, selectedNodeHash],
  );

  const selectedNodeIdx = useMemo(
    () => activeDag.nodes.findIndex((n) => n.node_hash === selectedNode?.node_hash),
    [activeDag.nodes, selectedNode],
  );
  const selectedProof = selectedNodeIdx >= 0 ? activeDag.merkle_proofs?.[selectedNodeIdx] : undefined;

  return (
    <div className="space-y-4">
      {/* Control & Tamper Simulation Bar */}
      <section className="rounded-xl border border-slate-800/90 bg-[#111827] p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={running}
              onClick={() => void handleVerifyLocally()}
              className="inline-flex h-8 items-center gap-1.5 rounded border border-emerald-500/50 bg-emerald-500/15 px-3 font-mono-tech text-xs font-medium text-emerald-200 hover:bg-emerald-500/25 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Verify Chain Locally (WebCrypto + Ed25519)
            </button>

            <span className="mx-1 hidden h-5 w-px bg-slate-800 sm:inline-block" aria-hidden="true" />

            <span className="font-mono-tech text-[11px] uppercase text-slate-400">
              Tamper Simulator:
            </span>
            {(
              [
                { id: 'flip_raw_byte', label: 'Flip Raw Byte' },
                { id: 'mutate_confidence', label: 'Mutate Confidence' },
                { id: 'swap_model_hash', label: 'Swap Model Hash' },
                { id: 'alter_timestamp', label: 'Alter Timestamp' },
              ] as const
            ).map((btn) => (
              <button
                key={btn.id}
                type="button"
                disabled={running}
                onClick={() => void handleTamper(btn.id)}
                className="inline-flex h-8 items-center gap-1 rounded border border-red-500/35 bg-red-500/10 px-2.5 font-mono-tech text-xs text-red-200 hover:border-red-400 hover:bg-red-500/20 disabled:opacity-50"
              >
                <Zap className="h-3 w-3" /> {btn.label}
              </button>
            ))}

            <button
              type="button"
              disabled={running || tamperOutcome === null}
              onClick={() => void handleReset()}
              className="inline-flex h-8 items-center gap-1 rounded border border-slate-700 bg-[#0B0F17] px-2.5 font-mono-tech text-xs text-slate-300 hover:border-sky-500/50 disabled:opacity-40"
            >
              <RotateCcw className="h-3 w-3" /> Reset to Intact
            </button>
          </div>

          <div className="inline-flex rounded-lg border border-slate-800 bg-[#0B0F17] p-0.5">
            <button
              type="button"
              onClick={() => setViewScope('spine')}
              aria-pressed={viewScope === 'spine'}
              className={`rounded-md px-2.5 py-1 font-mono-tech text-[11px] ${
                viewScope === 'spine' ? 'bg-sky-500/20 text-sky-200' : 'text-slate-400'
              }`}
            >
              Focused Spine
            </button>
            <button
              type="button"
              onClick={() => setViewScope('all')}
              aria-pressed={viewScope === 'all'}
              className={`rounded-md px-2.5 py-1 font-mono-tech text-[11px] ${
                viewScope === 'all' ? 'bg-sky-500/20 text-sky-200' : 'text-slate-400'
              }`}
            >
              All {activeDag.nodes.length} Nodes
            </button>
          </div>
        </div>

        {/* Live Verification Strip */}
        {clientReport ? (
          <div className="mt-3 grid grid-cols-2 gap-2.5 border-t border-slate-800 pt-3 font-mono-tech text-xs sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded border border-slate-800 bg-[#0B0F17] px-2.5 py-1.5">
              <div className="text-[10px] text-slate-400">Local Chain Status</div>
              <div
                className={`font-semibold ${
                  clientReport.verified ? 'text-emerald-300' : 'text-red-300'
                }`}
              >
                {clientReport.status} ({clientReport.duration_ms} ms)
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-[#0B0F17] px-2.5 py-1.5">
              <div className="text-[10px] text-slate-400">JCS SHA-256 Hashes</div>
              <div className="text-slate-100">
                {clientReport.hashes_verified} / {clientReport.node_count}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-[#0B0F17] px-2.5 py-1.5">
              <div className="text-[10px] text-slate-400">Ed25519 Signatures</div>
              <div className="text-slate-100">
                {clientReport.signatures_verified} / {clientReport.node_count}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-[#0B0F17] px-2.5 py-1.5">
              <div className="text-[10px] text-slate-400">RFC 6962 Merkle Proofs</div>
              <div className="text-slate-100">
                {clientReport.merkle_proofs_verified} / {clientReport.merkle_proofs_total}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-[#0B0F17] px-2.5 py-1.5">
              <div className="text-[10px] text-slate-400">DAG Acyclicity</div>
              <div className={clientReport.dag_acyclic ? 'text-emerald-300' : 'text-red-300'}>
                {clientReport.dag_acyclic ? 'ACYCLIC' : 'CYCLE DETECTED'}
              </div>
            </div>
            <div className="rounded border border-slate-800 bg-[#0B0F17] px-2.5 py-1.5">
              <div className="text-[10px] text-slate-400">Merkle Root</div>
              <div className="truncate text-sky-300" title={clientReport.merkle_root ?? ''}>
                {clientReport.merkle_root?.slice(0, 14) ?? '—'}…
              </div>
            </div>
          </div>
        ) : null}

        {/* Forensic Diff Banner on Tamper */}
        {clientReport && !clientReport.verified ? (
          <div
            role="alert"
            className="mt-3 rounded-lg border border-red-500/50 bg-red-500/10 p-3 font-mono-tech text-xs text-red-100"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 font-semibold text-red-300">
                <AlertOctagon className="h-4 w-4" />
                CRYPTOGRAPHIC INTEGRITY BREACH DETECTED ({clientReport.failures.length} failure(s),{' '}
                {clientReport.downstream_affected_hashes.length} downstream tainted node(s))
              </span>
              {tamperOutcome?.serverReportSummary ? (
                <span className="rounded border border-red-500/40 bg-[#0B0F17] px-2 py-0.5 text-[11px] text-red-200">
                  Server `.aproof` clone: {tamperOutcome.serverReportSummary.beforeStatus} →{' '}
                  {tamperOutcome.serverReportSummary.afterStatus}
                </span>
              ) : null}
            </div>
            {tamperOutcome ? (
              <p className="mt-1 text-[11px] text-red-200">{tamperOutcome.description}</p>
            ) : null}
            <ul className="mt-2 space-y-1.5">
              {clientReport.failures.map((err, idx) => (
                <li
                  key={idx}
                  className="rounded border border-red-500/30 bg-[#0B0F17]/90 px-2.5 py-1.5 text-[11px]"
                >
                  <div>
                    <span className="font-semibold text-red-300">[{err.layer.toUpperCase()}]</span>{' '}
                    {err.reason}
                    {err.proof_index !== null ? ` · proof_index=${err.proof_index}` : ''}
                    {err.node_hash ? ` · node=${err.node_hash.slice(0, 16)}…` : ''}
                  </div>
                  {err.expected_hash || err.actual_hash ? (
                    <div className="mt-0.5 text-[10px] text-slate-300">
                      Expected: <code className="text-emerald-300">{err.expected_hash ?? '—'}</code>{' '}
                      | Recomputed: <code className="text-red-300">{err.actual_hash ?? '—'}</code>
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      {/* Main Canvas + Inspector Split */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section
          aria-label="Provenance Lineage Graph"
          className="h-[580px] overflow-hidden rounded-xl border border-slate-800/90 bg-[#0B0F17] lg:col-span-8"
        >
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            nodeTypes={NODE_TYPES}
            fitView
            onNodeClick={(_, node) => setSelectedNodeHash(node.id)}
            proOptions={{ hideAttribution: true }}
          >
            <Background color="#1e293b" gap={18} />
            <Controls />
            <MiniMap
              nodeColor={(n) => {
                const state = (n.data as DagFlowNodeData | undefined)?.visualState;
                if (state === 'tampered') return '#ef4444';
                if (state === 'downstream') return '#f59e0b';
                return '#10b981';
              }}
            />
          </ReactFlow>
        </section>

        {/* Node Inspector Drawer */}
        <aside
          aria-label="Provenance Node Inspector"
          className="h-[580px] overflow-y-auto rounded-xl border border-slate-800/90 bg-[#111827] p-4 lg:col-span-4"
        >
          <div className="flex items-center justify-between border-b border-slate-800 pb-2.5">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-100">
              <GitBranch className="h-4 w-4 text-sky-400" />
              Node Inspector
            </h2>
            {selectedNode ? (
              <span className="rounded border border-slate-700 bg-[#0B0F17] px-2 py-0.5 font-mono-tech text-[11px] text-sky-300">
                {selectedNode.node_type}
              </span>
            ) : null}
          </div>

          {selectedNode ? (
            <div className="mt-3 space-y-3 font-mono-tech text-xs">
              <div>
                <div className="text-[10px] uppercase text-slate-400">node_hash (JCS SHA-256)</div>
                <div className="mt-0.5">
                  <TruncatedHash value={selectedNode.node_hash} chars={18} label="node_hash" />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="text-[10px] uppercase text-slate-400">actor_id</div>
                  <div className="text-slate-200">{selectedNode.actor_id}</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-slate-400">timestamp_utc</div>
                  <div className="truncate text-slate-200" title={selectedNode.timestamp_utc}>
                    {selectedNode.timestamp_utc}
                  </div>
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-slate-400">key_id (SPKI SHA-256)</div>
                <div className="mt-0.5">
                  <TruncatedHash value={selectedNode.key_id} chars={18} label="key_id" />
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-slate-400">Ed25519 Signature (128-hex)</div>
                <div className="mt-0.5">
                  <TruncatedHash value={selectedNode.signature} chars={18} label="signature" />
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-slate-400">
                  Parent Hashes ({selectedNode.parent_hashes.length})
                </div>
                {selectedNode.parent_hashes.length > 0 ? (
                  <ul className="mt-1 space-y-1">
                    {selectedNode.parent_hashes.map((ph) => (
                      <li key={ph}>
                        <button
                          type="button"
                          onClick={() => setSelectedNodeHash(ph)}
                          className="text-left text-[11px] text-sky-300 hover:underline"
                        >
                          ↳ {ph.slice(0, 20)}…
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-[11px] text-slate-500">Root DAG node (no parents)</div>
                )}
              </div>

              {selectedProof ? (
                <div className="rounded-lg border border-slate-800 bg-[#0B0F17] p-2.5">
                  <div className="text-[10px] font-semibold uppercase text-slate-300">
                    RFC 6962 Merkle Proof (leaf {selectedProof.leaf_index} / {selectedProof.tree_size})
                  </div>
                  <div className="mt-1 text-[10px] text-slate-400">
                    leaf_hash: {selectedProof.leaf_hash.slice(0, 18)}…
                  </div>
                  <ul className="mt-1.5 space-y-1 text-[10px]">
                    {selectedProof.steps.map((st, idx) => (
                      <li key={idx} className="text-slate-300">
                        #{idx + 1} [{st.is_left_sibling ? 'LEFT ' : 'RIGHT'}] {st.sibling_hash.slice(0, 20)}…
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <div>
                <div className="mb-1 text-[10px] uppercase text-slate-400">Canonical Payload</div>
                <pre className="max-h-56 overflow-auto rounded-lg border border-slate-800 bg-[#0B0F17] p-2.5 text-[11px] text-slate-200">
                  {JSON.stringify(selectedNode.payload, null, 2)}
                </pre>
              </div>
            </div>
          ) : null}
        </aside>
      </div>
    </div>
  );
}
