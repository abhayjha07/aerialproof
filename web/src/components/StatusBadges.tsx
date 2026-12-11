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

export function DecisionBadge({ decision, batchOnly = false }: { decision: AuditDecision | string; batchOnly?: boolean }) {
  if (decision === 'VERIFIED_FOR_REVIEW') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded border border-[#18C29C]/45 bg-[#18C29C]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#18C29C]">
        <span className="h-1.5 w-1.5 rounded-full bg-[#18C29C]" aria-hidden="true" />
        VERIFIED_FOR_REVIEW
      </span>
    );
  }
  if (decision === 'MANUAL_REVIEW_REQUIRED') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded border border-[#E6A74B]/45 bg-[#E6A74B]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#E6A74B]">
        <span className="h-1.5 w-1.5 rounded-full bg-[#E6A74B]" aria-hidden="true" />
        {batchOnly ? 'Batch review' : 'MANUAL_REVIEW_REQUIRED'}
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-2 py-0.5 font-mono-tech text-[11px] font-medium text-[#E35D5B]">
      <span className="h-1.5 w-1.5 rounded-full bg-[#E35D5B]" aria-hidden="true" />
      INSUFFICIENT_EVIDENCE
    </span>
  );
}

export function AxisStatusBadge({ status }: { status: AxisStatus }) {
  if (status === 'PASS') {
    return (
      <span className="inline-flex items-center rounded border border-[#18C29C]/45 bg-[#18C29C]/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#18C29C]">
        PASS
      </span>
    );
  }
  if (status === 'REVIEW') {
    return (
      <span className="inline-flex items-center rounded border border-[#E6A74B]/45 bg-[#E6A74B]/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#E6A74B]">
        REVIEW
      </span>
    );
  }
  return (
    <span className="inline-flex items-center rounded border border-[#E35D5B]/45 bg-[#E35D5B]/10 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#E35D5B]">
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
      ? 'border-[#18C29C]/50 bg-[#18C29C]/15 text-[#18C29C]'
      : status === 'REVIEW'
        ? 'border-[#E6A74B]/50 bg-[#E6A74B]/15 text-[#E6A74B]'
        : 'border-[#E35D5B]/55 bg-[#E35D5B]/20 text-[#E35D5B]';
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
    return <span className="font-mono-tech text-xs text-[#8194A5]">—</span>;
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
      <code className="rounded border border-[rgba(220,234,242,0.08)] bg-[#05090E] px-1.5 py-0.5 font-mono-tech text-xs text-[#DCEAF2]">
        {shown}
      </code>
      <button
        type="button"
        onClick={() => void handleCopy()}
        className="inline-flex h-6 w-6 items-center justify-center rounded border border-[rgba(220,234,242,0.08)] bg-[#0E1722] text-[#8194A5] hover:border-[#13C8E8]/50 hover:text-[#13C8E8]"
        aria-label={label ? `Copy ${label}` : 'Copy digest'}
      >
        {copied ? (
          <Check className="h-3 w-3 text-[#18C29C]" />
        ) : (
          <Copy className="h-3 w-3" />
        )}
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
      ? 'text-[#18C29C]'
      : tone === 'amber'
        ? 'text-[#E6A74B]'
        : tone === 'crimson'
          ? 'text-[#E35D5B]'
          : tone === 'sky'
            ? 'text-[#13C8E8]'
            : 'text-[#DCEAF2]';

  return (
    <div className="ws-panel rounded-lg px-3.5 py-2.5">
      <div className="text-[11px] font-medium uppercase tracking-wider text-[#8194A5]">
        {label}
      </div>
      <div className={`mt-1 font-mono-tech text-xl font-semibold ${valueTone}`}>{value}</div>
      {sublabel ? (
        <div className="mt-0.5 truncate font-mono-tech text-[11px] text-[#8194A5]" title={sublabel}>
          {sublabel}
        </div>
      ) : null}
    </div>
  );
}
