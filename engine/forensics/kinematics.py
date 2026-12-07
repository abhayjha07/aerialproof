from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone

from engine.forensics.models import (
    DroneTelemetryFrame,
    FlagSeverity,
    ForensicFlag,
    KinematicsAuditResult,
    KinematicTransition,
)

EARTH_RADIUS_METERS: float = 6_371_000.0


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle Haversine distance in meters using Earth radius 6,371,000 m."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * (math.sin(d_lambda / 2.0) ** 2)
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_METERS * c


def _parse_iso_utc(timestamp_str: str) -> datetime:
    dt = datetime.fromisoformat(timestamp_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def audit_kinematics(
    frames: Sequence[DroneTelemetryFrame],
    *,
    max_horiz_speed_mps: float = 35.0,
    max_vert_speed_mps: float = 15.0,
    max_jump_meters: float = 2500.0,
    min_alt_m: float = 0.0,
    max_alt_m: float = 25_000.0,
) -> KinematicsAuditResult:
    """Validate coordinate/altitude/timestamp bounds and UAV flight kinematic transitions."""
    flags: list[ForensicFlag] = []
    transitions: list[KinematicTransition] = []

    valid_coords_by_frame: dict[str, bool] = {}
    parsed_times: dict[tuple[str, str], datetime] = {}

    # 1. Per-frame physical & temporal bound validation.
    for frame in frames:
        finite_fields = (
            math.isfinite(frame.lat)
            and math.isfinite(frame.lon)
            and math.isfinite(frame.alt_m)
            and math.isfinite(frame.gimbal_pitch_deg)
            and math.isfinite(frame.gimbal_yaw_deg)
            and math.isfinite(frame.gimbal_roll_deg)
            and math.isfinite(frame.shutter_s)
        )
        if not finite_fields:
            valid_coords_by_frame[frame.frame_id] = False
            flags.append(
                ForensicFlag(
                    code="NON_FINITE_TELEMETRY",
                    severity=FlagSeverity.CRITICAL,
                    layer="kinematics",
                    message=f"Frame {frame.frame_id} contains NaN/Inf telemetry values",
                    metrics={"frame_id": frame.frame_id, "uav_id": frame.uav_id},
                )
            )
            continue

        coords_ok = (-90.0 <= frame.lat <= 90.0) and (-180.0 <= frame.lon <= 180.0)
        valid_coords_by_frame[frame.frame_id] = coords_ok
        if not coords_ok:
            flags.append(
                ForensicFlag(
                    code="COORDINATE_OUT_OF_RANGE",
                    severity=FlagSeverity.CRITICAL,
                    layer="kinematics",
                    message=(
                        f"Frame {frame.frame_id} coordinates out of bounds "
                        f"(lat={frame.lat}, lon={frame.lon})"
                    ),
                    metrics={
                        "frame_id": frame.frame_id,
                        "lat": frame.lat,
                        "lon": frame.lon,
                    },
                )
            )

        if frame.alt_m < min_alt_m or frame.alt_m > max_alt_m:
            flags.append(
                ForensicFlag(
                    code="ALTITUDE_OUT_OF_BOUNDS",
                    severity=FlagSeverity.WARNING,
                    layer="kinematics",
                    message=(
                        f"Frame {frame.frame_id} altitude {frame.alt_m:.2f}m outside "
                        f"[{min_alt_m:.1f}, {max_alt_m:.1f}]m"
                    ),
                    metrics={
                        "frame_id": frame.frame_id,
                        "alt_m": frame.alt_m,
                        "min_alt_m": min_alt_m,
                        "max_alt_m": max_alt_m,
                    },
                )
            )

        try:
            parsed_times[(frame.uav_id, frame.frame_id)] = _parse_iso_utc(frame.timestamp_utc)
        except Exception as exc:
            flags.append(
                ForensicFlag(
                    code="INVALID_TIMESTAMP",
                    severity=FlagSeverity.CRITICAL,
                    layer="kinematics",
                    message=f"Frame {frame.frame_id} invalid ISO-8601 timestamp {frame.timestamp_utc!r}: {exc}",
                    metrics={"frame_id": frame.frame_id, "timestamp_utc": frame.timestamp_utc},
                )
            )

    # 2. Group frames per UAV and validate temporal monotonicity & physical speeds.
    by_uav: dict[str, list[DroneTelemetryFrame]] = defaultdict(list)
    for frame in frames:
        by_uav[frame.uav_id].append(frame)

    max_horiz = 0.0
    max_vert = 0.0
    max_jump = 0.0

    for uav_id in sorted(by_uav):
        uav_frames = by_uav[uav_id]
        # Detect any stream-order clock reversals before sorting chronologically.
        stream_flagged_pairs: set[tuple[str, str]] = set()
        for idx in range(1, len(uav_frames)):
            prev_f = uav_frames[idx - 1]
            curr_f = uav_frames[idx]
            t_prev = parsed_times.get((uav_id, prev_f.frame_id))
            t_curr = parsed_times.get((uav_id, curr_f.frame_id))
            if t_prev is not None and t_curr is not None:
                raw_dt = (t_curr - t_prev).total_seconds()
                if raw_dt < 0.0:
                    stream_flagged_pairs.add((prev_f.frame_id, curr_f.frame_id))
                    stream_flagged_pairs.add((curr_f.frame_id, prev_f.frame_id))
                    dist = (
                        haversine_meters(prev_f.lat, prev_f.lon, curr_f.lat, curr_f.lon)
                        if (
                            valid_coords_by_frame.get(prev_f.frame_id, False)
                            and valid_coords_by_frame.get(curr_f.frame_id, False)
                        )
                        else 0.0
                    )
                    transitions.append(
                        KinematicTransition(
                            uav_id=uav_id,
                            from_frame_id=prev_f.frame_id,
                            to_frame_id=curr_f.frame_id,
                            dt_seconds=raw_dt,
                            distance_meters=dist,
                            altitude_delta_meters=curr_f.alt_m - prev_f.alt_m,
                            plausible=False,
                            violation_reasons=["clock_reversal"],
                        )
                    )
                    flags.append(
                        ForensicFlag(
                            code="CLOCK_REVERSAL",
                            severity=FlagSeverity.CRITICAL,
                            layer="kinematics",
                            message=(
                                f"Timestamp clock reversal for {uav_id}: "
                                f"{prev_f.frame_id} -> {curr_f.frame_id} has dt={raw_dt:.3f}s"
                            ),
                            metrics={
                                "uav_id": uav_id,
                                "from_frame_id": prev_f.frame_id,
                                "to_frame_id": curr_f.frame_id,
                                "dt_seconds": raw_dt,
                            },
                        )
                    )

        # Sort chronologically per UAV and check consecutive transitions.
        dated = [
            (parsed_times[(uav_id, f.frame_id)], idx, f)
            for idx, f in enumerate(uav_frames)
            if (uav_id, f.frame_id) in parsed_times
        ]
        dated.sort(key=lambda item: (item[0], item[1]))

        for idx in range(1, len(dated)):
            t1, _, f1 = dated[idx - 1]
            t2, _, f2 = dated[idx]
            dt = (t2 - t1).total_seconds()
            alt_delta = f2.alt_m - f1.alt_m
            both_coords_valid = (
                valid_coords_by_frame.get(f1.frame_id, False)
                and valid_coords_by_frame.get(f2.frame_id, False)
            )
            dist_m = haversine_meters(f1.lat, f1.lon, f2.lat, f2.lon) if both_coords_valid else 0.0

            if dt <= 0.0:
                if f1.frame_id != f2.frame_id and (f1.frame_id, f2.frame_id) not in stream_flagged_pairs:
                    transitions.append(
                        KinematicTransition(
                            uav_id=uav_id,
                            from_frame_id=f1.frame_id,
                            to_frame_id=f2.frame_id,
                            dt_seconds=dt,
                            distance_meters=dist_m,
                            altitude_delta_meters=alt_delta,
                            plausible=False,
                            violation_reasons=["non_monotonic_timestamp"],
                        )
                    )
                    flags.append(
                        ForensicFlag(
                            code="CLOCK_REVERSAL",
                            severity=FlagSeverity.CRITICAL,
                            layer="kinematics",
                            message=(
                                f"Non-increasing timestamp for {uav_id}: "
                                f"{f1.frame_id} -> {f2.frame_id} (dt={dt:.3f}s)"
                            ),
                            metrics={
                                "uav_id": uav_id,
                                "from_frame_id": f1.frame_id,
                                "to_frame_id": f2.frame_id,
                                "dt_seconds": dt,
                                "distance_meters": dist_m,
                            },
                        )
                    )
                continue

            if not both_coords_valid:
                continue

            horiz_speed = dist_m / dt
            vert_speed = abs(alt_delta) / dt
            max_horiz = max(max_horiz, horiz_speed)
            max_vert = max(max_vert, vert_speed)
            max_jump = max(max_jump, dist_m)

            reasons: list[str] = []
            if dist_m > max_jump_meters:
                reasons.append("max_jump_exceeded")
                flags.append(
                    ForensicFlag(
                        code="TELEPORTATION_JUMP",
                        severity=FlagSeverity.CRITICAL,
                        layer="kinematics",
                        message=(
                            f"Implausible spatial jump for {uav_id}: {dist_m:.2f}m in {dt:.2f}s "
                            f"(limit {max_jump_meters:.1f}m)"
                        ),
                        metrics={
                            "uav_id": uav_id,
                            "from_frame_id": f1.frame_id,
                            "to_frame_id": f2.frame_id,
                            "distance_meters": dist_m,
                            "dt_seconds": dt,
                            "horiz_speed_mps": horiz_speed,
                        },
                    )
                )

            if horiz_speed > max_horiz_speed_mps:
                reasons.append("horiz_speed_exceeded")
                flags.append(
                    ForensicFlag(
                        code="IMPLAUSIBLE_HORIZONTAL_SPEED",
                        severity=FlagSeverity.CRITICAL,
                        layer="kinematics",
                        message=(
                            f"Implausible UAV horizontal speed {horiz_speed:.2f} m/s "
                            f"({dist_m:.1f}m / {dt:.2f}s > {max_horiz_speed_mps:.1f} m/s)"
                        ),
                        metrics={
                            "uav_id": uav_id,
                            "from_frame_id": f1.frame_id,
                            "to_frame_id": f2.frame_id,
                            "horiz_speed_mps": horiz_speed,
                            "distance_meters": dist_m,
                            "dt_seconds": dt,
                        },
                    )
                )

            if vert_speed > max_vert_speed_mps:
                reasons.append("vert_speed_exceeded")
                flags.append(
                    ForensicFlag(
                        code="IMPLAUSIBLE_VERTICAL_SPEED",
                        severity=FlagSeverity.WARNING,
                        layer="kinematics",
                        message=(
                            f"Implausible UAV vertical speed {vert_speed:.2f} m/s "
                            f"(|dAlt|={abs(alt_delta):.1f}m / {dt:.2f}s > {max_vert_speed_mps:.1f} m/s)"
                        ),
                        metrics={
                            "uav_id": uav_id,
                            "from_frame_id": f1.frame_id,
                            "to_frame_id": f2.frame_id,
                            "vert_speed_mps": vert_speed,
                            "altitude_delta_meters": alt_delta,
                            "dt_seconds": dt,
                        },
                    )
                )

            transitions.append(
                KinematicTransition(
                    uav_id=uav_id,
                    from_frame_id=f1.frame_id,
                    to_frame_id=f2.frame_id,
                    dt_seconds=dt,
                    distance_meters=dist_m,
                    altitude_delta_meters=alt_delta,
                    horiz_speed_mps=horiz_speed,
                    vert_speed_mps=vert_speed,
                    plausible=(len(reasons) == 0),
                    violation_reasons=reasons,
                )
            )

    has_critical_or_implausible = any(
        f.severity == FlagSeverity.CRITICAL for f in flags
    ) or any(not t.plausible for t in transitions)

    return KinematicsAuditResult(
        valid=(not has_critical_or_implausible and len(flags) == 0),
        frames_checked=len(frames),
        transitions_checked=len(transitions),
        max_observed_horiz_speed_mps=max_horiz,
        max_observed_vert_speed_mps=max_vert,
        max_observed_jump_meters=max_jump,
        transitions=transitions,
        flags=flags,
    )
