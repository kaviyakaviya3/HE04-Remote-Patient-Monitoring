"""
Phase 2 Tests: SQLite Schema, Patient/Vital CRUD, Constraints, and Simulated Data Generator.
"""

from datetime import datetime, timezone
import sqlite3
from pathlib import Path

import pytest

from app import create_app
import database
from models import Alert, Patient, RiskAssessment, VitalReading
import monitoring
import sample_data


@pytest.fixture()
def temp_db(tmp_path: Path) -> Path:
    """Provide an isolated temporary SQLite database path per test."""
    db_file = tmp_path / "test_rpm.db"
    database.init_db(db_file)
    return db_file


def test_schema_tables_and_foreign_keys(temp_db: Path) -> None:
    with database.db_session(temp_db) as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        fk_status = conn.execute("PRAGMA foreign_keys;").fetchone()[0]

    assert {"patients", "vital_readings", "risk_assessments", "alerts"}.issubset(
        tables
    )
    assert fk_status == 1


def test_patient_crud_and_unique_constraints(temp_db: Path) -> None:
    p1 = monitoring.register_patient(
        patient_code="SIM-TEST-001",
        full_name="Fictional Test One",
        age=45,
        gender="Male",
        ward="Sim-Ward-A",
        bed_number="A-01",
        db_path=temp_db,
    )
    assert p1.id is not None
    assert p1.is_simulated is True

    fetched_by_id = database.get_patient(p1.id, db_path=temp_db)
    fetched_by_code = database.get_patient_by_code("SIM-TEST-001", db_path=temp_db)
    assert fetched_by_id is not None
    assert fetched_by_code is not None
    assert fetched_by_id.full_name == "Fictional Test One"

    # Duplicate patient_code must fail
    with pytest.raises(sqlite3.IntegrityError):
        monitoring.register_patient(
            patient_code="SIM-TEST-001",
            full_name="Duplicate Code",
            age=30,
            gender="Female",
            db_path=temp_db,
        )

    updated = database.update_patient(
        p1.id, {"ward": "Sim-StepDown", "age": 46}, db_path=temp_db
    )
    assert updated is not None
    assert updated.ward == "Sim-StepDown"
    assert updated.age == 46

    listed = database.list_patients(search="Fictional", db_path=temp_db)
    assert len(listed) == 1

    assert database.delete_patient(p1.id, db_path=temp_db) is True
    assert database.get_patient(p1.id, db_path=temp_db) is None


def test_vital_reading_validation_and_cascade_delete(temp_db: Path) -> None:
    patient = monitoring.register_patient(
        patient_code="SIM-TEST-002",
        full_name="Fictional Test Two",
        age=55,
        gender="Female",
        db_path=temp_db,
    )

    r1 = monitoring.record_vital_reading(
        patient_id=patient.id,
        heart_rate=78,
        spo2=98,
        systolic_bp=120,
        diastolic_bp=78,
        temperature=36.8,
        respiratory_rate=16,
        recorded_at="2026-12-16T08:00:00+00:00",
        db_path=temp_db,
    )
    r2 = monitoring.record_vital_reading(
        patient_id=patient.id,
        heart_rate=84,
        spo2=97,
        systolic_bp=124,
        diastolic_bp=80,
        temperature=37.0,
        respiratory_rate=17,
        recorded_at="2026-12-16T08:30:00+00:00",
        db_path=temp_db,
    )

    readings = database.list_vital_readings(patient.id, ascending=True, db_path=temp_db)
    assert [r.id for r in readings] == [r1.id, r2.id]
    latest = database.get_latest_vital_reading(patient.id, db_path=temp_db)
    assert latest is not None
    assert latest.id == r2.id

    # Invalid SpO2 (>100) and invalid BP (systolic <= diastolic) must raise ValueError
    with pytest.raises(ValueError):
        monitoring.record_vital_reading(
            patient_id=patient.id,
            heart_rate=80,
            spo2=105,
            systolic_bp=120,
            diastolic_bp=80,
            temperature=37.0,
            respiratory_rate=16,
            db_path=temp_db,
        )

    with pytest.raises(ValueError):
        monitoring.record_vital_reading(
            patient_id=patient.id,
            heart_rate=80,
            spo2=97,
            systolic_bp=75,
            diastolic_bp=80,
            temperature=37.0,
            respiratory_rate=16,
            db_path=temp_db,
        )

    # SQLite CHECK constraint enforcement even if bypassing model.validate()
    with pytest.raises(sqlite3.IntegrityError):
        with database.db_session(temp_db) as conn:
            conn.execute(
                """
                INSERT INTO vital_readings (
                    patient_id, heart_rate, spo2, systolic_bp, diastolic_bp,
                    temperature, respiratory_rate, recorded_at,
                    is_simulated, data_source, notes, created_at
                )
                VALUES (?, 80, 120, 120, 80, 37.0, 16, '2026-12-16T09:00:00+00:00', 1, 'TEST', '', '2026-12-16T09:00:00+00:00')
                """,
                (patient.id,),
            )

    # Risk assessment & alert linkage + cascade delete
    assessment = database.insert_risk_assessment(
        RiskAssessment(
            patient_id=patient.id,
            reading_id=r2.id,
            risk_score=1.0,
            priority_level="Low",
            abnormal_count=0,
            explanation="Baseline test assessment.",
        ),
        db_path=temp_db,
    )
    alert = database.insert_alert(
        Alert(
            patient_id=patient.id,
            reading_id=r2.id,
            assessment_id=assessment.id,
            severity="Low",
            title="Test Notice",
            message="Simulated test alert",
            risk_score=1.0,
        ),
        db_path=temp_db,
    )
    acked = database.acknowledge_alert(alert.id, "Student Tester", db_path=temp_db)
    assert acked is not None
    assert acked.status == "Acknowledged"
    assert acked.acknowledged_by == "Student Tester"

    # Deleting patient cascades to readings, assessments, and alerts
    assert database.delete_patient(patient.id, db_path=temp_db) is True
    stats = database.get_database_stats(db_path=temp_db)
    assert stats == {
        "patients": 0,
        "vital_readings": 0,
        "risk_assessments": 0,
        "alerts": 0,
    }


def test_simulated_data_generator_scenarios_and_labels(
    temp_db: Path, tmp_path: Path
) -> None:
    ref_time = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    summary = sample_data.seed_database(
        db_path=temp_db, reset=True, num_readings=12, seed=42, end_time=ref_time
    )

    assert summary["patients_inserted"] >= 10
    assert summary["readings_inserted"] == summary["patients_inserted"] * 12

    patients = database.list_patients(db_path=temp_db)
    codes = {p.patient_code for p in patients}
    scenarios = {p.scenario_tag for p in patients}
    assert len(codes) == len(patients) >= 10
    assert {
        "normal",
        "temporary_variation",
        "gradual_deterioration",
        "multi_abnormal",
        "recovery",
    }.issubset(scenarios)

    # Every patient and reading must be clearly labeled as simulated
    for p in patients:
        assert p.is_simulated is True
        assert "SIMULATED" in p.data_source
        assert "SIMULATED" in p.notes

        readings = database.list_vital_readings(p.id, ascending=True, db_path=temp_db)
        assert len(readings) == 12
        for r in readings:
            assert r.is_simulated is True
            assert r.data_source == "SIMULATED_GENERATOR"
            assert "SIMULATED" in r.notes
            assert r.systolic_bp > r.diastolic_bp

        if p.scenario_tag == "gradual_deterioration":
            assert readings[-1].heart_rate > readings[0].heart_rate
            assert readings[-1].spo2 < readings[0].spo2
            assert readings[-1].respiratory_rate > readings[0].respiratory_rate
        elif p.scenario_tag == "recovery":
            assert readings[-1].heart_rate < readings[0].heart_rate
            assert readings[-1].spo2 > readings[0].spo2

    # Idempotent re-seed without reset=True must not duplicate records
    second_summary = sample_data.seed_database(db_path=temp_db, reset=False)
    assert second_summary["patients_inserted"] == 0
    assert second_summary["readings_inserted"] == 0

    # Pandas DataFrame + CSV export verification
    df = database.get_vitals_dataframe(db_path=temp_db)
    assert len(df) == len(patients) * 12
    assert set(
        [
            "heart_rate",
            "spo2",
            "systolic_bp",
            "diastolic_bp",
            "temperature",
            "respiratory_rate",
            "is_simulated",
        ]
    ).issubset(df.columns)

    csv_file = sample_data.export_simulated_csv(
        output_path=tmp_path / "sim_export.csv", db_path=temp_db
    )
    assert csv_file.exists()
    assert csv_file.stat().st_size > 0


def test_flask_health_reports_phase2_stats(temp_db: Path) -> None:
    sample_data.seed_database(db_path=temp_db, reset=True, num_readings=6)
    app = create_app({"DATABASE_PATH": temp_db})
    client = app.test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    payload = resp.get_json()
    assert payload["phase"] == 2
    assert payload["db_stats"]["patients"] >= 10
    assert payload["db_stats"]["vital_readings"] >= 60
