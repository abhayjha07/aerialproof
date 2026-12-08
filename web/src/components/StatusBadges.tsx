import { Check, Copy } from 'lucide-react';
import { useState } from 'react';
import type { AuditDecision, AxisName, AxisStatus } from '../types/aerialproof';

export const AXIS_LABELS: Record<AxisName, { short: string; label: string }> = {
  data_integrity: { short: 'D', label: 'Data Integrity' },
  metadata_quality: { short: 'M', label: 'Metadata & Kinematics' },
  image_quality: { short: 'I', label: 'Image Quality' },
  model_reliability: { short: 'R', label: 'Model Reliability' },
  provenance: { short: 'P', label: 'Cryptographic Provenance' },
};

export const AXIS_ORDER: AxisName[] = [
  'data_integrity',
  'metadata_quality',
  'image_quality',
  'model_reliability',
  'provenance',
];

export function DecisionBadge({ decision }: { decision: AuditDecision | string }) {
  if (decision === 'VERIFIED_FOR_REVIEW') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-emerald-300">
        <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
        VERIFIED_FOR_REVIEW
      </span>
    );
  }
  if (decision === 'MANUAL_REVIEW_REQUIRED') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-amber-300">
        <span className="h-1.5 w-1.5 rounded-full bg-amber-400" aria-hidden="true" />
        MANUAL_REVIEW_REQUIRED
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded border border-red-500/40 bg-red-500/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-red-300">
      <span className="h-1.5 w-1.5 rounded-full bg-red-400" aria-hidden="true" />
      INSUFFICIENT_EVIDENCE
    </span>
  );
}

export function AxisStatusBadge({ status }: { status: AxisStatus }) {
  if (status === 'PASS') {
    return (
      <span className="inline-flex items-center rounded border border-emerald-500/40 bg-emerald-500/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-emerald-300">
        PASS
      </span>
    );
  }
  if (status === 'REVIEW') {
    return (
      <span className="inline-flex items-center rounded border border-amber-500/40 bg-amber-500/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-amber-300">
        REVIEW
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded border border-red-500/40 bg-red-500/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-red-300">
      FAIL
    </span>
  );
}

export function AxisStatusDot({
  axis,
  status,
}: {
  axis: AxisName;
  status: AxisStatus;
}) {
  const color =
    status === 'PASS'
      ? 'border-emerald-500/50 bg-emerald-500/20 text-emerald-300'
      : status === 'REVIEW'
        ? 'border-amber-500/50 bg-amber-500/20 text-amber-300'
        : 'border-red-500/50 bg-red-500/25 text-red-300';
  const meta = AXIS_LABELS[axis];
  return (
    <span
      className={`inline-flex h-5 w-5 items-center justify-center rounded border font-mono-tech text-[10px] font-semibold ${color}`}
      title={`${meta.label}: ${status}`}
      aria-label={`${meta.label}: ${status}`}
    >
      {meta.short}
    </span>
  );
}

export function TruncatedHash({
  value,
  chars = 14,
  label,
}: {
  value: string | null | undefined;
  chars?: number;
  label?: string;
}) {
  const [copied, setCopied] = useState(false);
  if (!value) {
    return <span className="font-mono-tech text-xs text-slate-500">—</span>;
  }
  const shown = value.length > chars ? `${value.slice(0, chars)}…${value.slice(-6)}` : value;

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    } catch {
      // Clipboard API unavailable in non-secure contexts
    }
  };

  return (
    <span className="inline-flex items-center gap-1.5">
      <code className="rounded bg-[#0B0F17] px-1.5 py-0.5 font-mono-tech text-xs text-slate-200 border border-slate-800">
        {shown}
      </code>
      <button
        type="button"
        onClick={() => void handleCopy()}
        className="inline-flex h-6 w-6 items-center justify-center rounded border border-slate-800 bg-[#111827] text-slate-400 hover:border-sky-500/40 hover:text-sky-300"
        aria-label={label ? `Copy ${label}` : 'Copy digest'}
      >
        {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
      </button>
    </span>
  );
}

export function MetricTile({
  label,
  value,
  sublabel,
  tone = 'neutral',
}: {
  label: string;
  value: string | number;
  sublabel?: string;
  tone?: 'neutral' | 'emerald' | 'amber' | 'crimson' | 'sky';
}) {
  const valueTone =
    tone === 'emerald'
      ? 'text-emerald-300'
      : tone === 'amber'
        ? 'text-amber-300'
        : tone === 'crimson'
          ? 'text-red-300'
          : tone === 'sky'
            ? 'text-sky-300'
            : 'text-slate-100';

  return (
    <div className="rounded-lg border border-slate-800/80 bg-[#111827] px-3.5 py-2.5">
      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
        {label}
      </div>
      <div className={`mt-1 font-mono-tech text-xl font-semibold ${valueTone}`}>{value}</div>
      {sublabel ? (
        <div className="mt-0.5 font-mono-tech text-[11px] text-slate-400">{sublabel}</div>
      ) : null}
    </div>
  );
}
