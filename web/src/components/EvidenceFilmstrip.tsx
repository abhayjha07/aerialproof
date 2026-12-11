import { Camera, Filter } from 'lucide-react';
import { useMemo, useState } from 'react';
import { imageDataUri } from '../lib/imageDataUri';
import { reviewAttribution } from '../lib/reviewAttribution';
import type { MissionSampleOverview, SampleDetailResponse } from '../types/aerialproof';

export type FilmstripFilter = 'ALL' | 'FLAGGED' | 'VERIFIED';

export interface EvidenceFilmstripProps {
  samples: MissionSampleOverview[];
  samplesById: Record<string, SampleDetailResponse>;
  onInspectSample: (sampleId: string) => void;
}

interface FilmstripTag {
  label: string;
  tone: 'verified' | 'amber' | 'critical';
}

function deriveHudTag(row: MissionSampleOverview, detail?: SampleDetailResponse): FilmstripTag {
  if (row.decision === 'VERIFIED_FOR_REVIEW') {
    return { label: 'VERIFIED', tone: 'verified' };
  }
  if (reviewAttribution(row.decision, detail?.confidence_map).batchOnly) {
    return { label: 'Batch review', tone: 'amber' };
  }
  const codes = new Set(detail?.forensics.flags.map((f) => f.code) ?? []);
  if (codes.has('JPEG_TRAILING_BYTES')) {
    return { label: 'EOI TAIL', tone: 'critical' };
  }
  if (
    codes.has('TELEPORTATION_JUMP') ||
    codes.has('CLOCK_REVERSAL') ||
    codes.has('IMPLAUSIBLE_HORIZONTAL_SPEED') ||
    row.attack_tag === 'telemetry_spoof'
  ) {
    return { label: 'SPOOF JUMP', tone: 'critical' };
  }
  if (codes.has('ELA_SPLICE_ANOMALY')) {
    return { label: 'ELA REVIEW', tone: 'amber' };
  }
  if (codes.has('NEAR_DUPLICATE_FOUND') || row.attack_tag === 'near_dup_flood') {
    return { label: 'NEAR-DUP', tone: 'amber' };
  }
  if (detail?.ood_score?.is_ood || row.attack_tag === 'ood_injection') {
    return { label: 'OOD SHIFT', tone: 'amber' };
  }
  if (detail?.label_audit_item?.suspected_flip || row.attack_tag === 'label_flip') {
    return { label: 'LABEL FLIP', tone: 'amber' };
  }
  if (detail?.confidence_map.review_triggers.includes('RG_SRM_NOISE_RESIDUAL')) {
    return { label: 'SRM NOISE', tone: 'amber' };
  }
  return {
    label: row.decision === 'INSUFFICIENT_EVIDENCE' ? 'BLOCKED' : 'REVIEW',
    tone: row.decision === 'INSUFFICIENT_EVIDENCE' ? 'critical' : 'amber',
  };
}

function barColor(decision: string): string {
  if (decision === 'VERIFIED_FOR_REVIEW') return '#18C29C';
  if (decision === 'INSUFFICIENT_EVIDENCE') return '#E35D5B';
  return '#E6A74B';
}

function tagClasses(tone: FilmstripTag['tone']): string {
  if (tone === 'verified') {
    return 'border-[#18C29C]/45 bg-[#05090E]/85 text-[#18C29C]';
  }
  if (tone === 'critical') {
    return 'border-[#E35D5B]/55 bg-[#05090E]/88 text-[#E35D5B]';
  }
  return 'border-[#E6A74B]/50 bg-[#05090E]/88 text-[#E6A74B]';
}

export function EvidenceFilmstrip({
  samples,
  samplesById,
  onInspectSample,
}: EvidenceFilmstripProps) {
  const [filter, setFilter] = useState<FilmstripFilter>('ALL');

  const counts = useMemo(() => {
    const verified = samples.filter((s) => s.decision === 'VERIFIED_FOR_REVIEW').length;
    return {
      ALL: samples.length,
      FLAGGED: samples.length - verified,
      VERIFIED: verified,
    };
  }, [samples]);

  const filteredSamples = useMemo(() => {
    if (filter === 'VERIFIED') {
      return samples.filter((s) => s.decision === 'VERIFIED_FOR_REVIEW');
    }
    if (filter === 'FLAGGED') {
      return samples.filter((s) => s.decision !== 'VERIFIED_FOR_REVIEW');
    }
    return samples;
  }, [samples, filter]);

  return (
    <section
      aria-label="UAV Aerial Evidence Filmstrip"
      className="ws-panel ws-corner-ticks rounded-lg p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[rgba(220,234,242,0.08)] pb-3">
        <div className="flex items-center gap-2">
          <Camera className="h-4 w-4 text-[#13C8E8]" aria-hidden="true" />
          <div>
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              Aerial Evidence Filmstrip
            </h2>
            <p className="font-mono-tech text-[11px] text-[#8194A5]">
              Click any captured UAV frame to open the CSI Split-Curtain Lab
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5" role="group" aria-label="Filmstrip filter">
          <Filter className="mr-1 h-3.5 w-3.5 text-[#8194A5]" aria-hidden="true" />
          {(
            [
              { id: 'ALL', label: `ALL (${counts.ALL})` },
              { id: 'FLAGGED', label: `FLAGGED (${counts.FLAGGED})` },
              { id: 'VERIFIED', label: `VERIFIED (${counts.VERIFIED})` },
            ] as const
          ).map((pill) => {
            const active = filter === pill.id;
            return (
              <button
                key={pill.id}
                type="button"
                aria-pressed={active}
                onClick={() => setFilter(pill.id)}
                className={`rounded border px-2.5 py-1 font-mono-tech text-[11px] font-medium transition-colors ${
                  active
                    ? 'border-[#13C8E8]/60 bg-[#13C8E8]/14 text-[#13C8E8]'
                    : 'border-[rgba(220,234,242,0.12)] bg-[#0E1722] text-[#8194A5] hover:border-[rgba(19,200,232,0.3)] hover:text-[#DCEAF2]'
                }`}
              >
                {pill.label}
              </button>
            );
          })}
        </div>
      </div>

      {filteredSamples.length === 0 ? (
        <div className="ws-inset rounded px-4 py-6 text-center font-mono-tech text-xs text-[#8194A5]">
          No captured frames match filter <span className="text-[#DCEAF2]">{filter}</span>.
        </div>
      ) : (
        <div
          className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-6"
          data-testid="evidence-filmstrip-grid"
        >
          {filteredSamples.map((row) => {
            const detail = samplesById[row.sample_id];
            const tag = deriveHudTag(row, detail);
            const tel = detail?.telemetry;
            const thumbSrc = imageDataUri(row.thumbnail_rgb_b64);
            return (
              <button
                key={row.sample_id}
                type="button"
                onClick={() => onInspectSample(row.sample_id)}
                data-testid={`filmstrip-card-${row.sample_id}`}
                aria-label={`Inspect ${row.sample_id} (${row.predicted_label}, ${tag.label})`}
                className="group relative flex flex-col overflow-hidden rounded border border-[rgba(220,234,242,0.1)] bg-[#0A1119] text-left transition-all hover:border-[#13C8E8]/70 hover:bg-[#0E1722]"
              >
                <div className="relative aspect-[4/3] w-full overflow-hidden bg-[#05090E]">
                  {thumbSrc ? (
                    <img
                      src={thumbSrc}
                      alt={`${row.sample_id} captured aerial image`}
                      className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.03]"
                      loading="lazy"
                    />
                  ) : null}

                  <div className="pointer-events-none absolute inset-x-0 top-0 flex items-start justify-between gap-1 bg-gradient-to-b from-[#05090E]/80 via-[#05090E]/25 to-transparent p-1.5">
                    <span className="rounded border border-[rgba(220,234,242,0.18)] bg-[#05090E]/82 px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold text-[#DCEAF2]">
                      {row.sample_id}
                    </span>
                    <span
                      className={`rounded border px-1.5 py-0.5 font-mono-tech text-[10px] font-semibold ${tagClasses(
                        tag.tone,
                      )}`}
                    >
                      {tag.label}
                    </span>
                  </div>
                </div>

                <div className="flex flex-1 flex-col justify-between gap-0.5 px-2 py-1.5">
                  <div className="flex items-center justify-between gap-1 font-mono-tech text-[10px] text-[#8194A5]">
                    <span className="truncate">{row.uav_id}</span>
                    {tel ? (
                      <span className="tabular-nums text-[9px] text-[#8194A5]/80">
                        {tel.lat.toFixed(3)}, {tel.lon.toFixed(3)}
                      </span>
                    ) : null}
                  </div>
                  <div className="truncate text-[11px] font-medium text-[#DCEAF2]">
                    {row.predicted_label}
                  </div>
                </div>

                <div
                  className="h-[2px] w-full"
                  style={{ backgroundColor: barColor(row.decision) }}
                  aria-hidden="true"
                />
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
