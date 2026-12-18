"""
Patient monitoring orchestration service for HE-04 Remote Patient Monitoring.

Connects patient & vital persistence (database.py) with the Multi-Parameter
Risk Analysis Engine and Smart Alert Management (risk_engine.py).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
from typing import Any, Optional

import pandas as pd

import config
import database
from models.patient import Alert, Patient, RiskAssessment, VitalReading, utc_now_iso
import risk_engine


def register_patient(
    patient_code: str,
    full_name: str,
    age: int,
    gender: str = "Other",
    ward: str = "Sim-Ward-A",
    bed_number: str = "B-01",
    scenario_tag: str = "manual_entry",
    is_simulated: bool = True,
    data_source: str = "SIMULATED_MANUAL",
    notes: str = "",
    db_path: Optional[Path] = None,
) -> Patient:
    """Register a new patient profile after validation."""
    patient = Patient(
        patient_code=patient_code,
        full_name=full_name,
        age=int(age),
        gender=gender,
        ward=ward,
        bed_number=bed_number,
        scenario_tag=scenario_tag,
        is_simulated=is_simulated,
        data_source=data_source,
        notes=notes or "SIMULATED / EDUCATIONAL RECORD ONLY",
    )
    return database.insert_patient(patient, db_path=db_path)


def evaluate_patient_risk_and_alerts(
    patient_id: int,
    reading_id: Optional[int] = None,
    thresholds: Optional[dict[str, dict[str, Any]]] = None,
    risk_config: Optional[dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Run risk engine on a patient's chronological readings, persist the
    RiskAssessment, and apply Smart Alert Management (deduplication,
    cooldown suppression, escalation, and recovery resolution).
    """
    patient = database.get_patient(patient_id, db_path=db_path)
    if not patient:
        raise ValueError(f"Patient with id={patient_id} does not exist.")

    all_readings = database.list_vital_readings(
        patient_id=patient_id, ascending=True, db_path=db_path
    )
    if not all_readings:
        raise ValueError(f"No vital readings found for patient id={patient_id}.")

    if reading_id is not None:
        sliced: list[VitalReading] = []
        found = False
        for item in all_readings:
            sliced.append(item)
            if item.id == reading_id:
                found = True
                break
        if not found:
            raise ValueError(
                f"Vital reading id={reading_id} does not belong to patient id={patient_id}."
            )
        target_readings = sliced
    else:
        target_readings = all_readings

    target_reading = target_readings[-1]
    assessment_result = risk_engine.assess_patient_risk(
        target_readings, thresholds=thresholds, risk_config=risk_config
    )

    assessment_model = risk_engine.build_risk_assessment_model(
        patient_id=patient_id,
        reading_id=target_reading.id,
        assessment_result=assessment_result,
        is_simulated=patient.is_simulated,
    )
    saved_assessment = database.insert_risk_assessment(
        assessment_model, db_path=db_path
    )

    recent_alerts = database.list_alerts(
        patient_id=patient_id, include_suppressed=True, db_path=db_path
    )
    decision = risk_engine.evaluate_alert_decision(
        patient_id=patient_id,
        assessment_result=assessment_result,
        recent_alerts=recent_alerts,
        reading_id=target_reading.id,
        assessment_id=saved_assessment.id,
        event_time=target_reading.recorded_at,
        risk_config=risk_config,
    )

    if decision["resolve_alert_ids"]:
        database.resolve_alerts(decision["resolve_alert_ids"], db_path=db_path)

    saved_alert: Optional[Alert] = None
    if decision["alert"] is not None:
        alert_obj: Alert = decision["alert"]
        alert_obj.is_simulated = patient.is_simulated
        saved_alert = database.insert_alert(alert_obj, db_path=db_path)

    return {
        "assessment": saved_assessment,
        "assessment_detail": assessment_result,
        "alert": saved_alert,
        "alert_decision": decision,
    }


def record_vital_reading(
    patient_id: int,
    heart_rate: float,
    spo2: float,
    systolic_bp: float,
    diastolic_bp: float,
    temperature: float,
    respiratory_rate: float,
    recorded_at: Optional[str] = None,
    is_simulated: bool = True,
    data_source: str = "SIMULATED_MANUAL",
    notes: str = "",
    auto_assess: bool = True,
    thresholds: Optional[dict[str, dict[str, Any]]] = None,
    risk_config: Optional[dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> VitalReading:
    """
    Validate and store a vital sign reading, and optionally run the risk engine
    and smart alert management immediately.
    """
    patient = database.get_patient(patient_id, db_path=db_path)
    if not patient:
        raise ValueError(f"Patient with id={patient_id} does not exist.")

    reading = VitalReading(
        patient_id=patient_id,
        heart_rate=float(heart_rate),
        spo2=float(spo2),
        systolic_bp=float(systolic_bp),
        diastolic_bp=float(diastolic_bp),
        temperature=float(temperature),
        respiratory_rate=float(respiratory_rate),
        recorded_at=recorded_at or utc_now_iso(),
        is_simulated=is_simulated,
        data_source=data_source,
        notes=notes or "SIMULATED / EDUCATIONAL READING ONLY",
    )
    saved_reading = database.insert_vital_reading(reading, db_path=db_path)

    if auto_assess:
        evaluate_patient_risk_and_alerts(
            patient_id=patient_id,
            reading_id=saved_reading.id,
            thresholds=thresholds,
            risk_config=risk_config,
            db_path=db_path,
        )

    return saved_reading


def evaluate_all_patient_histories(
    reset_existing: bool = True,
    thresholds: Optional[dict[str, dict[str, Any]]] = None,
    risk_config: Optional[dict[str, Any]] = None,
    db_path: Optional[Path] = None,
) -> dict[str, int]:
    """
    Replay chronological readings for every patient in the database through
    the risk engine and smart alert manager.
    """
    if reset_existing:
        with database.db_session(db_path) as conn:
            conn.execute("DELETE FROM alerts;")
            conn.execute("DELETE FROM risk_assessments;")

    patients = database.list_patients(db_path=db_path)
    assessed_count = 0
    active_alerts_created = 0
    suppressed_alerts_created = 0

    for patient in patients:
        readings = database.list_vital_readings(
            patient.id, ascending=True, db_path=db_path
        )
        for reading in readings:
            outcome = evaluate_patient_risk_and_alerts(
                patient_id=patient.id,
                reading_id=reading.id,
                thresholds=thresholds,
                risk_config=risk_config,
                db_path=db_path,
            )
            assessed_count += 1
            alert = outcome["alert"]
            if alert is not None:
                if alert.is_suppressed:
                    suppressed_alerts_created += 1
                elif alert.status == "Active":
                    active_alerts_created += 1

    return {
        "patients_processed": len(patients),
        "assessments_created": assessed_count,
        "active_alerts_created": active_alerts_created,
        "suppressed_alerts_created": suppressed_alerts_created,
    }


def acknowledge_patient_alert(
    alert_id: int,
    acknowledged_by: str = "Monitoring Operator",
    db_path: Optional[Path] = None,
) -> Optional[Alert]:
    """Acknowledge an alert by ID."""
    return database.acknowledge_alert(
        alert_id=alert_id, acknowledged_by=acknowledged_by, db_path=db_path
    )


def get_patient_overview(
    patient_id: int, db_path: Optional[Path] = None
) -> Optional[dict[str, Any]]:
    """Return patient profile, vitals, risk assessments, live trend breakdown, and alerts."""
    patient = database.get_patient(patient_id, db_path=db_path)
    if not patient:
        return None
    readings = database.list_vital_readings(
        patient_id=patient_id, ascending=True, db_path=db_path
    )
    latest_reading = readings[-1] if readings else None
    latest_assessment = database.get_latest_risk_assessment(
        patient_id=patient_id, db_path=db_path
    )
    assessment_history = database.list_risk_assessments(
        patient_id=patient_id, limit=20, db_path=db_path
    )
    active_alerts = database.list_alerts(
        patient_id=patient_id, status="Active", include_suppressed=False, db_path=db_path
    )
    alert_history = database.list_alerts(
        patient_id=patient_id, include_suppressed=True, limit=30, db_path=db_path
    )

    live_analysis = (
        risk_engine.assess_patient_risk(readings) if readings else None
    )

    return {
        "patient": patient,
        "latest_reading": latest_reading,
        "readings_count": len(readings),
        "readings": readings,
        "latest_assessment": latest_assessment,
        "assessment_history": assessment_history,
        "live_analysis": live_analysis,
        "active_alerts": active_alerts,
        "alert_history": alert_history,
    }


def list_patients_with_latest_vitals(
    search: Optional[str] = None,
    scenario_tag: Optional[str] = None,
    priority_filter: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """List patients enriched with latest vitals, risk assessments, and active alert count."""
    patients = database.list_patients(
        search=search, scenario_tag=scenario_tag, db_path=db_path
    )
    results: list[dict[str, Any]] = []
    for patient in patients:
        latest_reading = database.get_latest_vital_reading(
            patient.id, db_path=db_path
        )
        latest_assessment = database.get_latest_risk_assessment(
            patient.id, db_path=db_path
        )
        if priority_filter:
            current_priority = (
                latest_assessment.priority_level if latest_assessment else "Low"
            )
            if current_priority.lower() != priority_filter.strip().lower():
                continue

        active_alerts = database.list_alerts(
            patient_id=patient.id, status="Active", include_suppressed=False, db_path=db_path
        )
        results.append(
            {
                "patient": patient,
                "latest_reading": latest_reading,
                "latest_assessment": latest_assessment,
                "active_alert_count": len(active_alerts),
            }
        )
    return results


def get_dashboard_summary(db_path: Optional[Path] = None) -> dict[str, Any]:
    """Compute top-level dashboard counts for patients, priorities, and alerts."""
    patients = list_patients_with_latest_vitals(db_path=db_path)
    low_count = 0
    medium_count = 0
    high_count = 0

    for entry in patients:
        assessment = entry["latest_assessment"]
        level = assessment.priority_level if assessment else "Low"
        if level == "High":
            high_count += 1
        elif level == "Medium":
            medium_count += 1
        else:
            low_count += 1

    all_alerts = database.list_alerts(include_suppressed=True, db_path=db_path)
    active_alerts = [a for a in all_alerts if a.status == "Active"]
    acknowledged_alerts = [a for a in all_alerts if a.status == "Acknowledged"]
    suppressed_alerts = [a for a in all_alerts if a.is_suppressed]
    resolved_alerts = [a for a in all_alerts if a.status == "Resolved"]

    return {
        "total_patients": len(patients),
        "normal_low_count": low_count,
        "medium_priority_count": medium_count,
        "high_priority_count": high_count,
        "active_alerts_count": len(active_alerts),
        "acknowledged_alerts_count": len(acknowledged_alerts),
        "suppressed_alerts_count": len(suppressed_alerts),
        "resolved_alerts_count": len(resolved_alerts),
        "total_alerts_logged": len(all_alerts),
    }


def _clamp_vital(key: str, value: float) -> float:
    """Clamp generated vital value within valid physical bounds."""
    bounds = config.VITAL_THRESHOLDS[key]
    return max(float(bounds["min_valid"]), min(float(bounds["max_valid"]), value))


def generate_next_simulated_reading(
    patient_id: int,
    scenario_override: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Generate and persist the next simulated 30-minute vital reading for a patient,
    immediately evaluating risk and smart alerts.
    """
    patient = database.get_patient(patient_id, db_path=db_path)
    if not patient:
        raise ValueError(f"Patient with id={patient_id} does not exist.")

    latest = database.get_latest_vital_reading(patient_id, db_path=db_path)
    scenario = (scenario_override or patient.scenario_tag or "normal").strip()
    rng = random.Random()

    if latest is not None:
        parsed = pd.to_datetime(latest.recorded_at, utc=True, errors="coerce")
        base_dt = (
            parsed.to_pydatetime()
            if pd.notna(parsed)
            else datetime.now(timezone.utc)
        )
        next_ts = (base_dt + timedelta(minutes=30)).replace(microsecond=0).isoformat()
        hr, spo2, sbp, dbp, temp, rr = (
            latest.heart_rate,
            latest.spo2,
            latest.systolic_bp,
            latest.diastolic_bp,
            latest.temperature,
            latest.respiratory_rate,
        )
    else:
        next_ts = utc_now_iso()
        hr, spo2, sbp, dbp, temp, rr = 76.0, 98.0, 118.0, 76.0, 36.8, 16.0

    if scenario == "gradual_deterioration":
        hr += rng.uniform(2.5, 5.0)
        spo2 -= rng.uniform(0.5, 1.2)
        sbp -= rng.uniform(2.0, 4.0)
        dbp -= rng.uniform(1.0, 2.5)
        temp += rng.uniform(0.1, 0.25)
        rr += rng.uniform(0.8, 1.8)
    elif scenario == "multi_abnormal":
        hr = max(118.0, hr + rng.uniform(-3.0, 4.0))
        spo2 = min(90.0, spo2 + rng.uniform(-0.8, 0.5))
        sbp = min(92.0, sbp + rng.uniform(-3.0, 2.0))
        dbp = min(58.0, dbp + rng.uniform(-2.0, 2.0))
        temp = max(38.6, temp + rng.uniform(-0.1, 0.2))
        rr = max(25.0, rr + rng.uniform(-1.0, 1.5))
    elif scenario == "recovery":
        hr = hr + (76.0 - hr) * 0.3 + rng.uniform(-1.5, 1.5)
        spo2 = spo2 + (98.0 - spo2) * 0.3 + rng.uniform(-0.3, 0.4)
        sbp = sbp + (118.0 - sbp) * 0.25 + rng.uniform(-2.0, 2.0)
        dbp = dbp + (76.0 - dbp) * 0.25 + rng.uniform(-1.5, 1.5)
        temp = temp + (36.8 - temp) * 0.3 + rng.uniform(-0.1, 0.1)
        rr = rr + (16.0 - rr) * 0.3 + rng.uniform(-0.6, 0.6)
    elif scenario == "temporary_variation":
        # Alternate between isolated mild HR blip and baseline return
        if hr <= 100:
            hr = 106.0 + rng.uniform(0.0, 2.5)
        else:
            hr = 76.0 + rng.uniform(-2.0, 2.0)
        spo2 = 97.6 + rng.uniform(-0.4, 0.6)
        sbp = 119.0 + rng.uniform(-3.0, 3.0)
        dbp = 77.0 + rng.uniform(-2.0, 2.0)
        temp = 36.8 + rng.uniform(-0.15, 0.15)
        rr = 16.0 + rng.uniform(-1.0, 1.0)
    else:
        # Normal / manual_entry baseline step
        hr = 75.0 + rng.uniform(-4.0, 4.0)
        spo2 = 98.0 + rng.uniform(-0.6, 0.6)
        sbp = 118.0 + rng.uniform(-4.0, 4.0)
        dbp = 76.0 + rng.uniform(-3.0, 3.0)
        temp = 36.8 + rng.uniform(-0.15, 0.15)
        rr = 16.0 + rng.uniform(-1.0, 1.0)

    sbp_val = round(_clamp_vital("systolic_bp", sbp), 1)
    dbp_val = round(_clamp_vital("diastolic_bp", dbp), 1)
    if sbp_val <= dbp_val:
        dbp_val = round(max(40.0, sbp_val - 20.0), 1)

    saved_reading = record_vital_reading(
        patient_id=patient_id,
        heart_rate=round(_clamp_vital("heart_rate", hr), 1),
        spo2=round(_clamp_vital("spo2", spo2), 1),
        systolic_bp=sbp_val,
        diastolic_bp=dbp_val,
        temperature=round(_clamp_vital("temperature", temp), 2),
        respiratory_rate=round(_clamp_vital("respiratory_rate", rr), 1),
        recorded_at=next_ts,
        is_simulated=True,
        data_source="SIMULATED_LIVE_STEP",
        notes=f"SIMULATED LIVE STEP [{scenario}] - Educational prototype data only.",
        auto_assess=True,
        db_path=db_path,
    )
    latest_assessment = database.get_latest_risk_assessment(
        patient_id=patient_id, db_path=db_path
    )
    active_alerts = database.list_alerts(
        patient_id=patient_id, status="Active", include_suppressed=False, db_path=db_path
    )
    return {
        "reading": saved_reading,
        "latest_assessment": latest_assessment,
        "active_alerts": active_alerts,
    }


def get_patient_chart_payload(
    patient_id: int, db_path: Optional[Path] = None
) -> Optional[dict[str, Any]]:
    """Build Chart.js-ready time-series arrays and threshold metadata for a patient."""
    patient = database.get_patient(patient_id, db_path=db_path)
    if not patient:
        return None

    readings = database.list_vital_readings(
        patient_id=patient_id, ascending=True, db_path=db_path
    )
    assessments = database.list_risk_assessments(
        patient_id=patient_id, limit=None, db_path=db_path
    )
    assessment_by_reading = {a.reading_id: a for a in assessments}

    labels: list[str] = []
    iso_timestamps: list[str] = []
    heart_rate: list[float] = []
    spo2: list[float] = []
    systolic_bp: list[float] = []
    diastolic_bp: list[float] = []
    temperature: list[float] = []
    respiratory_rate: list[float] = []
    risk_scores: list[Optional[float]] = []
    priorities: list[str] = []

    for r in readings:
        parsed = pd.to_datetime(r.recorded_at, utc=True, errors="coerce")
        label = (
            parsed.strftime("%m-%d %H:%M")
            if pd.notna(parsed)
            else str(r.recorded_at)[:16]
        )
        labels.append(label)
        iso_timestamps.append(r.recorded_at)
        heart_rate.append(r.heart_rate)
        spo2.append(r.spo2)
        systolic_bp.append(r.systolic_bp)
        diastolic_bp.append(r.diastolic_bp)
        temperature.append(r.temperature)
        respiratory_rate.append(r.respiratory_rate)

        matched = assessment_by_reading.get(r.id)
        risk_scores.append(matched.risk_score if matched else None)
        priorities.append(matched.priority_level if matched else "Low")

    return {
        "patient_id": patient.id,
        "patient_code": patient.patient_code,
        "full_name": patient.full_name,
        "is_simulated": patient.is_simulated,
        "data_label": "Simulated Educational Telemetry",
        "labels": labels,
        "timestamps": iso_timestamps,
        "series": {
            "heart_rate": heart_rate,
            "spo2": spo2,
            "systolic_bp": systolic_bp,
            "diastolic_bp": diastolic_bp,
            "temperature": temperature,
            "respiratory_rate": respiratory_rate,
            "risk_scores": risk_scores,
            "priorities": priorities,
        },
        "thresholds": config.VITAL_THRESHOLDS,
        "risk_cutoffs": {
            "medium": config.RISK_CONFIG["medium_priority_score"],
            "high": config.RISK_CONFIG["high_priority_score"],
        },
    }


def generate_patient_monitoring_report(
    patient_id: int, db_path: Optional[Path] = None
) -> Optional[dict[str, Any]]:
    """Compute Pandas summary statistics and monitoring report data for a patient."""
    overview = get_patient_overview(patient_id, db_path=db_path)
    if not overview:
        return None

    df = database.get_vitals_dataframe(patient_id=patient_id, db_path=db_path)
    vital_stats: list[dict[str, Any]] = []
    for key in risk_engine.VITAL_KEYS:
        meta = config.VITAL_THRESHOLDS[key]
        if not df.empty and key in df.columns and df[key].dropna().size > 0:
            s = df[key].dropna()
            vital_stats.append(
                {
                    "key": key,
                    "label": meta["label"],
                    "unit": meta["unit"],
                    "normal_band": f"{meta['normal_min']} – {meta['normal_max']}",
                    "min": round(float(s.min()), 2),
                    "max": round(float(s.max()), 2),
                    "avg": round(float(s.mean()), 2),
                    "latest": round(float(s.iloc[-1]), 2),
                }
            )
        else:
            vital_stats.append(
                {
                    "key": key,
                    "label": meta["label"],
                    "unit": meta["unit"],
                    "normal_band": f"{meta['normal_min']} – {meta['normal_max']}",
                    "min": None,
                    "max": None,
                    "avg": None,
                    "latest": None,
                }
            )

    return {
        **overview,
        "vital_stats": vital_stats,
        "generated_at": utc_now_iso(),
        "disclaimer": config.SAFETY_DISCLAIMER,
    }


def save_cohort_markdown_report(
    output_dir: Optional[Path] = None, db_path: Optional[Path] = None
) -> Path:
    """Save a Markdown monitoring summary report into the reports/ directory."""
    target_dir = Path(output_dir) if output_dir else config.REPORTS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    report_path = target_dir / "monitoring_summary_report.md"

    summary = get_dashboard_summary(db_path=db_path)
    patients = list_patients_with_latest_vitals(db_path=db_path)
    alerts = database.list_alerts_with_patient(
        include_suppressed=False, limit=25, db_path=db_path
    )

    lines = [
        "# HE-04 Remote Patient Monitoring Summary Report",
        "",
        f"> **Safety Disclaimer:** {config.SAFETY_DISCLAIMER}",
        f"> **Generated At:** {utc_now_iso()}",
        "",
        "## Cohort Summary",
        f"- **Total Monitored Patients (Simulated):** {summary['total_patients']}",
        f"- **Low Priority (Normal):** {summary['normal_low_count']}",
        f"- **Medium Priority:** {summary['medium_priority_count']}",
        f"- **High Priority:** {summary['high_priority_count']}",
        f"- **Active Alerts:** {summary['active_alerts_count']}",
        f"- **Acknowledged Alerts:** {summary['acknowledged_alerts_count']}",
        f"- **Suppressed Duplicate Alerts:** {summary['suppressed_alerts_count']}",
        f"- **Resolved Alerts:** {summary['resolved_alerts_count']}",
        "",
        "## Patient Risk Overview",
        "| Code | Name | Ward | Scenario | HR | SpO2 | BP | Temp | RR | Score | Priority |",
        "|---|---|---|---|---:|---:|---|---:|---:|---:|---|",
    ]
    for entry in patients:
        p = entry["patient"]
        r = entry["latest_reading"]
        a = entry["latest_assessment"]
        if r:
            bp = f"{r.systolic_bp:.0f}/{r.diastolic_bp:.0f}"
            hr, spo2, temp, rr = f"{r.heart_rate:.1f}", f"{r.spo2:.1f}%", f"{r.temperature:.2f}", f"{r.respiratory_rate:.1f}"
        else:
            bp, hr, spo2, temp, rr = "-", "-", "-", "-", "-"
        score = f"{a.risk_score:.2f}" if a else "0.00"
        prio = a.priority_level if a else "Low"
        lines.append(
            f"| {p.patient_code} | {p.full_name} | {p.ward} | {p.scenario_tag} | {hr} | {spo2} | {bp} | {temp} | {rr} | {score} | {prio} |"
        )

    lines.extend(["", "## Recent Non-Suppressed Alerts"])
    if not alerts:
        lines.append("_No non-suppressed alerts recorded._")
    else:
        for al in alerts:
            lines.append(
                f"- **[{al['severity']}] {al['patient_code']}** ({al['status']} @ {al['created_at']}): {al['title']} — {al['message']}"
            )

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path
