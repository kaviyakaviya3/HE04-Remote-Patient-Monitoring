"""
Phase 3 Tests: Multi-Parameter Risk Engine, Trend Analysis, and Smart Alert Management.
Uses fictional/simulated data only.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import database
import monitoring
import risk_engine
import sample_data


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    db_file = tmp_path / "test_phase3.db"
    database.init_db(db_file)
    return db_file


def _reading_dict(
    ts: str,
    hr: float = 75.0,
    spo2: float = 98.0,
    sbp: float = 118.0,
    dbp: float = 76.0,
    temp: float = 36.8,
    rr: float = 16.0,
) -> dict:
    return {
        "heart_rate": hr,
        "spo2": spo2,
        "systolic_bp": sbp,
        "diastolic_bp": dbp,
        "temperature": temp,
        "respiratory_rate": rr,
        "recorded_at": ts,
    }


def test_normal_patient_readings() -> None:
    readings = [
        _reading_dict("2026-12-16T08:00:00+00:00"),
        _reading_dict("2026-12-16T08:30:00+00:00", hr=78, spo2=97.5),
        _reading_dict("2026-12-16T09:00:00+00:00", hr=74, spo2=98.2),
    ]
    result = risk_engine.assess_patient_risk(readings)
    assert result["priority_level"] == "Low"
    assert result["priority_label"] == "LOW PRIORITY"
    assert result["risk_score"] == 0.0
    assert result["abnormal_count"] == 0
    assert result["pattern_flags"] == []
    assert "Educational decision-support prototype" in result["explanation"]


def test_single_abnormal_parameter_vs_temporary_variation() -> None:
    # Brief isolated mild variation after normal readings should be dampened
    temp_var_readings = [
        _reading_dict("2026-12-16T08:00:00+00:00", hr=74),
        _reading_dict("2026-12-16T08:30:00+00:00", hr=76),
        _reading_dict("2026-12-16T09:00:00+00:00", hr=106),  # mild high (+1) isolated
    ]
    dampened = risk_engine.assess_patient_risk(temp_var_readings)
    assert dampened["priority_level"] == "Low"
    assert dampened["dampening_applied"] > 0
    assert dampened["risk_score"] < 4.0

    # Persistent single severe abnormality (e.g. severe SpO2 drop across 3 readings)
    severe_single = [
        _reading_dict("2026-12-16T08:00:00+00:00", spo2=91),
        _reading_dict("2026-12-16T08:30:00+00:00", spo2=89),
        _reading_dict("2026-12-16T09:00:00+00:00", spo2=86),
    ]
    elevated = risk_engine.assess_patient_risk(severe_single)
    assert elevated["priority_level"] in ("Medium", "High")
    assert "RESPIRATORY_CONCERN" in elevated["pattern_flags"]
    assert elevated["persistence_bonus"] > 0


def test_multiple_abnormal_parameters_and_patterns() -> None:
    readings = [
        _reading_dict("2026-12-16T08:00:00+00:00", hr=112, spo2=91, sbp=94, dbp=58, temp=38.4, rr=24),
        _reading_dict("2026-12-16T08:30:00+00:00", hr=126, spo2=87, sbp=86, dbp=52, temp=39.1, rr=28),
    ]
    result = risk_engine.assess_patient_risk(readings)
    assert result["priority_level"] == "High"
    assert result["priority_label"] == "HIGH PRIORITY"
    assert result["abnormal_count"] >= 5
    assert "RESPIRATORY_CONCERN" in result["pattern_flags"]
    assert "CIRCULATORY_CONCERN" in result["pattern_flags"]
    assert "TEMPERATURE_CONCERN" in result["pattern_flags"]
    assert "MULTI_PARAMETER_DETERIORATION" in result["pattern_flags"]


def test_gradual_deterioration_progression() -> None:
    base = datetime(2026, 12, 16, 6, 0, 0, tzinfo=timezone.utc)
    trajectory = sample_data.generate_patient_trajectory(
        patient_id=1,
        scenario_tag="gradual_deterioration",
        num_readings=12,
        seed=101,
        end_time=base + timedelta(minutes=30 * 11),
    )
    scores = [
        risk_engine.assess_patient_risk(trajectory[: idx + 1])["risk_score"]
        for idx in range(len(trajectory))
    ]
    first_result = risk_engine.assess_patient_risk(trajectory[:2])
    last_result = risk_engine.assess_patient_risk(trajectory)
    assert first_result["priority_level"] == "Low"
    assert last_result["priority_level"] == "High"
    assert scores[-1] > scores[len(scores) // 2] > scores[0]
    assert last_result["trend_info"]["overall_trend"] == "worsening"


def test_sudden_deterioration_detection() -> None:
    readings = [
        _reading_dict("2026-12-16T08:00:00+00:00", hr=74, spo2=98, sbp=120, rr=15),
        _reading_dict("2026-12-16T08:30:00+00:00", hr=76, spo2=98, sbp=118, rr=16),
        _reading_dict("2026-12-16T09:00:00+00:00", hr=124, spo2=90, sbp=88, rr=26),
    ]
    result = risk_engine.assess_patient_risk(readings)
    assert result["sudden_bonus"] > 0
    assert set(["heart_rate", "spo2", "systolic_bp", "respiratory_rate"]).issubset(
        set(result["trend_info"]["sudden_changes"])
    )
    assert result["priority_level"] == "High"


def test_recovery_trend_reduces_score_and_resolves_alerts(temp_db: Path) -> None:
    patient = monitoring.register_patient(
        patient_code="SIM-REC-001",
        full_name="Fictional Recovery Patient",
        age=54,
        gender="Female",
        scenario_tag="recovery",
        db_path=temp_db,
    )
    # Initial high-risk readings trigger active alert
    monitoring.record_vital_reading(
        patient.id, 124, 88, 88, 54, 39.0, 27,
        recorded_at="2026-12-16T08:00:00+00:00",
        db_path=temp_db,
    )
    active_before = database.list_alerts(patient.id, status="Active", db_path=temp_db)
    assert len(active_before) == 1

    # Stepwise improvement back to normal baseline
    monitoring.record_vital_reading(
        patient.id, 102, 93, 102, 66, 37.9, 21,
        recorded_at="2026-12-16T09:00:00+00:00",
        db_path=temp_db,
    )
    monitoring.record_vital_reading(
        patient.id, 78, 98, 118, 76, 36.8, 16,
        recorded_at="2026-12-16T10:00:00+00:00",
        db_path=temp_db,
    )

    overview = monitoring.get_patient_overview(patient.id, db_path=temp_db)
    assert overview["latest_assessment"].priority_level == "Low"
    assert overview["live_analysis"]["trend_info"]["overall_trend"] == "improving"
    assert len(overview["active_alerts"]) == 0
    resolved_alerts = database.list_alerts(patient.id, status="Resolved", db_path=temp_db)
    assert len(resolved_alerts) >= 1


def test_missing_values_and_irregular_timestamps() -> None:
    # Unsorted, duplicate timestamp, invalid timestamp, large gap, and None/NaN vitals
    readings = [
        _reading_dict("2026-12-16T14:00:00+00:00", hr=114, spo2=None, sbp=105, temp=None),
        _reading_dict("2026-12-16T08:00:00+00:00", hr=76, spo2=98, sbp=118, temp=36.8),
        _reading_dict("2026-12-16T08:00:00+00:00", hr=78, spo2=97, sbp=116, temp=36.9),
        _reading_dict("not-a-timestamp", hr=116, spo2=91, sbp=94, temp=38.5),
    ]
    result = risk_engine.assess_patient_risk(readings)
    assert result["trend_info"]["irregular_timestamps"] is True
    assert result["risk_score"] >= 0
    assert result["priority_level"] in ("Low", "Medium", "High")

    # Latest sorted valid timestamp is 14:00 which had spo2=None and temp=None
    # unless NaT sorted last; either way missing values must never raise
    readings_missing_last = [
        _reading_dict("2026-12-16T08:00:00+00:00", hr=76, spo2=98),
        _reading_dict("2026-12-16T14:00:00+00:00", hr=115, spo2=None, temp=None),
    ]
    missing_res = risk_engine.assess_patient_risk(readings_missing_last)
    assert set(missing_res["missing_params"]) == {"spo2", "temperature"}


def test_risk_score_consistency_and_custom_config() -> None:
    mild = [_reading_dict("2026-12-16T08:00:00+00:00", hr=105, rr=22)]
    severe = [_reading_dict("2026-12-16T08:00:00+00:00", hr=136, spo2=84, sbp=78, dbp=48, temp=39.6, rr=30)]

    r1 = risk_engine.assess_patient_risk(mild)
    r2 = risk_engine.assess_patient_risk(mild)
    r_sev = risk_engine.assess_patient_risk(severe)

    assert r1["risk_score"] == r2["risk_score"]
    assert r_sev["risk_score"] > r1["risk_score"]

    # Custom configurable cutoffs change priority mapping cleanly
    strict_cfg = {**risk_engine.config.RISK_CONFIG, "medium_priority_score": 1.0}
    r_strict = risk_engine.assess_patient_risk(mild, risk_config=strict_cfg)
    assert r_strict["priority_level"] in ("Medium", "High")


def test_alert_deduplication_cooldown_and_worsening_escalation(temp_db: Path) -> None:
    patient = monitoring.register_patient(
        patient_code="SIM-ALERT-001",
        full_name="Fictional Alert Patient",
        age=62,
        gender="Male",
        db_path=temp_db,
    )

    # t = 08:00 -> Medium priority -> creates Active alert
    monitoring.record_vital_reading(
        patient.id, 114, 93, 98, 62, 38.3, 22,
        recorded_at="2026-12-16T08:00:00+00:00",
        db_path=temp_db,
    )
    alerts_t1 = database.list_alerts(patient.id, include_suppressed=True, db_path=temp_db)
    assert len(alerts_t1) == 1
    assert alerts_t1[0].status == "Active"
    assert alerts_t1[0].is_suppressed is False

    # t = 08:15 (within 45m cooldown) -> same Medium level -> SUPPRESSED duplicate
    monitoring.record_vital_reading(
        patient.id, 115, 93, 97, 62, 38.3, 22,
        recorded_at="2026-12-16T08:15:00+00:00",
        db_path=temp_db,
    )
    alerts_t2 = database.list_alerts(patient.id, include_suppressed=True, db_path=temp_db)
    assert len(alerts_t2) == 2
    assert alerts_t2[0].is_suppressed is True
    assert alerts_t2[0].status == "Suppressed"

    # t = 08:25 (STILL within cooldown) -> genuine worsening to HIGH PRIORITY -> MUST NOT SUPPRESS
    monitoring.record_vital_reading(
        patient.id, 134, 86, 82, 50, 39.4, 29,
        recorded_at="2026-12-16T08:25:00+00:00",
        db_path=temp_db,
    )
    alerts_t3 = database.list_alerts(patient.id, include_suppressed=False, db_path=temp_db)
    assert len(alerts_t3) == 2
    assert alerts_t3[0].severity == "High"
    assert alerts_t3[0].status == "Active"
    assert "[Escalated]" in alerts_t3[0].title

    # t = 08:40 (within cooldown of High alert, similar score) -> suppressed
    monitoring.record_vital_reading(
        patient.id, 133, 86, 83, 51, 39.4, 29,
        recorded_at="2026-12-16T08:40:00+00:00",
        db_path=temp_db,
    )
    suppressed_all = [
        a for a in database.list_alerts(patient.id, include_suppressed=True, db_path=temp_db)
        if a.is_suppressed
    ]
    assert len(suppressed_all) == 2

    # t = 09:30 (> 45m after 08:25 High alert) -> persistent risk triggers new Active alert
    monitoring.record_vital_reading(
        patient.id, 134, 86, 82, 50, 39.4, 29,
        recorded_at="2026-12-16T09:30:00+00:00",
        db_path=temp_db,
    )
    active_all = database.list_alerts(patient.id, status="Active", include_suppressed=False, db_path=temp_db)
    assert len(active_all) == 3


def test_full_simulated_cohort_evaluation_integration(temp_db: Path) -> None:
    sample_data.seed_database(db_path=temp_db, reset=True, num_readings=12, seed=42)
    eval_summary = monitoring.evaluate_all_patient_histories(db_path=temp_db)
    assert eval_summary["patients_processed"] == 12
    assert eval_summary["assessments_created"] == 144
    assert eval_summary["active_alerts_created"] >= 1
    assert eval_summary["suppressed_alerts_created"] >= 1

    dash = monitoring.get_dashboard_summary(db_path=temp_db)
    assert dash["total_patients"] == 12
    assert dash["high_priority_count"] >= 2
    assert dash["normal_low_count"] >= 3
