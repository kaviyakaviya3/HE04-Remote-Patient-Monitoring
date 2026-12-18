"""
Data models and validation helpers for HE-04 Remote Patient Monitoring.

All patient and vital models include explicit `is_simulated` and `data_source`
markers to ensure simulated educational data is never confused with real
clinical records.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import sqlite3
from typing import Any, Optional

import config


VALID_GENDERS = ("Male", "Female", "Other")
VALID_PRIORITIES = ("Low", "Medium", "High")
VALID_ALERT_STATUSES = ("Active", "Acknowledged", "Suppressed", "Resolved")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format (seconds precision)."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass
class Patient:
    """Represents a monitored patient profile (fictional/simulated in this prototype)."""

    patient_code: str
    full_name: str
    age: int
    gender: str = "Other"
    ward: str = "Sim-Ward-A"
    bed_number: str = "B-01"
    scenario_tag: str = "manual_entry"
    is_simulated: bool = True
    data_source: str = "SIMULATED"
    notes: str = ""
    id: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None

    def validate(self) -> None:
        """Validate required fields and ranges."""
        if not self.patient_code or not self.patient_code.strip():
            raise ValueError("patient_code must not be empty.")
        if not self.full_name or not self.full_name.strip():
            raise ValueError("full_name must not be empty.")
        if not isinstance(self.age, int) or not (0 <= self.age <= 120):
            raise ValueError("age must be an integer between 0 and 120.")
        if self.gender not in VALID_GENDERS:
            raise ValueError(f"gender must be one of {VALID_GENDERS}.")

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return asdict(self)

    @classmethod
    def from_row(cls, row: sqlite3.Row | dict[str, Any]) -> "Patient":
        """Build Patient instance from a SQLite row or dict."""
        data = dict(row)
        return cls(
            id=data.get("id"),
            patient_code=data["patient_code"],
            full_name=data["full_name"],
            age=int(data["age"]),
            gender=data["gender"],
            ward=data["ward"],
            bed_number=data["bed_number"],
            scenario_tag=data.get("scenario_tag", "manual_entry"),
            is_simulated=bool(data.get("is_simulated", 1)),
            data_source=data.get("data_source", "SIMULATED"),
            notes=data.get("notes", ""),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )


@dataclass
class VitalReading:
    """Represents one multi-parameter vital sign measurement set."""

    patient_id: int
    heart_rate: float
    spo2: float
    systolic_bp: float
    diastolic_bp: float
    temperature: float
    respiratory_rate: float
    recorded_at: str = field(default_factory=utc_now_iso)
    is_simulated: bool = True
    data_source: str = "SIMULATED"
    notes: str = ""
    id: Optional[int] = None
    created_at: Optional[str] = None

    def validate(self) -> None:
        """Validate all six vital parameters against configured physical bounds."""
        if not isinstance(self.patient_id, int) or self.patient_id <= 0:
            raise ValueError("patient_id must be a positive integer.")

        vital_values = {
            "heart_rate": self.heart_rate,
            "spo2": self.spo2,
            "systolic_bp": self.systolic_bp,
            "diastolic_bp": self.diastolic_bp,
            "temperature": self.temperature,
            "respiratory_rate": self.respiratory_rate,
        }
        for key, value in vital_values.items():
            bounds = config.VITAL_THRESHOLDS[key]
            numeric_val = float(value)
            if not (bounds["min_valid"] <= numeric_val <= bounds["max_valid"]):
                raise ValueError(
                    f"{key} value {numeric_val} out of valid bounds "
                    f"[{bounds['min_valid']}, {bounds['max_valid']}]."
                )

        if float(self.systolic_bp) <= float(self.diastolic_bp):
            raise ValueError("systolic_bp must be greater than diastolic_bp.")

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return asdict(self)

    @classmethod
    def from_row(cls, row: sqlite3.Row | dict[str, Any]) -> "VitalReading":
        """Build VitalReading instance from a SQLite row or dict."""
        data = dict(row)
        return cls(
            id=data.get("id"),
            patient_id=int(data["patient_id"]),
            heart_rate=float(data["heart_rate"]),
            spo2=float(data["spo2"]),
            systolic_bp=float(data["systolic_bp"]),
            diastolic_bp=float(data["diastolic_bp"]),
            temperature=float(data["temperature"]),
            respiratory_rate=float(data["respiratory_rate"]),
            recorded_at=data["recorded_at"],
            is_simulated=bool(data.get("is_simulated", 1)),
            data_source=data.get("data_source", "SIMULATED"),
            notes=data.get("notes", ""),
            created_at=data.get("created_at"),
        )


@dataclass
class RiskAssessment:
    """Represents an explainable multi-parameter risk assessment record."""

    patient_id: int
    reading_id: int
    risk_score: float
    priority_level: str
    abnormal_count: int = 0
    abnormal_params: list[str] = field(default_factory=list)
    pattern_flags: list[str] = field(default_factory=list)
    trend_summary: str = ""
    explanation: str = ""
    is_simulated: bool = True
    assessed_at: str = field(default_factory=utc_now_iso)
    id: Optional[int] = None

    def validate(self) -> None:
        """Validate assessment fields."""
        if self.priority_level not in VALID_PRIORITIES:
            raise ValueError(f"priority_level must be one of {VALID_PRIORITIES}.")
        if self.risk_score < 0:
            raise ValueError("risk_score must be non-negative.")

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return asdict(self)

    @classmethod
    def from_row(cls, row: sqlite3.Row | dict[str, Any]) -> "RiskAssessment":
        """Build RiskAssessment instance from a SQLite row or dict."""
        data = dict(row)
        abnormal_raw = data.get("abnormal_params", "[]")
        pattern_raw = data.get("pattern_flags", "[]")
        abnormal_params = (
            json.loads(abnormal_raw)
            if isinstance(abnormal_raw, str)
            else list(abnormal_raw)
        )
        pattern_flags = (
            json.loads(pattern_raw)
            if isinstance(pattern_raw, str)
            else list(pattern_raw)
        )
        return cls(
            id=data.get("id"),
            patient_id=int(data["patient_id"]),
            reading_id=int(data["reading_id"]),
            risk_score=float(data["risk_score"]),
            priority_level=data["priority_level"],
            abnormal_count=int(data.get("abnormal_count", 0)),
            abnormal_params=abnormal_params,
            pattern_flags=pattern_flags,
            trend_summary=data.get("trend_summary", ""),
            explanation=data.get("explanation", ""),
            is_simulated=bool(data.get("is_simulated", 1)),
            assessed_at=data.get("assessed_at", ""),
        )


@dataclass
class Alert:
    """Represents a smart alert entry with suppression and acknowledgement state."""

    patient_id: int
    severity: str
    title: str
    message: str
    risk_score: float = 0.0
    status: str = "Active"
    is_suppressed: bool = False
    suppression_reason: str = ""
    reading_id: Optional[int] = None
    assessment_id: Optional[int] = None
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[str] = None
    is_simulated: bool = True
    created_at: str = field(default_factory=utc_now_iso)
    id: Optional[int] = None

    def validate(self) -> None:
        """Validate alert severity and status."""
        if self.severity not in VALID_PRIORITIES:
            raise ValueError(f"severity must be one of {VALID_PRIORITIES}.")
        if self.status not in VALID_ALERT_STATUSES:
            raise ValueError(f"status must be one of {VALID_ALERT_STATUSES}.")

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary representation."""
        return asdict(self)

    @classmethod
    def from_row(cls, row: sqlite3.Row | dict[str, Any]) -> "Alert":
        """Build Alert instance from a SQLite row or dict."""
        data = dict(row)
        return cls(
            id=data.get("id"),
            patient_id=int(data["patient_id"]),
            severity=data["severity"],
            title=data["title"],
            message=data["message"],
            risk_score=float(data.get("risk_score", 0.0)),
            status=data.get("status", "Active"),
            is_suppressed=bool(data.get("is_suppressed", 0)),
            suppression_reason=data.get("suppression_reason", ""),
            reading_id=data.get("reading_id"),
            assessment_id=data.get("assessment_id"),
            acknowledged_by=data.get("acknowledged_by"),
            acknowledged_at=data.get("acknowledged_at"),
            is_simulated=bool(data.get("is_simulated", 1)),
            created_at=data.get("created_at", ""),
        )
