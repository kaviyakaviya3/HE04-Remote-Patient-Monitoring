"""
Explainable Multi-Parameter Risk Analysis Engine & Smart Alert Logic
for HE-04 Remote Patient Monitoring & Early Warning System.

IMPORTANT SAFETY NOTICE:
All scoring weights, vital-sign thresholds, pattern flags, trend rules, and
alert cooldown rules in this module are EDUCATIONAL PROTOTYPE ASSUMPTIONS ONLY.
They are NOT clinically validated, DO NOT provide medical diagnoses or
treatment advice, and MUST NOT substitute for qualified clinician assessment.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Optional, Sequence

import pandas as pd

import config
from models.patient import Alert, RiskAssessment, VitalReading, utc_now_iso


VITAL_KEYS: tuple[str, ...] = (
    "heart_rate",
    "spo2",
    "systolic_bp",
    "diastolic_bp",
    "temperature",
    "respiratory_rate",
)

PRIORITY_LABELS = {
    "Low": "LOW PRIORITY",
    "Medium": "MEDIUM PRIORITY",
    "High": "HIGH PRIORITY",
}


def _is_valid_number(value: Any) -> bool:
    """Return True if value is a finite number (not None or NaN)."""
    if value is None:
        return False
    try:
        num = float(value)
        return not (math.isnan(num) or math.isinf(num))
    except (TypeError, ValueError):
        return False


def _parse_iso_timestamp(ts: Optional[str]) -> Optional[datetime]:
    """Parse an ISO-8601 string safely into a timezone-aware UTC datetime."""
    if not ts:
        return None
    try:
        dt = pd.to_datetime(ts, utc=True, errors="coerce")
        if pd.isna(dt):
            return None
        return dt.to_pydatetime()
    except Exception:
        return None


def score_single_vital(
    key: str,
    value: Any,
    thresholds: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, Any]:
    """
    Score a single vital parameter against configurable prototype bands.

    Returns points in {0, 1, 2, 3}, status label, abnormality flag, and
    numeric deviation distance outside the normal prototype band.
    """
    cfg_map = thresholds or config.VITAL_THRESHOLDS
    cfg = cfg_map[key]
    label = cfg["label"]
    unit = cfg["unit"]

    if not _is_valid_number(value):
        return {
            "key": key,
            "label": label,
            "unit": unit,
            "value": None,
            "points": 0.0,
            "status": "missing",
            "is_abnormal": False,
            "deviation": 0.0,
        }

    num = float(value)
    n_min = float(cfg["normal_min"])
    n_max = float(cfg["normal_max"])
    m_low = float(cfg["mild_low"])
    m_high = float(cfg["mild_high"])
    mod_low = float(cfg["moderate_low"])
    mod_high = float(cfg["moderate_high"])

    if n_min <= num <= n_max:
        points = 0.0
        status = "normal"
        deviation = 0.0
    elif num < n_min:
        deviation = round(n_min - num, 3)
        if num >= m_low:
            points = 1.0
            status = "mild_low"
        elif num >= mod_low:
            points = 2.0
            status = "moderate_low"
        else:
            points = 3.0
            status = "severe_low"
    else:
        deviation = round(num - n_max, 3)
        if num <= m_high:
            points = 1.0
            status = "mild_high"
        elif num <= mod_high:
            points = 2.0
            status = "moderate_high"
        else:
            points = 3.0
            status = "severe_high"

    return {
        "key": key,
        "label": label,
        "unit": unit,
        "value": round(num, 2),
        "points": points,
        "status": status,
        "is_abnormal": points > 0,
        "deviation": deviation,
    }


def prepare_vitals_dataframe(
    readings: Sequence[VitalReading | dict[str, Any]] | pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Normalize input readings into a chronologically sorted Pandas DataFrame.

    Safely handles missing values (NaN), missing timestamps, duplicate timestamps,
    and irregular time intervals.
    """
    if isinstance(readings, pd.DataFrame):
        df = readings.copy()
    else:
        rows = [
            r.to_dict() if isinstance(r, VitalReading) else dict(r)
            for r in readings
        ]
        df = pd.DataFrame(rows)

    if df.empty:
        return df, {
            "reading_count": 0,
            "has_invalid_timestamps": False,
            "duplicate_timestamps": False,
            "irregular_timestamps": False,
            "max_gap_hours": 0.0,
        }

    for key in VITAL_KEYS:
        if key not in df.columns:
            df[key] = float("nan")
        df[key] = pd.to_numeric(df[key], errors="coerce")

    if "recorded_at" not in df.columns:
        df["recorded_at"] = None

    df["_orig_order"] = range(len(df))
    df["_ts"] = pd.to_datetime(df["recorded_at"], utc=True, errors="coerce")

    has_invalid_ts = bool(df["_ts"].isna().any())
    valid_ts_series = df["_ts"].dropna()
    duplicate_ts = bool(valid_ts_series.duplicated().any())

    if not valid_ts_series.empty:
        df = df.sort_values(
            by=["_ts", "_orig_order"],
            ascending=[True, True],
            na_position="last",
            kind="mergesort",
        ).reset_index(drop=True)

    max_gap_hours = 0.0
    irregular_ts = has_invalid_ts or duplicate_ts
    sorted_valid_ts = df["_ts"].dropna()
    if len(sorted_valid_ts) >= 2:
        diffs_hours = sorted_valid_ts.diff().dt.total_seconds().dropna() / 3600.0
        if not diffs_hours.empty:
            max_gap_hours = round(float(diffs_hours.max()), 2)
            positive_diffs = diffs_hours[diffs_hours > 1e-6]
            if len(positive_diffs) >= 2:
                ratio = float(positive_diffs.max() / positive_diffs.min())
                if ratio >= 3.0 or float(positive_diffs.max()) > 4.0:
                    irregular_ts = True
            elif (diffs_hours <= 1e-6).any():
                irregular_ts = True

    ts_meta = {
        "reading_count": len(df),
        "has_invalid_timestamps": has_invalid_ts,
        "duplicate_timestamps": duplicate_ts,
        "irregular_timestamps": irregular_ts,
        "max_gap_hours": max_gap_hours,
    }
    return df, ts_meta


def analyze_trends(
    df: pd.DataFrame,
    ts_meta: dict[str, Any],
    thresholds: Optional[dict[str, dict[str, Any]]] = None,
    risk_config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Analyze sliding-window trends, deltas from previous reading, sudden spikes,
    persistent abnormalities, and recovery trajectories using Pandas.
    """
    cfg_thresholds = thresholds or config.VITAL_THRESHOLDS
    cfg_risk = risk_config or config.RISK_CONFIG
    trend_window = int(cfg_risk.get("trend_window", 5))
    persistence_window = int(cfg_risk.get("persistence_window", 3))
    rapid_deltas = cfg_risk.get("rapid_change_deltas", {})

    if df.empty:
        return {
            "window_size": 0,
            "per_vital": {},
            "worsening_params": [],
            "improving_params": [],
            "sudden_changes": [],
            "persistent_params": [],
            "max_persistence_streak": 0,
            "overall_trend": "stable",
            "irregular_timestamps": False,
            "trend_summary": "No readings available for trend analysis.",
        }

    window_df = df.tail(trend_window).copy()
    persist_df = df.tail(persistence_window).copy()

    per_vital: dict[str, Any] = {}
    worsening_params: list[str] = []
    improving_params: list[str] = []
    sudden_changes: list[str] = []
    persistent_params: list[str] = []
    max_streak = 0

    for key in VITAL_KEYS:
        t_cfg = cfg_thresholds[key]
        band_width = float(t_cfg["normal_max"]) - float(t_cfg["normal_min"])
        significant_dev_shift = max(0.15, band_width * 0.06)

        valid_series = window_df[key].dropna()
        latest_val = float(valid_series.iloc[-1]) if not valid_series.empty else None
        prev_val = float(valid_series.iloc[-2]) if len(valid_series) >= 2 else None
        delta_prev = (
            round(latest_val - prev_val, 3)
            if latest_val is not None and prev_val is not None
            else None
        )

        # Rate of change & window deviation change
        window_change = None
        rate_per_hour = None
        direction = "insufficient_data"

        if len(valid_series) >= 2:
            first_val = float(valid_series.iloc[0])
            window_change = round(latest_val - first_val, 3)

            first_idx = valid_series.index[0]
            last_idx = valid_series.index[-1]
            t_first = window_df.loc[first_idx, "_ts"] if "_ts" in window_df.columns else pd.NaT
            t_last = window_df.loc[last_idx, "_ts"] if "_ts" in window_df.columns else pd.NaT

            if pd.notna(t_first) and pd.notna(t_last):
                elapsed_hours = (t_last - t_first).total_seconds() / 3600.0
                if elapsed_hours > 1e-3:
                    rate_per_hour = round(window_change / elapsed_hours, 3)

            dev_start = score_single_vital(key, first_val, cfg_thresholds)["deviation"]
            dev_end = score_single_vital(key, latest_val, cfg_thresholds)["deviation"]
            dev_diff = dev_end - dev_start

            if dev_diff >= significant_dev_shift:
                direction = "worsening"
                worsening_params.append(key)
            elif dev_diff <= -significant_dev_shift:
                direction = "improving"
                improving_params.append(key)
            else:
                direction = "stable"

        # Sudden change vs previous reading: require at least moderate abnormality
        # (or any abnormal SpO2 drop) so a brief mild single-vital blip isn't misread
        # as acute deterioration.
        sudden_flag = False
        if delta_prev is not None and key in rapid_deltas:
            rapid_thresh = float(rapid_deltas[key])
            latest_score = score_single_vital(key, latest_val, cfg_thresholds)
            if latest_score["points"] >= 2.0 or (
                key == "spo2" and latest_score["is_abnormal"]
            ):
                if key == "spo2" and delta_prev <= rapid_thresh:
                    sudden_flag = True
                elif key in ("systolic_bp", "diastolic_bp") and (
                    delta_prev <= rapid_thresh or delta_prev >= abs(rapid_thresh)
                ):
                    sudden_flag = True
                elif key in ("heart_rate", "respiratory_rate") and delta_prev >= rapid_thresh:
                    sudden_flag = True
                elif key == "temperature" and abs(delta_prev) >= rapid_thresh:
                    sudden_flag = True

        if sudden_flag:
            sudden_changes.append(key)

        # Persistence check over last `persistence_window` readings
        p_series = persist_df[key].dropna()
        abnormal_flags = [
            score_single_vital(key, val, cfg_thresholds)["is_abnormal"]
            for val in p_series.tolist()
        ]
        # Trailing consecutive abnormal streak
        streak = 0
        for flag in reversed(abnormal_flags):
            if flag:
                streak += 1
            else:
                break
        abnormal_in_window = sum(1 for f in abnormal_flags if f)
        if streak >= 2 or abnormal_in_window >= 2:
            persistent_params.append(key)
        max_streak = max(max_streak, streak)

        per_vital[key] = {
            "latest": latest_val,
            "previous": prev_val,
            "delta_prev": delta_prev,
            "window_change": window_change,
            "rate_per_hour": rate_per_hour,
            "direction": direction,
            "sudden_deterioration": sudden_flag,
            "persistence_streak": streak,
            "abnormal_in_window": abnormal_in_window,
        }

    if len(worsening_params) > len(improving_params):
        overall_trend = "worsening"
    elif len(improving_params) > len(worsening_params):
        overall_trend = "improving"
    else:
        overall_trend = "stable"

    summary_parts: list[str] = []
    if worsening_params:
        summary_parts.append("Worsening: " + ", ".join(worsening_params))
    if improving_params:
        summary_parts.append("Improving/Recovery: " + ", ".join(improving_params))
    if sudden_changes:
        summary_parts.append("Sudden change: " + ", ".join(sudden_changes))
    if persistent_params:
        summary_parts.append("Persistent abnormalities: " + ", ".join(persistent_params))
    if ts_meta.get("irregular_timestamps"):
        summary_parts.append(
            f"Irregular timestamps handled (max gap {ts_meta.get('max_gap_hours', 0)}h)"
        )
    if not summary_parts:
        summary_parts.append("Vital trends remain stable within recent window.")

    return {
        "window_size": len(window_df),
        "per_vital": per_vital,
        "worsening_params": worsening_params,
        "improving_params": improving_params,
        "sudden_changes": sudden_changes,
        "persistent_params": persistent_params,
        "max_persistence_streak": max_streak,
        "overall_trend": overall_trend,
        "irregular_timestamps": bool(ts_meta.get("irregular_timestamps", False)),
        "max_gap_hours": ts_meta.get("max_gap_hours", 0.0),
        "trend_summary": " | ".join(summary_parts),
    }


def detect_combined_patterns(
    vital_scores: dict[str, dict[str, Any]],
    trend_info: dict[str, Any],
) -> list[str]:
    """
    Identify combined multi-parameter software warning patterns (non-diagnostic).

    Patterns:
      - RESPIRATORY_CONCERN
      - CIRCULATORY_CONCERN
      - TEMPERATURE_CONCERN
      - MULTI_PARAMETER_DETERIORATION
    """
    flags: list[str] = []

    spo2_s = vital_scores["spo2"]
    rr_s = vital_scores["respiratory_rate"]
    hr_s = vital_scores["heart_rate"]
    sbp_s = vital_scores["systolic_bp"]
    dbp_s = vital_scores["diastolic_bp"]
    temp_s = vital_scores["temperature"]

    worsening_set = set(trend_info.get("worsening_params", []))

    # 1. Respiratory concern: low SpO2 combined with high/abnormal RR, or moderate/severe SpO2 drop
    if (
        (spo2_s["is_abnormal"] and rr_s["is_abnormal"])
        or (spo2_s["points"] >= 2)
        or (
            spo2_s["is_abnormal"]
            and ("spo2" in worsening_set or "respiratory_rate" in worsening_set)
        )
    ):
        flags.append("RESPIRATORY_CONCERN")

    # 2. Circulatory concern: low SBP/DBP with tachycardia, or severe BP shift, or narrow pulse pressure
    pulse_pressure = None
    if sbp_s["value"] is not None and dbp_s["value"] is not None:
        pulse_pressure = sbp_s["value"] - dbp_s["value"]

    low_sbp = sbp_s["status"] in ("mild_low", "moderate_low", "severe_low")
    low_dbp = dbp_s["status"] in ("mild_low", "moderate_low", "severe_low")
    high_hr = hr_s["status"] in ("mild_high", "moderate_high", "severe_high")
    if (
        (low_sbp and (high_hr or low_dbp))
        or sbp_s["points"] >= 2
        or (pulse_pressure is not None and pulse_pressure < 25 and (sbp_s["is_abnormal"] or hr_s["is_abnormal"]))
    ):
        flags.append("CIRCULATORY_CONCERN")

    # 3. Temperature-related concern: fever/hypothermia with elevated HR or RR, or moderate/severe temp
    if (
        (temp_s["is_abnormal"] and (high_hr or rr_s["is_abnormal"]))
        or temp_s["points"] >= 2
    ):
        flags.append("TEMPERATURE_CONCERN")

    # 4. Multi-parameter deterioration: 3+ simultaneous abnormal vitals, or 2+ worsening trends with abnormalities
    abnormal_count = sum(1 for item in vital_scores.values() if item["is_abnormal"])
    if abnormal_count >= 3 or (len(worsening_set) >= 2 and abnormal_count >= 2):
        flags.append("MULTI_PARAMETER_DETERIORATION")

    return flags


def assess_patient_risk(
    readings: Sequence[VitalReading | dict[str, Any]] | pd.DataFrame,
    thresholds: Optional[dict[str, dict[str, Any]]] = None,
    risk_config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Evaluate multi-parameter patient risk from chronological vital readings.

    Combines:
      1. Individual vital scores across all 6 parameters (handling missing values safely).
      2. Combined signal pattern bonuses.
      3. Sliding-window trend, sudden-change, and persistence bonuses.
      4. Recovery trend discount & temporary isolated noise dampening.

    Returns an explainable dictionary (not a clinical diagnosis).
    """
    cfg_thresholds = thresholds or config.VITAL_THRESHOLDS
    cfg_risk = risk_config or config.RISK_CONFIG

    df, ts_meta = prepare_vitals_dataframe(readings)
    if df.empty:
        raise ValueError("Cannot assess patient risk with empty readings.")

    latest_row = df.iloc[-1]
    latest_ts = latest_row.get("recorded_at")
    assessed_at = (
        str(latest_ts)
        if latest_ts is not None and pd.notna(latest_ts) and str(latest_ts).strip()
        else utc_now_iso()
    )

    vital_scores: dict[str, dict[str, Any]] = {}
    abnormal_params: list[str] = []
    missing_params: list[str] = []

    for key in VITAL_KEYS:
        val = latest_row.get(key)
        score_info = score_single_vital(key, val, thresholds=cfg_thresholds)
        vital_scores[key] = score_info
        if score_info["status"] == "missing":
            missing_params.append(key)
        elif score_info["is_abnormal"]:
            abnormal_params.append(key)

    base_score = sum(item["points"] for item in vital_scores.values())
    abnormal_count = len(abnormal_params)

    trend_info = analyze_trends(
        df, ts_meta=ts_meta, thresholds=cfg_thresholds, risk_config=cfg_risk
    )
    pattern_flags = detect_combined_patterns(vital_scores, trend_info)

    pattern_bonuses_cfg = cfg_risk.get("pattern_bonuses", {})
    pattern_bonus = sum(
        float(pattern_bonuses_cfg.get(flag, 1.5)) for flag in pattern_flags
    )

    # Persistence bonus
    persistence_bonus = 0.0
    max_streak = trend_info["max_persistence_streak"]
    if abnormal_count >= 1:
        if max_streak >= 3:
            persistence_bonus = float(cfg_risk.get("persistence_bonus_3", 1.5))
        elif max_streak >= 2 or len(trend_info["persistent_params"]) >= 1:
            persistence_bonus = float(cfg_risk.get("persistence_bonus_2", 1.0))

    # Sudden deterioration bonus
    sudden_count = len(trend_info["sudden_changes"])
    sudden_bonus = (
        min(3.0, sudden_count * float(cfg_risk.get("sudden_change_bonus", 1.5)))
        if sudden_count > 0
        else 0.0
    )

    # Recovery trend discount (only when trajectory is genuinely improving without sudden spikes)
    recovery_discount = 0.0
    if (
        trend_info["overall_trend"] == "improving"
        and not trend_info["worsening_params"]
        and not trend_info["sudden_changes"]
        and base_score > 0
    ):
        recovery_discount = float(cfg_risk.get("recovery_discount", 1.0))

    # Temporary isolated variation / measurement noise dampening
    dampening_applied = 0.0
    if (
        abnormal_count == 1
        and base_score == 1.0
        and not pattern_flags
        and not trend_info["persistent_params"]
        and not trend_info["sudden_changes"]
        and len(trend_info["worsening_params"]) <= 1
    ):
        dampening_applied = float(cfg_risk.get("isolated_mild_dampening", 1.0)) * 0.5

    raw_score = (
        base_score
        + pattern_bonus
        + persistence_bonus
        + sudden_bonus
        - recovery_discount
        - dampening_applied
    )
    final_score = round(max(0.0, raw_score), 2)

    high_cutoff = float(cfg_risk.get("high_priority_score", 8.0))
    medium_cutoff = float(cfg_risk.get("medium_priority_score", 4.0))

    if final_score >= high_cutoff:
        priority_level = "High"
    elif final_score >= medium_cutoff:
        priority_level = "Medium"
    else:
        priority_level = "Low"

    priority_label = PRIORITY_LABELS[priority_level]

    # Build human-readable explanation
    explanation_parts: list[str] = [
        f"Classification: {priority_label} (Prototype Risk Score: {final_score:.2f})."
    ]
    if abnormal_params:
        ab_desc = [
            f"{vital_scores[k]['label']}={vital_scores[k]['value']}{vital_scores[k]['unit']} ({vital_scores[k]['status']})"
            for k in abnormal_params
        ]
        explanation_parts.append("Contributing abnormal vitals: " + "; ".join(ab_desc) + ".")
    else:
        explanation_parts.append("All measured vital parameters are within prototype normal bounds.")

    if pattern_flags:
        explanation_parts.append(
            "Software warning patterns detected: " + ", ".join(pattern_flags) + "."
        )
    if persistence_bonus > 0:
        explanation_parts.append(
            f"Persistent abnormality observed across recent readings (+{persistence_bonus:.1f} pts)."
        )
    if sudden_bonus > 0:
        explanation_parts.append(
            f"Sudden deterioration compared to prior reading in {', '.join(trend_info['sudden_changes'])} (+{sudden_bonus:.1f} pts)."
        )
    if recovery_discount > 0:
        explanation_parts.append(
            f"Recovery / risk-reduction trajectory detected (-{recovery_discount:.1f} pts)."
        )
    if dampening_applied > 0:
        explanation_parts.append(
            "Isolated mild single-parameter variation without persistence; dampened as possible temporary noise."
        )
    if missing_params:
        explanation_parts.append(
            "Missing/unavailable parameters safely skipped: " + ", ".join(missing_params) + "."
        )
    explanation_parts.append(f"Trend: {trend_info['trend_summary']}")
    explanation_parts.append(
        "Note: Educational decision-support prototype score only — not clinically validated."
    )

    return {
        "risk_score": final_score,
        "base_score": round(base_score, 2),
        "priority_level": priority_level,
        "priority_label": priority_label,
        "risk_category": priority_label,
        "abnormal_count": abnormal_count,
        "abnormal_params": abnormal_params,
        "missing_params": missing_params,
        "vital_breakdown": vital_scores,
        "pattern_flags": pattern_flags,
        "pattern_bonus": round(pattern_bonus, 2),
        "persistence_bonus": round(persistence_bonus, 2),
        "sudden_bonus": round(sudden_bonus, 2),
        "recovery_discount": round(recovery_discount, 2),
        "dampening_applied": round(dampening_applied, 2),
        "trend_info": trend_info,
        "trend_summary": trend_info["trend_summary"],
        "explanation": " ".join(explanation_parts),
        "assessed_at": assessed_at,
        "disclaimer": config.SAFETY_DISCLAIMER,
    }


def evaluate_alert_decision(
    patient_id: int,
    assessment_result: dict[str, Any],
    recent_alerts: Sequence[Alert],
    reading_id: Optional[int] = None,
    assessment_id: Optional[int] = None,
    event_time: Optional[str] = None,
    risk_config: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """
    Decide how Smart Alert Management should respond to a RiskAssessment.

    Returns a dictionary:
      - action: 'create_active' | 'create_suppressed' | 'resolve_and_recover' | 'none'
      - alert: Alert instance (if action creates an alert) or None
      - resolve_alert_ids: list[int] of active alerts to mark Resolved upon recovery
      - reason: explanation string
    """
    cfg_risk = risk_config or config.RISK_CONFIG
    cooldown_minutes = float(cfg_risk.get("alert_cooldown_minutes", 45))
    escalation_delta = float(cfg_risk.get("alert_escalation_delta", 3.0))

    priority = assessment_result["priority_level"]
    score = float(assessment_result["risk_score"])
    patterns = assessment_result.get("pattern_flags", [])
    created_at = event_time or assessment_result.get("assessed_at") or utc_now_iso()

    active_alerts = [a for a in recent_alerts if a.status == "Active"]
    non_suppressed = [a for a in recent_alerts if not a.is_suppressed]

    # Case 1: Risk returned to Low Priority
    if priority == "Low":
        if active_alerts:
            return {
                "action": "resolve_and_recover",
                "alert": Alert(
                    patient_id=patient_id,
                    reading_id=reading_id,
                    assessment_id=assessment_id,
                    severity="Low",
                    title="Risk Reduction / Recovery Observed",
                    message=(
                        f"Prototype risk score reduced to {score:.2f} (LOW PRIORITY). "
                        f"{assessment_result.get('trend_summary', '')}"
                    ).strip(),
                    risk_score=score,
                    status="Resolved",
                    is_suppressed=False,
                    suppression_reason="",
                    is_simulated=True,
                    created_at=created_at,
                ),
                "resolve_alert_ids": [a.id for a in active_alerts if a.id is not None],
                "reason": "Patient returned to LOW PRIORITY; resolving active alerts and logging recovery.",
            }
        return {
            "action": "none",
            "alert": None,
            "resolve_alert_ids": [],
            "reason": "LOW PRIORITY with no active alerts; no alarm triggered.",
        }

    # Case 2: Medium or High Priority -> check deduplication & cooldown
    pattern_text = f" Patterns: {', '.join(patterns)}." if patterns else ""
    alert_title = (
        f"{PRIORITY_LABELS[priority]} Early Warning"
        if not patterns
        else f"{PRIORITY_LABELS[priority]}: {', '.join(patterns)}"
    )
    alert_message = (
        f"Score {score:.2f}. Abnormal: {', '.join(assessment_result['abnormal_params']) or 'none'}."
        f"{pattern_text} {assessment_result.get('trend_summary', '')}"
    ).strip()

    last_real_alert = non_suppressed[0] if non_suppressed else None
    if last_real_alert and last_real_alert.status in ("Active", "Acknowledged"):
        now_dt = _parse_iso_timestamp(created_at) or datetime.now(timezone.utc)
        last_dt = _parse_iso_timestamp(last_real_alert.created_at)
        elapsed_minutes = (
            (now_dt - last_dt).total_seconds() / 60.0 if last_dt is not None else 9999.0
        )

        severity_rank = {"Low": 1, "Medium": 2, "High": 3}
        escalated_tier = severity_rank[priority] > severity_rank.get(
            last_real_alert.severity, 1
        )
        worsening_high = (
            priority == "High"
            and (
                escalated_tier
                or score >= float(last_real_alert.risk_score) + escalation_delta
            )
        )

        # Within cooldown window: suppress duplicate unless genuinely worsening High-priority event
        if elapsed_minutes < cooldown_minutes and not worsening_high and not escalated_tier:
            suppression_reason = (
                f"Duplicate {priority} alert suppressed during {cooldown_minutes:.0f}m cooldown "
                f"({elapsed_minutes:.1f}m elapsed since alert #{last_real_alert.id} "
                f"at score {last_real_alert.risk_score:.2f}; current score {score:.2f})."
            )
            return {
                "action": "create_suppressed",
                "alert": Alert(
                    patient_id=patient_id,
                    reading_id=reading_id,
                    assessment_id=assessment_id,
                    severity=priority,
                    title=f"[Suppressed] {alert_title}",
                    message=alert_message,
                    risk_score=score,
                    status="Suppressed",
                    is_suppressed=True,
                    suppression_reason=suppression_reason,
                    is_simulated=True,
                    created_at=created_at,
                ),
                "resolve_alert_ids": [],
                "reason": suppression_reason,
            }

        if worsening_high and elapsed_minutes < cooldown_minutes:
            alert_title = f"[Escalated] {alert_title}"

    return {
        "action": "create_active",
        "alert": Alert(
            patient_id=patient_id,
            reading_id=reading_id,
            assessment_id=assessment_id,
            severity=priority,
            title=alert_title,
            message=alert_message,
            risk_score=score,
            status="Active",
            is_suppressed=False,
            suppression_reason="",
            is_simulated=True,
            created_at=created_at,
        ),
        "resolve_alert_ids": [],
        "reason": f"Generated active {priority} alert (score {score:.2f}).",
    }


def build_risk_assessment_model(
    patient_id: int,
    reading_id: int,
    assessment_result: dict[str, Any],
    is_simulated: bool = True,
) -> RiskAssessment:
    """Convert an assessment dictionary into a persistable RiskAssessment dataclass."""
    return RiskAssessment(
        patient_id=patient_id,
        reading_id=reading_id,
        risk_score=float(assessment_result["risk_score"]),
        priority_level=assessment_result["priority_level"],
        abnormal_count=int(assessment_result["abnormal_count"]),
        abnormal_params=list(assessment_result["abnormal_params"]),
        pattern_flags=list(assessment_result["pattern_flags"]),
        trend_summary=assessment_result["trend_summary"],
        explanation=assessment_result["explanation"],
        is_simulated=is_simulated,
        assessed_at=assessment_result["assessed_at"],
    )
