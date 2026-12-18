"""
Configuration module for HE-04 Remote Patient Monitoring & Early Warning System.

IMPORTANT SAFETY NOTICE:
All vital-sign thresholds, scoring weights, trend sensitivity rules, and alert
suppression parameters defined here are EDUCATIONAL PROTOTYPE ASSUMPTIONS ONLY.
They are NOT universal clinical standards, NOT medically validated, and MUST NOT
be used for clinical diagnosis, medical decision-making, or real patient care.
"""

from pathlib import Path
import os


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
REPORTS_DIR = BASE_DIR / "reports"
DATABASE_PATH = Path(
    os.environ.get("HE04_DB_PATH", str(DATA_DIR / "patient_monitoring.db"))
)

SECRET_KEY = os.environ.get("HE04_SECRET_KEY", "he04-educational-prototype-key")
DEBUG = os.environ.get("HE04_DEBUG", "false").lower() == "true"
HOST = os.environ.get("HE04_HOST", "127.0.0.1")
PORT = int(os.environ.get("HE04_PORT", "5000"))

SAFETY_DISCLAIMER = (
    "Educational Decision-Support Prototype Only: Uses simulated or demonstration "
    "data and prototype thresholds. Not clinically validated and not for medical "
    "diagnosis or treatment."
)

# ---------------------------------------------------------------------------
# Configurable Vital Sign Thresholds (Educational Prototype Assumptions Only)
# ---------------------------------------------------------------------------
# Each vital sign defines:
#   - normal_min / normal_max: Prototype baseline band (0 risk points)
#   - mild_low / mild_high: Mildly abnormal boundaries (+1 point)
#   - moderate_low / moderate_high: Moderately abnormal boundaries (+2 points)
#   - Beyond moderate boundaries: Severely abnormal (+3 points)
#   - unit: Measurement unit for UI and reports
#   - label: Display name
VITAL_THRESHOLDS = {
    "heart_rate": {
        "label": "Heart Rate",
        "unit": "bpm",
        "normal_min": 60.0,
        "normal_max": 100.0,
        "mild_low": 51.0,
        "mild_high": 110.0,
        "moderate_low": 41.0,
        "moderate_high": 130.0,
        "min_valid": 20.0,
        "max_valid": 240.0,
    },
    "spo2": {
        "label": "SpO2",
        "unit": "%",
        "normal_min": 95.0,
        "normal_max": 100.0,
        "mild_low": 92.0,
        "mild_high": 100.0,
        "moderate_low": 88.0,
        "moderate_high": 100.0,
        "min_valid": 50.0,
        "max_valid": 100.0,
    },
    "systolic_bp": {
        "label": "Systolic BP",
        "unit": "mmHg",
        "normal_min": 100.0,
        "normal_max": 139.0,
        "mild_low": 90.0,
        "mild_high": 159.0,
        "moderate_low": 80.0,
        "moderate_high": 179.0,
        "min_valid": 40.0,
        "max_valid": 260.0,
    },
    "diastolic_bp": {
        "label": "Diastolic BP",
        "unit": "mmHg",
        "normal_min": 60.0,
        "normal_max": 89.0,
        "mild_low": 50.0,
        "mild_high": 99.0,
        "moderate_low": 40.0,
        "moderate_high": 110.0,
        "min_valid": 20.0,
        "max_valid": 160.0,
    },
    "temperature": {
        "label": "Body Temperature",
        "unit": "°C",
        "normal_min": 36.1,
        "normal_max": 37.5,
        "mild_low": 35.5,
        "mild_high": 38.2,
        "moderate_low": 34.5,
        "moderate_high": 39.2,
        "min_valid": 30.0,
        "max_valid": 43.0,
    },
    "respiratory_rate": {
        "label": "Respiratory Rate",
        "unit": "breaths/min",
        "normal_min": 12.0,
        "normal_max": 20.0,
        "mild_low": 10.0,
        "mild_high": 24.0,
        "moderate_low": 8.0,
        "moderate_high": 28.0,
        "min_valid": 4.0,
        "max_valid": 60.0,
    },
}

# ---------------------------------------------------------------------------
# Multi-Parameter Risk Engine Rules (Educational Prototype Assumptions Only)
# ---------------------------------------------------------------------------
RISK_CONFIG = {
    # Window sizes (number of recent readings)
    "trend_window": 5,
    "persistence_window": 3,
    # Priority classification score cutoffs
    "medium_priority_score": 4,
    "high_priority_score": 8,
    # Smart alert suppression: minutes before repeating same/lower severity alert
    # unless risk score escalates significantly
    "alert_cooldown_minutes": 45,
    "alert_escalation_delta": 3,
    # Temporary single-reading noise filtering:
    # A mild isolated single-parameter spike without trend or multi-vital pattern
    # receives dampening so normal variations don't trigger unnecessary alarms.
    "isolated_mild_dampening": 1,
    # Persistence, sudden-change, recovery, and pattern scoring weights
    # (Educational Prototype Assumptions Only)
    "persistence_bonus_2": 1.0,
    "persistence_bonus_3": 1.5,
    "sudden_change_bonus": 1.5,
    "recovery_discount": 1.0,
    "pattern_bonuses": {
        "RESPIRATORY_CONCERN": 2.0,
        "CIRCULATORY_CONCERN": 2.0,
        "TEMPERATURE_CONCERN": 1.5,
        "MULTI_PARAMETER_DETERIORATION": 2.0,
    },
    # Delta thresholds comparing current vs previous reading
    "rapid_change_deltas": {
        "heart_rate": 18.0,
        "spo2": -3.0,
        "systolic_bp": -18.0,
        "diastolic_bp": -12.0,
        "temperature": 0.7,
        "respiratory_rate": 5.0,
    },
}
