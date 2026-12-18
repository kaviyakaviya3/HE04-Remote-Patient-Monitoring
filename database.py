"""
Database management module for HE-04 Remote Patient Monitoring & Early Warning System.

Creates and manages the SQLite relational schema:
  - patients
  - vital_readings
  - risk_assessments
  - alerts

Includes primary keys, foreign keys (with ON DELETE CASCADE / SET NULL),
CHECK constraints, timestamps, indexes, and CRUD/Pandas retrieval utilities.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from typing import Any, Generator, Optional

import pandas as pd

import config
from models.patient import (
    Alert,
    Patient,
    RiskAssessment,
    VitalReading,
    utc_now_iso,
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS patients (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_code TEXT NOT NULL UNIQUE,
    full_name TEXT NOT NULL,
    age INTEGER NOT NULL CHECK (age >= 0 AND age <= 120),
    gender TEXT NOT NULL CHECK (gender IN ('Male', 'Female', 'Other')),
    ward TEXT NOT NULL DEFAULT 'Sim-Ward-A',
    bed_number TEXT NOT NULL DEFAULT 'B-01',
    scenario_tag TEXT NOT NULL DEFAULT 'manual_entry',
    is_simulated INTEGER NOT NULL DEFAULT 1 CHECK (is_simulated IN (0, 1)),
    data_source TEXT NOT NULL DEFAULT 'SIMULATED',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vital_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    heart_rate REAL NOT NULL CHECK (heart_rate >= 20 AND heart_rate <= 240),
    spo2 REAL NOT NULL CHECK (spo2 >= 50 AND spo2 <= 100),
    systolic_bp REAL NOT NULL CHECK (systolic_bp >= 40 AND systolic_bp <= 260),
    diastolic_bp REAL NOT NULL CHECK (diastolic_bp >= 20 AND diastolic_bp <= 160),
    temperature REAL NOT NULL CHECK (temperature >= 30.0 AND temperature <= 43.0),
    respiratory_rate REAL NOT NULL CHECK (respiratory_rate >= 4 AND respiratory_rate <= 60),
    recorded_at TEXT NOT NULL,
    is_simulated INTEGER NOT NULL DEFAULT 1 CHECK (is_simulated IN (0, 1)),
    data_source TEXT NOT NULL DEFAULT 'SIMULATED',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    CHECK (systolic_bp > diastolic_bp),
    FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS risk_assessments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    reading_id INTEGER NOT NULL,
    risk_score REAL NOT NULL CHECK (risk_score >= 0),
    priority_level TEXT NOT NULL CHECK (priority_level IN ('Low', 'Medium', 'High')),
    abnormal_count INTEGER NOT NULL DEFAULT 0 CHECK (abnormal_count >= 0),
    abnormal_params TEXT NOT NULL DEFAULT '[]',
    pattern_flags TEXT NOT NULL DEFAULT '[]',
    trend_summary TEXT NOT NULL DEFAULT '',
    explanation TEXT NOT NULL DEFAULT '',
    is_simulated INTEGER NOT NULL DEFAULT 1 CHECK (is_simulated IN (0, 1)),
    assessed_at TEXT NOT NULL,
    FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE,
    FOREIGN KEY (reading_id) REFERENCES vital_readings(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    reading_id INTEGER,
    assessment_id INTEGER,
    severity TEXT NOT NULL CHECK (severity IN ('Low', 'Medium', 'High')),
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    risk_score REAL NOT NULL DEFAULT 0 CHECK (risk_score >= 0),
    status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Acknowledged', 'Suppressed', 'Resolved')),
    is_suppressed INTEGER NOT NULL DEFAULT 0 CHECK (is_suppressed IN (0, 1)),
    suppression_reason TEXT NOT NULL DEFAULT '',
    acknowledged_by TEXT,
    acknowledged_at TEXT,
    is_simulated INTEGER NOT NULL DEFAULT 1 CHECK (is_simulated IN (0, 1)),
    created_at TEXT NOT NULL,
    FOREIGN KEY (patient_id) REFERENCES patients(id) ON DELETE CASCADE,
    FOREIGN KEY (reading_id) REFERENCES vital_readings(id) ON DELETE SET NULL,
    FOREIGN KEY (assessment_id) REFERENCES risk_assessments(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_vitals_patient_time
    ON vital_readings(patient_id, recorded_at);

CREATE INDEX IF NOT EXISTS idx_assessments_patient_time
    ON risk_assessments(patient_id, assessed_at);

CREATE INDEX IF NOT EXISTS idx_alerts_patient_status
    ON alerts(patient_id, status, created_at);
"""


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """Return a SQLite connection configured with row factory and foreign keys."""
    target = Path(db_path) if db_path else config.DATABASE_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


@contextmanager
def db_session(db_path: Optional[Path] = None) -> Generator[sqlite3.Connection, None, None]:
    """Context manager handling transaction commit/rollback and closing."""
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    """Initialize all SQLite tables and indexes."""
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)


def clear_database(db_path: Optional[Path] = None) -> None:
    """Delete all rows from all tables while keeping schema intact."""
    with db_session(db_path) as conn:
        conn.execute("DELETE FROM alerts;")
        conn.execute("DELETE FROM risk_assessments;")
        conn.execute("DELETE FROM vital_readings;")
        conn.execute("DELETE FROM patients;")


# ---------------------------------------------------------------------------
# Patient CRUD Operations
# ---------------------------------------------------------------------------
def insert_patient(patient: Patient, db_path: Optional[Path] = None) -> Patient:
    """Insert a new patient record and return the persisted Patient with ID."""
    patient.validate()
    now = utc_now_iso()
    created_at = patient.created_at or now
    updated_at = patient.updated_at or now

    with db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO patients (
                patient_code, full_name, age, gender, ward, bed_number,
                scenario_tag, is_simulated, data_source, notes,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                patient.patient_code.strip(),
                patient.full_name.strip(),
                int(patient.age),
                patient.gender,
                patient.ward.strip(),
                patient.bed_number.strip(),
                patient.scenario_tag.strip(),
                1 if patient.is_simulated else 0,
                patient.data_source.strip(),
                patient.notes.strip(),
                created_at,
                updated_at,
            ),
        )
        new_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM patients WHERE id = ?", (new_id,)).fetchone()
        return Patient.from_row(row)


def get_patient(patient_id: int, db_path: Optional[Path] = None) -> Optional[Patient]:
    """Retrieve a single patient by primary key ID."""
    with db_session(db_path) as conn:
        row = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        return Patient.from_row(row) if row else None


def get_patient_by_code(
    patient_code: str, db_path: Optional[Path] = None
) -> Optional[Patient]:
    """Retrieve a single patient by unique patient_code."""
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM patients WHERE patient_code = ?",
            (patient_code.strip(),),
        ).fetchone()
        return Patient.from_row(row) if row else None


def list_patients(
    search: Optional[str] = None,
    scenario_tag: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> list[Patient]:
    """List patients ordered by patient_code, with optional search and scenario filter."""
    query = "SELECT * FROM patients WHERE 1=1"
    params: list[Any] = []

    if search:
        like_term = f"%{search.strip()}%"
        query += " AND (patient_code LIKE ? OR full_name LIKE ? OR ward LIKE ?)"
        params.extend([like_term, like_term, like_term])

    if scenario_tag:
        query += " AND scenario_tag = ?"
        params.append(scenario_tag.strip())

    query += " ORDER BY patient_code ASC"

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [Patient.from_row(row) for row in rows]


def update_patient(
    patient_id: int, updates: dict[str, Any], db_path: Optional[Path] = None
) -> Optional[Patient]:
    """Update allowed fields of an existing patient and return the updated record."""
    allowed_fields = {
        "full_name",
        "age",
        "gender",
        "ward",
        "bed_number",
        "scenario_tag",
        "notes",
    }
    filtered = {k: v for k, v in updates.items() if k in allowed_fields}
    if not filtered:
        return get_patient(patient_id, db_path=db_path)

    existing = get_patient(patient_id, db_path=db_path)
    if not existing:
        return None

    candidate = Patient(
        id=existing.id,
        patient_code=existing.patient_code,
        full_name=filtered.get("full_name", existing.full_name),
        age=int(filtered.get("age", existing.age)),
        gender=filtered.get("gender", existing.gender),
        ward=filtered.get("ward", existing.ward),
        bed_number=filtered.get("bed_number", existing.bed_number),
        scenario_tag=filtered.get("scenario_tag", existing.scenario_tag),
        is_simulated=existing.is_simulated,
        data_source=existing.data_source,
        notes=filtered.get("notes", existing.notes),
    )
    candidate.validate()

    filtered["updated_at"] = utc_now_iso()
    assignments = ", ".join(f"{col} = ?" for col in filtered)
    values = list(filtered.values()) + [patient_id]

    with db_session(db_path) as conn:
        conn.execute(f"UPDATE patients SET {assignments} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM patients WHERE id = ?", (patient_id,)).fetchone()
        return Patient.from_row(row) if row else None


def delete_patient(patient_id: int, db_path: Optional[Path] = None) -> bool:
    """Delete a patient by ID (cascades to vital_readings, risk_assessments, alerts)."""
    with db_session(db_path) as conn:
        cursor = conn.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
        return cursor.rowcount > 0


# ---------------------------------------------------------------------------
# Vital Readings Operations
# ---------------------------------------------------------------------------
def insert_vital_reading(
    reading: VitalReading, db_path: Optional[Path] = None
) -> VitalReading:
    """Insert a vital sign reading for an existing patient."""
    reading.validate()
    now = utc_now_iso()
    created_at = reading.created_at or now

    with db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO vital_readings (
                patient_id, heart_rate, spo2, systolic_bp, diastolic_bp,
                temperature, respiratory_rate, recorded_at,
                is_simulated, data_source, notes, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(reading.patient_id),
                float(reading.heart_rate),
                float(reading.spo2),
                float(reading.systolic_bp),
                float(reading.diastolic_bp),
                float(reading.temperature),
                float(reading.respiratory_rate),
                reading.recorded_at,
                1 if reading.is_simulated else 0,
                reading.data_source.strip(),
                reading.notes.strip(),
                created_at,
            ),
        )
        new_id = cursor.lastrowid
        row = conn.execute(
            "SELECT * FROM vital_readings WHERE id = ?", (new_id,)
        ).fetchone()
        return VitalReading.from_row(row)


def get_vital_reading(
    reading_id: int, db_path: Optional[Path] = None
) -> Optional[VitalReading]:
    """Retrieve a single vital reading by ID."""
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM vital_readings WHERE id = ?", (reading_id,)
        ).fetchone()
        return VitalReading.from_row(row) if row else None


def list_vital_readings(
    patient_id: int,
    limit: Optional[int] = None,
    ascending: bool = True,
    db_path: Optional[Path] = None,
) -> list[VitalReading]:
    """List vital readings for a patient ordered by recorded_at."""
    order = "ASC" if ascending else "DESC"
    query = (
        f"SELECT * FROM vital_readings WHERE patient_id = ? "
        f"ORDER BY recorded_at {order}, id {order}"
    )
    params: list[Any] = [patient_id]
    if limit is not None:
        query += " LIMIT ?"
        params.append(int(limit))

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [VitalReading.from_row(row) for row in rows]


def get_latest_vital_reading(
    patient_id: int, db_path: Optional[Path] = None
) -> Optional[VitalReading]:
    """Return the most recent vital reading for a patient."""
    readings = list_vital_readings(
        patient_id=patient_id, limit=1, ascending=False, db_path=db_path
    )
    return readings[0] if readings else None


def get_vitals_dataframe(
    patient_id: Optional[int] = None, db_path: Optional[Path] = None
) -> pd.DataFrame:
    """Load vital readings joined with patient info into a Pandas DataFrame."""
    query = """
        SELECT
            v.id AS reading_id,
            v.patient_id,
            p.patient_code,
            p.full_name,
            p.ward,
            p.scenario_tag,
            v.heart_rate,
            v.spo2,
            v.systolic_bp,
            v.diastolic_bp,
            v.temperature,
            v.respiratory_rate,
            v.recorded_at,
            v.is_simulated,
            v.data_source,
            v.notes
        FROM vital_readings v
        INNER JOIN patients p ON p.id = v.patient_id
    """
    params: list[Any] = []
    if patient_id is not None:
        query += " WHERE v.patient_id = ?"
        params.append(patient_id)
    query += " ORDER BY v.patient_id ASC, v.recorded_at ASC, v.id ASC"

    with db_session(db_path) as conn:
        df = pd.read_sql_query(query, conn, params=params)
    return df


# ---------------------------------------------------------------------------
# Risk Assessment & Alert Operations
# ---------------------------------------------------------------------------
def insert_risk_assessment(
    assessment: RiskAssessment, db_path: Optional[Path] = None
) -> RiskAssessment:
    """Persist a RiskAssessment record linked to a patient and vital reading."""
    assessment.validate()
    assessed_at = assessment.assessed_at or utc_now_iso()

    with db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO risk_assessments (
                patient_id, reading_id, risk_score, priority_level,
                abnormal_count, abnormal_params, pattern_flags,
                trend_summary, explanation, is_simulated, assessed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(assessment.patient_id),
                int(assessment.reading_id),
                float(assessment.risk_score),
                assessment.priority_level,
                int(assessment.abnormal_count),
                json.dumps(assessment.abnormal_params),
                json.dumps(assessment.pattern_flags),
                assessment.trend_summary,
                assessment.explanation,
                1 if assessment.is_simulated else 0,
                assessed_at,
            ),
        )
        new_id = cursor.lastrowid
        row = conn.execute(
            "SELECT * FROM risk_assessments WHERE id = ?", (new_id,)
        ).fetchone()
        return RiskAssessment.from_row(row)


def get_latest_risk_assessment(
    patient_id: int, db_path: Optional[Path] = None
) -> Optional[RiskAssessment]:
    """Return the latest risk assessment for a given patient."""
    with db_session(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM risk_assessments
            WHERE patient_id = ?
            ORDER BY assessed_at DESC, id DESC
            LIMIT 1
            """,
            (patient_id,),
        ).fetchone()
        return RiskAssessment.from_row(row) if row else None


def list_risk_assessments(
    patient_id: int,
    limit: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> list[RiskAssessment]:
    """List risk assessments for a patient newest-first."""
    query = """
        SELECT * FROM risk_assessments
        WHERE patient_id = ?
        ORDER BY assessed_at DESC, id DESC
    """
    params: list[Any] = [patient_id]
    if limit is not None:
        query += " LIMIT ?"
        params.append(int(limit))

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [RiskAssessment.from_row(row) for row in rows]


def insert_alert(alert: Alert, db_path: Optional[Path] = None) -> Alert:
    """Persist a smart alert record."""
    alert.validate()
    created_at = alert.created_at or utc_now_iso()

    with db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO alerts (
                patient_id, reading_id, assessment_id, severity, title,
                message, risk_score, status, is_suppressed, suppression_reason,
                acknowledged_by, acknowledged_at, is_simulated, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(alert.patient_id),
                alert.reading_id,
                alert.assessment_id,
                alert.severity,
                alert.title.strip(),
                alert.message.strip(),
                float(alert.risk_score),
                alert.status,
                1 if alert.is_suppressed else 0,
                alert.suppression_reason.strip(),
                alert.acknowledged_by,
                alert.acknowledged_at,
                1 if alert.is_simulated else 0,
                created_at,
            ),
        )
        new_id = cursor.lastrowid
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (new_id,)).fetchone()
        return Alert.from_row(row)


def list_alerts(
    patient_id: Optional[int] = None,
    status: Optional[str] = None,
    include_suppressed: bool = True,
    limit: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> list[Alert]:
    """List alerts filtered by patient, status, and suppression flag."""
    query = "SELECT * FROM alerts WHERE 1=1"
    params: list[Any] = []

    if patient_id is not None:
        query += " AND patient_id = ?"
        params.append(int(patient_id))
    if status:
        query += " AND status = ?"
        params.append(status)
    if not include_suppressed:
        query += " AND is_suppressed = 0"

    query += " ORDER BY created_at DESC, id DESC"
    if limit is not None:
        query += " LIMIT ?"
        params.append(int(limit))

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [Alert.from_row(row) for row in rows]


def acknowledge_alert(
    alert_id: int,
    acknowledged_by: str = "Monitoring Operator",
    db_path: Optional[Path] = None,
) -> Optional[Alert]:
    """Mark an alert as acknowledged with actor and timestamp."""
    now = utc_now_iso()
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE alerts
            SET status = 'Acknowledged',
                acknowledged_by = ?,
                acknowledged_at = ?
            WHERE id = ?
            """,
            (acknowledged_by.strip() or "Monitoring Operator", now, alert_id),
        )
        row = conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        return Alert.from_row(row) if row else None


def resolve_alerts(
    alert_ids: list[int], db_path: Optional[Path] = None
) -> int:
    """Mark specified alerts as Resolved (e.g. upon patient risk recovery)."""
    if not alert_ids:
        return 0
    placeholders = ", ".join("?" for _ in alert_ids)
    with db_session(db_path) as conn:
        cursor = conn.execute(
            f"UPDATE alerts SET status = 'Resolved' WHERE id IN ({placeholders})",
            [int(aid) for aid in alert_ids],
        )
        return cursor.rowcount


def list_alerts_with_patient(
    status: Optional[str] = None,
    severity: Optional[str] = None,
    include_suppressed: bool = True,
    limit: Optional[int] = 100,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """List alerts joined with patient identity details."""
    query = """
        SELECT
            a.*,
            p.patient_code,
            p.full_name,
            p.ward,
            p.bed_number
        FROM alerts a
        INNER JOIN patients p ON p.id = a.patient_id
        WHERE 1=1
    """
    params: list[Any] = []

    if status:
        query += " AND a.status = ?"
        params.append(status)
    if severity:
        query += " AND a.severity = ?"
        params.append(severity)
    if not include_suppressed:
        query += " AND a.is_suppressed = 0"

    query += " ORDER BY a.created_at DESC, a.id DESC"
    if limit is not None:
        query += " LIMIT ?"
        params.append(int(limit))

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


def list_all_risk_assessments_with_patient(
    priority_level: Optional[str] = None,
    limit: Optional[int] = 100,
    db_path: Optional[Path] = None,
) -> list[dict[str, Any]]:
    """List risk assessments joined with patient details, newest first."""
    query = """
        SELECT
            r.*,
            p.patient_code,
            p.full_name,
            p.ward,
            p.bed_number
        FROM risk_assessments r
        INNER JOIN patients p ON p.id = r.patient_id
        WHERE 1=1
    """
    params: list[Any] = []
    if priority_level:
        query += " AND r.priority_level = ?"
        params.append(priority_level)

    query += " ORDER BY r.assessed_at DESC, r.id DESC"
    if limit is not None:
        query += " LIMIT ?"
        params.append(int(limit))

    with db_session(db_path) as conn:
        rows = conn.execute(query, params).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["abnormal_params"] = json.loads(item.get("abnormal_params") or "[]")
            item["pattern_flags"] = json.loads(item.get("pattern_flags") or "[]")
            results.append(item)
        return results


def get_assessments_dataframe(
    patient_id: Optional[int] = None, db_path: Optional[Path] = None
) -> pd.DataFrame:
    """Load risk assessments joined with patient metadata into a Pandas DataFrame."""
    query = """
        SELECT
            r.id AS assessment_id,
            r.patient_id,
            p.patient_code,
            p.full_name,
            p.ward,
            r.reading_id,
            r.risk_score,
            r.priority_level,
            r.abnormal_count,
            r.abnormal_params,
            r.pattern_flags,
            r.trend_summary,
            r.explanation,
            r.is_simulated,
            r.assessed_at
        FROM risk_assessments r
        INNER JOIN patients p ON p.id = r.patient_id
    """
    params: list[Any] = []
    if patient_id is not None:
        query += " WHERE r.patient_id = ?"
        params.append(int(patient_id))
    query += " ORDER BY r.assessed_at DESC, r.id DESC"

    with db_session(db_path) as conn:
        return pd.read_sql_query(query, conn, params=params)


def get_alerts_dataframe(
    patient_id: Optional[int] = None, db_path: Optional[Path] = None
) -> pd.DataFrame:
    """Load alerts joined with patient metadata into a Pandas DataFrame."""
    query = """
        SELECT
            a.id AS alert_id,
            a.patient_id,
            p.patient_code,
            p.full_name,
            p.ward,
            a.severity,
            a.title,
            a.message,
            a.risk_score,
            a.status,
            a.is_suppressed,
            a.suppression_reason,
            a.acknowledged_by,
            a.acknowledged_at,
            a.is_simulated,
            a.created_at
        FROM alerts a
        INNER JOIN patients p ON p.id = a.patient_id
    """
    params: list[Any] = []
    if patient_id is not None:
        query += " WHERE a.patient_id = ?"
        params.append(int(patient_id))
    query += " ORDER BY a.created_at DESC, a.id DESC"

    with db_session(db_path) as conn:
        return pd.read_sql_query(query, conn, params=params)


def get_database_stats(db_path: Optional[Path] = None) -> dict[str, int]:
    """Return record counts for all core tables."""
    with db_session(db_path) as conn:
        counts = {}
        for table in ("patients", "vital_readings", "risk_assessments", "alerts"):
            row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {table}").fetchone()
            counts[table] = int(row["cnt"])
        return counts
