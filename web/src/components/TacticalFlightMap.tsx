import { Compass, LocateFixed, Radio } from 'lucide-react';
import { useMemo, useState } from 'react';
import type { MissionSampleOverview, SampleDetailResponse } from '../types/aerialproof';

export interface TacticalFlightMapProps {
  samples: MissionSampleOverview[];
  samplesById: Record<string, SampleDetailResponse>;
  onInspectSample: (sampleId: string) => void;
}

export function haversineMeters(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6_371_000;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
}

interface WaypointNode {
  sampleId: string;
  uavId: string;
  lat: number;
  lon: number;
  altM: number;
  timestampUtc: string;
  tsMs: number;
  decision: string;
  isSpoofed: boolean;
  flagCodes: string[];
  label: string;
}

interface FlightLeg {
  uavId: string;
  from: WaypointNode;
  to: WaypointNode;
  distanceM: number;
  deltaSec: number;
  speedMps: number;
  anomalous: boolean;
}

const SVG_W = 720;
const SVG_H = 380;
const PAD_L = 56;
const PAD_R = 28;
const PAD_T = 28;
const PAD_B = 42;

const UAV_STROKE_COLOR: Record<string, string> = {
  'uav-01': '#13C8E8',
  'uav-02': '#18C29C',
  'uav-03': '#38BDF8',
  'uav-dup': '#E6A74B',
  'uav-ood': '#E6A74B',
  'uav-flip': '#087F9B',
};

function pointColor(wp: WaypointNode): string {
  if (wp.isSpoofed) return '#E35D5B';
  if (wp.decision === 'INSUFFICIENT_EVIDENCE') return '#E35D5B';
  if (wp.decision === 'MANUAL_REVIEW_REQUIRED') return '#E6A74B';
  return '#18C29C';
}

export function TacticalFlightMap({
  samples,
  samplesById,
  onInspectSample,
}: TacticalFlightMapProps) {
  const [extentMode, setExtentMode] = useState<'all' | 'basin'>('all');
  const [hoveredId, setHoveredId] = useState<string | null>(null);

  const { tracks, legs, allWaypoints, spoofWaypoints, hasSpoof } = useMemo(() => {
    const grouped = new Map<string, WaypointNode[]>();
    const all: WaypointNode[] = [];
    const spoofs: WaypointNode[] = [];

    for (const row of samples) {
      const detail = samplesById[row.sample_id];
      const tel = detail?.telemetry;
      if (!tel || !Number.isFinite(tel.lat) || !Number.isFinite(tel.lon)) {
        continue;
      }
      const codes = detail.forensics.flags.map((f) => f.code);
      const isSpoofed =
        row.attack_tag === 'telemetry_spoof' ||
        codes.some(
          (c) =>
            c === 'TELEPORTATION_JUMP' ||
            c === 'IMPLAUSIBLE_HORIZONTAL_SPEED' ||
            c === 'CLOCK_REVERSAL',
        );
      const parsedMs = Date.parse(tel.timestamp_utc);
      const wp: WaypointNode = {
        sampleId: row.sample_id,
        uavId: row.uav_id,
        lat: tel.lat,
        lon: tel.lon,
        altM: tel.alt_m,
        timestampUtc: tel.timestamp_utc,
        tsMs: Number.isFinite(parsedMs) ? parsedMs : 0,
        decision: row.decision,
        isSpoofed,
        flagCodes: codes,
        label: row.predicted_label,
      };
      all.push(wp);
      if (isSpoofed) spoofs.push(wp);
      const list = grouped.get(row.uav_id) ?? [];
      list.push(wp);
      grouped.set(row.uav_id, list);
    }

    const builtLegs: FlightLeg[] = [];
    for (const [uavId, list] of grouped.entries()) {
      // Sort valid waypoints chronologically, keeping any clock-reversed spoof frame connected at tail
      // so the vector illustrates the physical jump from the last legitimate checkpoint.
      const normal = list.filter((w) => !w.isSpoofed).sort((a, b) => a.tsMs - b.tsMs);
      const anomalousNodes = list.filter((w) => w.isSpoofed);
      const ordered = [...normal, ...anomalousNodes];
      grouped.set(uavId, ordered);

      for (let i = 1; i < ordered.length; i += 1) {
        const prev = ordered[i - 1];
        const curr = ordered[i];
        if (!prev || !curr) continue;
        const distM = haversineMeters(prev.lat, prev.lon, curr.lat, curr.lon);
        const rawDeltaS = (curr.tsMs - prev.tsMs) / 1000;
        const absDt = Math.max(Math.abs(rawDeltaS), 1.0);
        const speedMps = distM / absDt;
        const isAnom =
          curr.isSpoofed ||
          distM > 2500 ||
          speedMps > 35 ||
          rawDeltaS < 0;
        builtLegs.push({
          uavId,
          from: prev,
          to: curr,
          distanceM: distM,
          deltaSec: rawDeltaS,
          speedMps,
          anomalous: isAnom,
        });
      }
    }

    return {
      tracks: Array.from(grouped.entries()),
      legs: builtLegs,
      allWaypoints: all,
      spoofWaypoints: spoofs,
      hasSpoof: spoofs.length > 0,
    };
  }, [samples, samplesById]);

  const projection = useMemo(() => {
    const scopePoints =
      extentMode === 'basin' && allWaypoints.some((w) => !w.isSpoofed)
        ? allWaypoints.filter((w) => !w.isSpoofed)
        : allWaypoints;

    if (scopePoints.length === 0) {
      return null;
    }

    let minLat = Math.min(...scopePoints.map((p) => p.lat));
    let maxLat = Math.max(...scopePoints.map((p) => p.lat));
    let minLon = Math.min(...scopePoints.map((p) => p.lon));
    let maxLon = Math.max(...scopePoints.map((p) => p.lon));

    const midLat = 0.5 * (minLat + maxLat);
    const cosLat = Math.max(0.2, Math.cos((midLat * Math.PI) / 180));

    let latSpan = Math.max(maxLat - minLat, 0.008);
    let lonSpanDeg = Math.max(maxLon - minLon, 0.008);

    // Add 14% padding
    const padLat = latSpan * 0.14;
    const padLon = lonSpanDeg * 0.14;
    minLat -= padLat;
    maxLat += padLat;
    minLon -= padLon;
    maxLon += padLon;

    latSpan = maxLat - minLat;
    lonSpanDeg = maxLon - minLon;
    const lonSpanCorrected = lonSpanDeg * cosLat;

    const plotW = SVG_W - PAD_L - PAD_R;
    const plotH = SVG_H - PAD_T - PAD_B;
    const scale = Math.min(plotW / lonSpanCorrected, plotH / latSpan);

    const usedW = lonSpanCorrected * scale;
    const usedH = latSpan * scale;
    const offsetX = PAD_L + (plotW - usedW) / 2;
    const offsetY = PAD_T + (plotH - usedH) / 2;

    const project = (lat: number, lon: number) => ({
      x: offsetX + (lon - minLon) * cosLat * scale,
      y: offsetY + (maxLat - lat) * scale,
    });

    // Compute accurate meters-per-pixel & dynamic scale bar
    const metersPerDegLat = 111_132.0;
    const metersPerPx = metersPerDegLat / scale;
    const targetBarPx = 96;
    const rawMeters = targetBarPx * metersPerPx;
    const niceStepsM = [250, 500, 1000, 2000, 5000, 10000];
    const barMeters =
      niceStepsM.reduce((best, cand) =>
        Math.abs(cand - rawMeters) < Math.abs(best - rawMeters) ? cand : best,
      ) ?? 1000;
    const barPx = barMeters / metersPerPx;
    const barLabel = barMeters >= 1000 ? `${(barMeters / 1000).toFixed(barMeters % 1000 === 0 ? 0 : 1)} km` : `${barMeters} m`;

    const graticuleLats = [0.2, 0.5, 0.8].map((t) => minLat + t * latSpan);
    const graticuleLons = [0.2, 0.5, 0.8].map((t) => minLon + t * lonSpanDeg);

    return {
      minLat,
      maxLat,
      minLon,
      maxLon,
      project,
      barPx,
      barLabel,
      graticuleLats,
      graticuleLons,
      center: { x: SVG_W / 2, y: SVG_H / 2 },
    };
  }, [allWaypoints, extentMode]);

  const hoveredWp = useMemo(() => {
    if (hoveredId) {
      return allWaypoints.find((w) => w.sampleId === hoveredId) ?? null;
    }
    return spoofWaypoints[0] ?? allWaypoints[0] ?? null;
  }, [hoveredId, allWaypoints, spoofWaypoints]);

  return (
    <section
      aria-label="UAV Flight Trajectory & Kinematic Spoof Vector Map"
      className="ws-panel ws-corner-ticks rounded-lg p-4"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-[rgba(220,234,242,0.08)] pb-3">
        <div className="flex items-center gap-2">
          <LocateFixed className="h-4 w-4 text-[#13C8E8]" aria-hidden="true" />
          <div>
            <h2 className="font-display text-sm font-semibold text-[#DCEAF2]">
              Tactical Flight-Path &amp; Spoof Vector Plot
            </h2>
            <p className="font-mono-tech text-[11px] text-[#8194A5]">
              WGS-84 corridor tracks · click any waypoint to inspect frame forensics
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {hasSpoof ? (
            <div className="flex items-center gap-1" role="group" aria-label="Map extent">
              {(
                [
                  { id: 'all', label: 'All Bounds' },
                  { id: 'basin', label: 'Basin Zoom' },
                ] as const
              ).map((m) => {
                const active = extentMode === m.id;
                return (
                  <button
                    key={m.id}
                    type="button"
                    aria-pressed={active}
                    onClick={() => setExtentMode(m.id)}
                    className={`rounded border px-2 py-1 font-mono-tech text-[10px] font-medium transition-colors ${
                      active
                        ? 'border-[#13C8E8]/60 bg-[#13C8E8]/14 text-[#13C8E8]'
                        : 'border-[rgba(220,234,242,0.12)] bg-[#0E1722] text-[#8194A5] hover:text-[#DCEAF2]'
                    }`}
                  >
                    {m.label}
                  </button>
                );
              })}
            </div>
          ) : null}

          <div className="hidden items-center gap-3 font-mono-tech text-[10px] text-[#8194A5] sm:flex">
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#18C29C]" /> Verified
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#E6A74B]" /> Flagged
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-[#E35D5B]" /> Spoof / Critical
            </span>
          </div>
        </div>
      </div>

      {!projection ? (
        <div className="ws-inset rounded px-4 py-8 text-center font-mono-tech text-xs text-[#8194A5]">
          No telemetry coordinates loaded for this mission.
        </div>
      ) : (
        <div className="grid gap-3 lg:grid-cols-[minmax(0,1fr)_270px]">
          <div className="ws-inset relative overflow-hidden rounded border border-[rgba(19,200,232,0.14)]">
            <svg
              viewBox={`0 0 ${SVG_W} ${SVG_H}`}
              className="block h-auto w-full select-none bg-[#05090E]"
              role="img"
              aria-label="Tactical SVG plot showing UAV trajectories and kinematic anomalies"
              data-testid="tactical-flight-map-svg"
            >
              <defs>
                <radialGradient id="tacticalRadarGlow" cx="50%" cy="55%" r="60%">
                  <stop offset="0%" stopColor="rgba(19,200,232,0.08)" />
                  <stop offset="100%" stopColor="rgba(5,9,14,0)" />
                </radialGradient>
              </defs>

              <rect x={0} y={0} width={SVG_W} height={SVG_H} fill="url(#tacticalRadarGlow)" />

              {/* Concentric range rings */}
              {[75, 145, 220].map((r) => (
                <circle
                  key={r}
                  cx={projection.center.x}
                  cy={projection.center.y}
                  r={r}
                  fill="none"
                  stroke="rgba(19,200,232,0.06)"
                  strokeDasharray="3 4"
                  strokeWidth={1}
                />
              ))}

              {/* Latitude / Longitude Graticule lines */}
              {projection.graticuleLats.map((lat) => {
                const pt = projection.project(lat, projection.minLon);
                return (
                  <g key={`lat-${lat.toFixed(4)}`}>
                    <line
                      x1={PAD_L}
                      y1={pt.y}
                      x2={SVG_W - PAD_R}
                      y2={pt.y}
                      stroke="rgba(220,234,242,0.07)"
                      strokeWidth={1}
                    />
                    <text
                      x={6}
                      y={pt.y + 3}
                      fill="#8194A5"
                      fontSize={9}
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {lat.toFixed(3)}°N
                    </text>
                  </g>
                );
              })}
              {projection.graticuleLons.map((lon) => {
                const pt = projection.project(projection.minLat, lon);
                return (
                  <g key={`lon-${lon.toFixed(4)}`}>
                    <line
                      x1={pt.x}
                      y1={PAD_T}
                      x2={pt.x}
                      y2={SVG_H - PAD_B}
                      stroke="rgba(220,234,242,0.07)"
                      strokeWidth={1}
                    />
                    <text
                      x={pt.x}
                      y={SVG_H - PAD_B + 14}
                      textAnchor="middle"
                      fill="#8194A5"
                      fontSize={9}
                      fontFamily="JetBrains Mono, monospace"
                    >
                      {Math.abs(lon).toFixed(3)}°W
                    </text>
                  </g>
                );
              })}

              {/* Compass Rose Top-Right */}
              <g transform={`translate(${SVG_W - 36}, 32)`} aria-hidden="true">
                <circle cx={0} cy={0} r={14} fill="#0A1119" stroke="rgba(19,200,232,0.32)" strokeWidth={1} />
                <polygon points="0,-10 3.2,-1 0,-3 -3.2,-1" fill="#13C8E8" />
                <polygon points="0,10 2.5,2 0,4 -2.5,2" fill="#8194A5" opacity={0.6} />
                <text
                  x={0}
                  y={-17}
                  textAnchor="middle"
                  fill="#13C8E8"
                  fontSize={9}
                  fontWeight={700}
                  fontFamily="JetBrains Mono, monospace"
                >
                  N
                </text>
              </g>

              {/* Flight Legs */}
              {legs.map((leg) => {
                const p1 = projection.project(leg.from.lat, leg.from.lon);
                const p2Raw = projection.project(leg.to.lat, leg.to.lon);
                const clampedX = Math.max(PAD_L + 8, Math.min(SVG_W - PAD_R - 8, p2Raw.x));
                const clampedY = Math.max(PAD_T + 8, Math.min(SVG_H - PAD_B - 8, p2Raw.y));
                const outOfFrame = clampedX !== p2Raw.x || clampedY !== p2Raw.y;

                if (leg.anomalous) {
                  const midX = (p1.x + clampedX) / 2;
                  const midY = (p1.y + clampedY) / 2;
                  const kmText = `${(leg.distanceM / 1000).toFixed(1)} km`;
                  return (
                    <g key={`${leg.from.sampleId}-${leg.to.sampleId}`}>
                      <line
                        x1={p1.x}
                        y1={p1.y}
                        x2={clampedX}
                        y2={clampedY}
                        stroke="#E35D5B"
                        strokeWidth={2.2}
                        strokeDasharray="6 4"
                        className="spoof-vector-line"
                      />
                      <g transform={`translate(${midX}, ${midY})`}>
                        <rect
                          x={-68}
                          y={-11}
                          width={136}
                          height={18}
                          rx={3}
                          fill="#05090E"
                          stroke="#E35D5B"
                          strokeWidth={1}
                        />
                        <text
                          x={0}
                          y={1.5}
                          textAnchor="middle"
                          fill="#E35D5B"
                          fontSize={9.5}
                          fontWeight={600}
                          fontFamily="JetBrains Mono, monospace"
                        >
                          SPOOF JUMP · {kmText}{outOfFrame ? ' ↗' : ''}
                        </text>
                      </g>
                    </g>
                  );
                }

                const stroke = UAV_STROKE_COLOR[leg.uavId] ?? '#13C8E8';
                return (
                  <line
                    key={`${leg.from.sampleId}-${leg.to.sampleId}`}
                    x1={p1.x}
                    y1={p1.y}
                    x2={p2Raw.x}
                    y2={p2Raw.y}
                    stroke={stroke}
                    strokeOpacity={0.75}
                    strokeWidth={1.7}
                  />
                );
              })}

              {/* Waypoint Nodes */}
              {allWaypoints.map((wp) => {
                const rawPt = projection.project(wp.lat, wp.lon);
                const inBounds =
                  rawPt.x >= PAD_L &&
                  rawPt.x <= SVG_W - PAD_R &&
                  rawPt.y >= PAD_T &&
                  rawPt.y <= SVG_H - PAD_B;
                const drawX = Math.max(PAD_L + 8, Math.min(SVG_W - PAD_R - 8, rawPt.x));
                const drawY = Math.max(PAD_T + 8, Math.min(SVG_H - PAD_B - 8, rawPt.y));
                if (!inBounds && !wp.isSpoofed) {
                  return null;
                }
                const fill = pointColor(wp);
                const selected = hoveredWp?.sampleId === wp.sampleId;
                return (
                  <g
                    key={wp.sampleId}
                    transform={`translate(${drawX}, ${drawY})`}
                    className="cursor-pointer"
                    onMouseEnter={() => setHoveredId(wp.sampleId)}
                    onClick={() => onInspectSample(wp.sampleId)}
                    role="button"
                    tabIndex={0}
                    aria-label={`Inspect waypoint ${wp.sampleId} on ${wp.uavId}`}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        onInspectSample(wp.sampleId);
                      }
                    }}
                  >
                    {wp.isSpoofed ? (
                      <circle
                        cx={0}
                        cy={0}
                        r={10}
                        fill="#E35D5B"
                        fillOpacity={0.22}
                        stroke="#E35D5B"
                        strokeOpacity={0.65}
                        strokeWidth={1.2}
                      />
                    ) : null}
                    <circle
                      cx={0}
                      cy={0}
                      r={selected ? 5.5 : 4.2}
                      fill={fill}
                      stroke="#05090E"
                      strokeWidth={1.4}
                    />
                    {wp.isSpoofed || selected ? (
                      <text
                        x={9}
                        y={3}
                        fill="#DCEAF2"
                        fontSize={9.5}
                        fontWeight={600}
                        fontFamily="JetBrains Mono, monospace"
                      >
                        {wp.sampleId}
                      </text>
                    ) : null}
                  </g>
                );
              })}

              {/* Dynamic Scale Bar Bottom-Left */}
              <g transform={`translate(${PAD_L + 8}, ${SVG_H - 18})`} aria-hidden="true">
                <line x1={0} y1={0} x2={projection.barPx} y2={0} stroke="#13C8E8" strokeWidth={1.8} />
                <line x1={0} y1={-4} x2={0} y2={4} stroke="#13C8E8" strokeWidth={1.5} />
                <line
                  x1={projection.barPx}
                  y1={-4}
                  x2={projection.barPx}
                  y2={4}
                  stroke="#13C8E8"
                  strokeWidth={1.5}
                />
                <text
                  x={projection.barPx + 8}
                  y={3}
                  fill="#8194A5"
                  fontSize={9.5}
                  fontFamily="JetBrains Mono, monospace"
                >
                  {projection.barLabel} scale
                </text>
              </g>
            </svg>
          </div>

          {/* Right HUD Readout Panel */}
          <div className="flex flex-col justify-between gap-2.5 rounded border border-[rgba(220,234,242,0.08)] bg-[#0E1722]/75 p-3">
            <div>
              <div className="mb-2 flex items-center justify-between border-b border-[rgba(220,234,242,0.08)] pb-2">
                <span className="inline-flex items-center gap-1.5 font-mono-tech text-[11px] font-semibold uppercase tracking-wider text-[#13C8E8]">
                  <Radio className="h-3.5 w-3.5" aria-hidden="true" />
                  Track HUD
                </span>
                <span className="font-mono-tech text-[10px] text-[#8194A5]">
                  {tracks.length} UAVs · {allWaypoints.length} Fixes
                </span>
              </div>

              {hoveredWp ? (
                <dl className="space-y-1.5 font-mono-tech text-[11px]">
                  <div className="flex justify-between gap-2">
                    <dt className="text-[#8194A5]">Sample</dt>
                    <dd className="font-semibold text-[#DCEAF2]">{hoveredWp.sampleId}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[#8194A5]">Platform</dt>
                    <dd className="text-[#13C8E8]">{hoveredWp.uavId}</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[#8194A5]">Lat / Lon</dt>
                    <dd className="tabular-nums text-[#DCEAF2]">
                      {hoveredWp.lat.toFixed(4)}, {hoveredWp.lon.toFixed(4)}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[#8194A5]">Altitude AGL</dt>
                    <dd className="tabular-nums text-[#DCEAF2]">{hoveredWp.altM.toFixed(1)} m</dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[#8194A5]">Timestamp</dt>
                    <dd className="tabular-nums text-[#8194A5]">
                      {hoveredWp.timestampUtc.replace('T', ' ').slice(0, 19)}Z
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-[#8194A5]">Class</dt>
                    <dd className="truncate text-[#DCEAF2]">{hoveredWp.label}</dd>
                  </div>
                  {hoveredWp.flagCodes.length > 0 ? (
                    <div className="pt-1">
                      <dt className="mb-1 text-[10px] uppercase tracking-wider text-[#E35D5B]">
                        Telemetry / Forensics Flags
                      </dt>
                      <dd className="flex flex-wrap gap-1">
                        {Array.from(new Set(hoveredWp.flagCodes)).map((fc) => (
                          <span
                            key={fc}
                            className="rounded border border-[#E35D5B]/45 bg-[#E35D5B]/12 px-1.5 py-0.5 text-[9.5px] text-[#E35D5B]"
                          >
                            {fc}
                          </span>
                        ))}
                      </dd>
                    </div>
                  ) : (
                    <div className="pt-1">
                      <span className="inline-flex items-center gap-1 rounded border border-[#18C29C]/40 bg-[#18C29C]/12 px-1.5 py-0.5 text-[10px] text-[#18C29C]">
                        <Compass className="h-3 w-3" aria-hidden="true" />
                        KINEMATICS NOMINAL
                      </span>
                    </div>
                  )}
                </dl>
              ) : null}
            </div>

            {hoveredWp ? (
              <button
                type="button"
                onClick={() => onInspectSample(hoveredWp.sampleId)}
                className="w-full rounded border border-[#13C8E8]/45 bg-[#13C8E8]/12 px-2.5 py-1.5 font-mono-tech text-[11px] font-medium text-[#13C8E8] transition-colors hover:bg-[#13C8E8]/22"
              >
                Inspect {hoveredWp.sampleId} in CSI Lab →
              </button>
            ) : null}
          </div>
        </div>
      )}
    </section>
  );
}
