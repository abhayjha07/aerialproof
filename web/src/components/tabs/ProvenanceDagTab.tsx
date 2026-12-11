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
      ? 'dag-node-tampered border-[#E35D5B] bg-[#E35D5B]/10 text-[#DCEAF2]'
      : visualState === 'downstream'
        ? 'border-dashed border-[#E6A74B] bg-[#E6A74B]/10 text-[#DCEAF2]'
        : selected
          ? 'border-[#13C8E8] bg-[#0E1722] text-[#DCEAF2]'
          : 'border-[#18C29C]/45 bg-[#0A1119] text-[#DCEAF2]';

  const statusTag =
    visualState === 'tampered'
      ? { text: 'TAMPERED', cls: 'bg-[#E35D5B]/15 text-[#E35D5B] border-[#E35D5B]/45' }
      : visualState === 'downstream'
        ? { text: 'TAINTED', cls: 'bg-[#E6A74B]/15 text-[#E6A74B] border-[#E6A74B]/45' }
        : { text: 'SIGNED', cls: 'bg-[#18C29C]/12 text-[#18C29C] border-[#18C29C]/35' };

  return (
    <div className={`w-52 rounded-md border px-2.5 py-2 shadow-sm transition-colors ${borderCls}`}>
      <Handle type="target" position={Position.Left} className="!h-2 !w-2 !bg-[#8194A5]" />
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
      <div className="mt-1 truncate font-mono-tech text-[10px] text-[#8194A5]">
        {node.actor_id} · {node.node_hash.slice(0, 10)}…
      </div>
      <Handle type="source" position={Position.Right} className="!h-2 !w-2 !bg-[#13C8E8]" />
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

  const { flowNodes, flowEdges } = useMemo(() => {
    const failedSet = new Set(clientReport?.failed_node_hashes ?? []);
    const downstreamSet = new Set(clientReport?.downstream_affected_hashes ?? []);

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
        } else if (n.node_type === 'RawArtifact' && n.actor_id !== 'mission-ingest' && sampleRawCount < 3) {
          sampleRawCount += 1;
          const downStack = [n.node_hash];
          while (downStack.length > 0) {
            const h = downStack.pop();
            if (!h || include.has(h)) continue;
            include.add(h);
            for (const c of traceDown.get(h) ?? []) downStack.push(c);
          }
          for (const parent of n.parent_hashes) addLineage(parent);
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
            stroke: isCompromised ? '#E35D5B' : isTainted ? '#E6A74B' : '#087F9B',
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
      <section className="ws-panel ws-corner-ticks rounded-lg p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={running}
              onClick={() => void handleVerifyLocally()}
              className="inline-flex h-8 items-center gap-1.5 rounded border border-[#18C29C]/50 bg-[#18C29C]/15 px-3 font-mono-tech text-xs font-medium text-[#DCEAF2] hover:bg-[#18C29C]/25 disabled:opacity-50"
            >
              <ShieldCheck className="h-3.5 w-3.5 text-[#18C29C]" />
              Verify Chain Locally (WebCrypto + Ed25519)
            </button>

            <span className="mx-1 hidden h-5 w-px bg-[rgba(220,234,242,0.1)] sm:inline-block" aria-hidden="true" />

            <span className="font-mono-tech text-[11px] uppercase text-[#8194A5]">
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
                className="inline-flex h-8 items-center gap-1 rounded border border-[#E35D5B]/40 bg-[#E35D5B]/10 px-2.5 font-mono-tech text-xs text-[#DCEAF2] hover:border-[#E35D5B] hover:bg-[#E35D5B]/20 disabled:opacity-50"
              >
                <Zap className="h-3 w-3 text-[#E35D5B]" /> {btn.label}
              </button>
            ))}

            <button
              type="button"
              disabled={running || tamperOutcome === null}
              onClick={() => void handleReset()}
              className="inline-flex h-8 items-center gap-1 rounded border border-[rgba(220,234,242,0.1)] bg-[#05090E] px-2.5 font-mono-tech text-xs text-[#8194A5] hover:border-[#13C8E8]/50 hover:text-[#DCEAF2] disabled:opacity-40"
            >
              <RotateCcw className="h-3 w-3" /> Reset to Intact
            </button>
          </div>

          <div className="inline-flex rounded-md border border-[rgba(220,234,242,0.08)] bg-[#05090E] p-0.5">
            <button
              type="button"
              onClick={() => setViewScope('spine')}
              aria-pressed={viewScope === 'spine'}
              className={`rounded px-2.5 py-1 font-mono-tech text-[11px] ${
                viewScope === 'spine' ? 'bg-[#13C8E8]/20 text-[#13C8E8]' : 'text-[#8194A5]'
              }`}
            >
              Focused Spine
            </button>
            <button
              type="button"
              onClick={() => setViewScope('all')}
              aria-pressed={viewScope === 'all'}
              className={`rounded px-2.5 py-1 font-mono-tech text-[11px] ${
                viewScope === 'all' ? 'bg-[#13C8E8]/20 text-[#13C8E8]' : 'text-[#8194A5]'
              }`}
            >
              All {activeDag.nodes.length} Nodes
            </button>
          </div>
        </div>

        {/* Live Verification Strip */}
        {clientReport ? (
          <div className="mt-3 grid grid-cols-2 gap-2.5 border-t border-[rgba(220,234,242,0.08)] pt-3 font-mono-tech text-xs sm:grid-cols-3 lg:grid-cols-6">
            <div className="ws-inset rounded px-2.5 py-1.5">
              <div className="text-[10px] text-[#8194A5]">Local Chain Status</div>
              <div
                className={`font-semibold ${
                  clientReport.verified ? 'text-[#18C29C]' : 'text-[#E35D5B]'
                }`}
              >
                {clientReport.status} ({clientReport.duration_ms} ms)
              </div>
            </div>
            <div className="ws-inset rounded px-2.5 py-1.5">
              <div className="text-[10px] text-[#8194A5]">JCS SHA-256 Hashes</div>
              <div className="text-[#DCEAF2]">
                {clientReport.hashes_verified !== null
                  ? `${clientReport.hashes_verified} / ${clientReport.node_count}`
                  : 'Not run'}
              </div>
            </div>
            <div className="ws-inset rounded px-2.5 py-1.5">
              <div className="text-[10px] text-[#8194A5]">Ed25519 Signatures</div>
              <div className="text-[#DCEAF2]">
                {clientReport.signatures_verified !== null
                  ? `${clientReport.signatures_verified} / ${clientReport.node_count}`
                  : 'Not run'}
              </div>
            </div>
            <div className="ws-inset rounded px-2.5 py-1.5">
              <div className="text-[10px] text-[#8194A5]">RFC 6962 Merkle Proofs</div>
              <div className="text-[#DCEAF2]">
                {clientReport.merkle_proofs_verified !== null
                  ? `${clientReport.merkle_proofs_verified} / ${clientReport.merkle_proofs_total}`
                  : 'Not run'}
              </div>
            </div>
            <div className="ws-inset rounded px-2.5 py-1.5">
              <div className="text-[10px] text-[#8194A5]">DAG Acyclicity</div>
              <div
                className={
                  clientReport.dag_acyclic === true
                    ? 'text-[#18C29C]'
                    : clientReport.dag_acyclic === false
                      ? 'text-[#E35D5B]'
                      : 'text-[#8194A5]'
                }
              >
                {clientReport.dag_acyclic === true
                  ? 'ACYCLIC'
                  : clientReport.dag_acyclic === false
                    ? 'CYCLE DETECTED'
                    : 'Not checked'}
              </div>
            </div>
            <div className="ws-inset rounded px-2.5 py-1.5">
              <div className="text-[10px] text-[#8194A5]">Merkle Root</div>
              <div className="truncate text-[#13C8E8]" title={clientReport.merkle_root ?? ''}>
                {clientReport.merkle_root?.slice(0, 14) ?? '—'}…
              </div>
            </div>
          </div>
        ) : null}

        {/* Forensic Diff Banner on Tamper */}
        {clientReport && !clientReport.verified ? (
          <div
            role="alert"
            className="mt-3 rounded-md border border-[#E35D5B]/55 bg-[#E35D5B]/10 p-3 font-mono-tech text-xs text-[#DCEAF2]"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 font-semibold text-[#E35D5B]">
                <AlertOctagon className="h-4 w-4" />
                CRYPTOGRAPHIC INTEGRITY BREACH DETECTED ({clientReport.failures.length} failure(s),{' '}
                {clientReport.downstream_affected_hashes.length} downstream tainted node(s))
              </span>
              {tamperOutcome?.serverReportSummary ? (
                <span className="rounded border border-[#E35D5B]/45 bg-[#05090E] px-2 py-0.5 text-[11px] text-[#E35D5B]">
                  Server `.aproof` clone: {tamperOutcome.serverReportSummary.beforeStatus} →{' '}
                  {tamperOutcome.serverReportSummary.afterStatus}
                </span>
              ) : null}
            </div>
            {tamperOutcome ? (
              <p className="mt-1 text-[11px] text-[#DCEAF2]/90">{tamperOutcome.description}</p>
            ) : null}
            <ul className="mt-2 space-y-1.5">
              {clientReport.failures.map((err, idx) => (
                <li
                  key={idx}
                  className="rounded border border-[#E35D5B]/35 bg-[#05090E]/95 px-2.5 py-1.5 text-[11px]"
                >
                  <div>
                    <span className="font-semibold text-[#E35D5B]">[{err.layer.toUpperCase()}]</span>{' '}
                    {err.reason}
                    {err.proof_index !== null ? ` · proof_index=${err.proof_index}` : ''}
                    {err.node_hash ? ` · node=${err.node_hash.slice(0, 16)}…` : ''}
                  </div>
                  {err.expected_hash || err.actual_hash ? (
                    <div className="mt-0.5 text-[10px] text-[#8194A5]">
                      Expected: <code className="text-[#18C29C]">{err.expected_hash ?? '—'}</code>{' '}
                      | Recomputed: <code className="text-[#E35D5B]">{err.actual_hash ?? '—'}</code>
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
          className="h-[580px] overflow-hidden rounded-lg border border-[rgba(19,200,232,0.16)] bg-[#05090E] lg:col-span-8"
        >
          <ReactFlow
            nodes={flowNodes}
            edges={flowEdges}
            nodeTypes={NODE_TYPES}
            fitView
            onNodeClick={(_, node) => setSelectedNodeHash(node.id)}
            proOptions={{ hideAttribution: true }}
          >
            <Background color="#0E1722" gap={20} />
            <Controls />
            <MiniMap
              nodeColor={(n) => {
                const state = (n.data as DagFlowNodeData | undefined)?.visualState;
                if (state === 'tampered') return '#E35D5B';
                if (state === 'downstream') return '#E6A74B';
                return '#18C29C';
              }}
            />
          </ReactFlow>
        </section>

        {/* Node Inspector Drawer */}
        <aside
          aria-label="Provenance Node Inspector"
          className="ws-panel h-[580px] overflow-y-auto rounded-lg p-4 lg:col-span-4"
        >
          <div className="flex items-center justify-between border-b border-[rgba(220,234,242,0.08)] pb-2.5">
            <h2 className="flex items-center gap-1.5 font-display text-sm font-semibold text-[#DCEAF2]">
              <GitBranch className="h-4 w-4 text-[#13C8E8]" />
              Node Inspector
            </h2>
            {selectedNode ? (
              <span className="rounded border border-[rgba(19,200,232,0.22)] bg-[#05090E] px-2 py-0.5 font-mono-tech text-[11px] text-[#13C8E8]">
                {selectedNode.node_type}
              </span>
            ) : null}
          </div>

          {selectedNode ? (
            <div className="mt-3 space-y-3 font-mono-tech text-xs">
              <div>
                <div className="text-[10px] uppercase text-[#8194A5]">node_hash (JCS SHA-256)</div>
                <div className="mt-0.5">
                  <TruncatedHash value={selectedNode.node_hash} chars={18} label="node_hash" />
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <div className="text-[10px] uppercase text-[#8194A5]">actor_id</div>
                  <div className="text-[#DCEAF2]">{selectedNode.actor_id}</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-[#8194A5]">timestamp_utc</div>
                  <div className="truncate text-[#DCEAF2]" title={selectedNode.timestamp_utc}>
                    {selectedNode.timestamp_utc}
                  </div>
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-[#8194A5]">key_id (SPKI SHA-256)</div>
                <div className="mt-0.5">
                  <TruncatedHash value={selectedNode.key_id} chars={18} label="key_id" />
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-[#8194A5]">Ed25519 Signature (128-hex)</div>
                <div className="mt-0.5">
                  <TruncatedHash value={selectedNode.signature} chars={18} label="signature" />
                </div>
              </div>

              <div>
                <div className="text-[10px] uppercase text-[#8194A5]">
                  Parent Hashes ({selectedNode.parent_hashes.length})
                </div>
                {selectedNode.parent_hashes.length > 0 ? (
                  <ul className="mt-1 space-y-1">
                    {selectedNode.parent_hashes.map((ph) => (
                      <li key={ph}>
                        <button
                          type="button"
                          onClick={() => setSelectedNodeHash(ph)}
                          className="text-left text-[11px] text-[#13C8E8] hover:underline"
                        >
                          ↳ {ph.slice(0, 20)}…
                        </button>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <div className="text-[11px] text-[#8194A5]">Root DAG node (no parents)</div>
                )}
              </div>

              {selectedProof ? (
                <div className="ws-inset rounded-md p-2.5">
                  <div className="text-[10px] font-semibold uppercase text-[#DCEAF2]">
                    RFC 6962 Merkle Proof (leaf {selectedProof.leaf_index} / {selectedProof.tree_size})
                  </div>
                  <div className="mt-1 text-[10px] text-[#8194A5]">
                    leaf_hash: {selectedProof.leaf_hash.slice(0, 18)}…
                  </div>
                  <ul className="mt-1.5 space-y-1 text-[10px]">
                    {selectedProof.steps.map((st, idx) => (
                      <li key={idx} className="text-[#DCEAF2]/85">
                        #{idx + 1} [{st.is_left_sibling ? 'LEFT ' : 'RIGHT'}] {st.sibling_hash.slice(0, 20)}…
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <div>
                <div className="mb-1 text-[10px] uppercase text-[#8194A5]">Canonical Payload</div>
                {selectedNode.node_type === 'PreprocessTransform' && (
                  <p className="mb-2 text-xs text-[#A9B8C5]">
                    {selectedNode.payload.tensor_binding
                      ? 'The tensor digest is a signed declaration. Checking the digest independently requires the exact runtime inputs.'
                      : 'This preprocessing record lacks a runtime tensor binding.'}
                  </p>
                )}
                <pre className="ws-inset max-h-56 overflow-auto rounded-md p-2.5 text-[11px] text-[#DCEAF2]">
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
