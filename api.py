"""JSON REST API Blueprint for Live Dashboard Updates, Charts, and Simulation."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, current_app, jsonify, request

import database
from models import utc_now_iso
import monitoring
import sample_data


api_bp = Blueprint("api", __name__, url_prefix="/api")


def _serialize_patient_summary(entry: dict) -> dict:
    p = entry["patient"]
    r = entry["latest_reading"]
    a = entry["latest_assessment"]
    return {
        "patient": p.to_dict(),
        "latest_reading": r.to_dict() if r else None,
        "latest_assessment": a.to_dict() if a else None,
        "active_alert_count": entry.get("active_alert_count", 0),
    }


@api_bp.route("/dashboard")
def api_dashboard():
    """Return live dashboard summary, prioritized patients, and recent alerts."""
    db_path = current_app.config["DATABASE_PATH"]
    summary = monitoring.get_dashboard_summary(db_path=db_path)
    patients = monitoring.list_patients_with_latest_vitals(db_path=db_path)
    rank_map = {"High": 0, "Medium": 1, "Low": 2}
    patients.sort(
        key=lambda e: (
            rank_map.get(
                e["latest_assessment"].priority_level if e["latest_assessment"] else "Low",
                3,
            ),
            -(
                float(e["latest_assessment"].risk_score)
                if e["latest_assessment"]
                else 0.0
            ),
            e["patient"].patient_code,
        )
    )
    recent_alerts = database.list_alerts_with_patient(
        include_suppressed=False, limit=15, db_path=db_path
    )
    return jsonify(
        {
            "summary": summary,
            "patients": [_serialize_patient_summary(e) for e in patients],
            "recent_alerts": recent_alerts,
            "generated_at": utc_now_iso(),
        }
    )


@api_bp.route("/patients", methods=["GET", "POST"])
def api_patients():
    """List patients with latest vitals, or register a new patient via JSON."""
    db_path = current_app.config["DATABASE_PATH"]
    if request.method == "GET":
        search = request.args.get("q")
        scenario = request.args.get("scenario")
        priority = request.args.get("priority")
        entries = monitoring.list_patients_with_latest_vitals(
            search=search,
            scenario_tag=scenario,
            priority_filter=priority,
            db_path=db_path,
        )
        return jsonify({"patients": [_serialize_patient_summary(e) for e in entries]})

    payload = request.get_json(silent=True) or {}
    try:
        created = monitoring.register_patient(
            patient_code=payload.get("patient_code", ""),
            full_name=payload.get("full_name", ""),
            age=int(payload.get("age", -1)),
            gender=payload.get("gender", "Other"),
            ward=payload.get("ward", "Sim-Ward-A"),
            bed_number=payload.get("bed_number", "B-01"),
            scenario_tag=payload.get("scenario_tag", "manual_entry"),
            is_simulated=True,
            data_source="SIMULATED_API",
            notes=payload.get("notes", ""),
            db_path=db_path,
        )
        return jsonify({"patient": created.to_dict()}), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "Duplicate patient_code"}), 409
    except (ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/patients/<int:patient_id>")
def api_patient_detail(patient_id: int):
    """Return full patient overview JSON."""
    db_path = current_app.config["DATABASE_PATH"]
    overview = monitoring.get_patient_overview(patient_id, db_path=db_path)
    if not overview:
        return jsonify({"error": "Patient not found"}), 404
    return jsonify(
        {
            "patient": overview["patient"].to_dict(),
            "latest_reading": (
                overview["latest_reading"].to_dict()
                if overview["latest_reading"]
                else None
            ),
            "latest_assessment": (
                overview["latest_assessment"].to_dict()
                if overview["latest_assessment"]
                else None
            ),
            "live_analysis": overview["live_analysis"],
            "readings_count": overview["readings_count"],
            "readings": [r.to_dict() for r in overview["readings"]],
            "active_alerts": [a.to_dict() for a in overview["active_alerts"]],
            "alert_history": [a.to_dict() for a in overview["alert_history"]],
        }
    )


@api_bp.route("/patients/<int:patient_id>/charts")
def api_patient_charts(patient_id: int):
    """Return Chart.js-ready time-series payload for all 6 vitals and risk score."""
    db_path = current_app.config["DATABASE_PATH"]
    payload = monitoring.get_patient_chart_payload(patient_id, db_path=db_path)
    if not payload:
        return jsonify({"error": "Patient not found"}), 404
    return jsonify(payload)


@api_bp.route("/patients/<int:patient_id>/vitals", methods=["POST"])
def api_record_vitals(patient_id: int):
    """Record a vital reading via JSON and return updated risk assessment."""
    db_path = current_app.config["DATABASE_PATH"]
    payload = request.get_json(silent=True) or {}
    try:
        reading = monitoring.record_vital_reading(
            patient_id=patient_id,
            heart_rate=float(payload["heart_rate"]),
            spo2=float(payload["spo2"]),
            systolic_bp=float(payload["systolic_bp"]),
            diastolic_bp=float(payload["diastolic_bp"]),
            temperature=float(payload["temperature"]),
            respiratory_rate=float(payload["respiratory_rate"]),
            recorded_at=payload.get("recorded_at"),
            is_simulated=True,
            data_source="SIMULATED_API",
            notes=payload.get("notes", ""),
            auto_assess=True,
            db_path=db_path,
        )
        latest_a = database.get_latest_risk_assessment(patient_id, db_path=db_path)
        return (
            jsonify(
                {
                    "reading": reading.to_dict(),
                    "latest_assessment": latest_a.to_dict() if latest_a else None,
                }
            ),
            201,
        )
    except (KeyError, ValueError, TypeError) as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/patients/<int:patient_id>/simulate-next", methods=["POST"])
def api_simulate_next(patient_id: int):
    """Generate next simulated reading for a patient and return updated state + charts."""
    db_path = current_app.config["DATABASE_PATH"]
    payload = request.get_json(silent=True) or {}
    scenario_override = payload.get("scenario_override")
    try:
        outcome = monitoring.generate_next_simulated_reading(
            patient_id=patient_id,
            scenario_override=scenario_override,
            db_path=db_path,
        )
        charts = monitoring.get_patient_chart_payload(patient_id, db_path=db_path)
        overview = monitoring.get_patient_overview(patient_id, db_path=db_path)
        return jsonify(
            {
                "status": "ok",
                "reading": outcome["reading"].to_dict(),
                "latest_assessment": (
                    outcome["latest_assessment"].to_dict()
                    if outcome["latest_assessment"]
                    else None
                ),
                "live_analysis": overview["live_analysis"] if overview else None,
                "active_alerts": [a.to_dict() for a in outcome["active_alerts"]],
                "charts": charts,
            }
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 404


@api_bp.route("/alerts")
def api_alerts():
    """Return alerts JSON list."""
    db_path = current_app.config["DATABASE_PATH"]
    status = request.args.get("status") or None
    severity = request.args.get("severity") or None
    include_suppressed = request.args.get("include_suppressed", "1") == "1"
    alerts = database.list_alerts_with_patient(
        status=status,
        severity=severity,
        include_suppressed=include_suppressed,
        limit=200,
        db_path=db_path,
    )
    return jsonify({"alerts": alerts})


@api_bp.route("/alerts/<int:alert_id>/acknowledge", methods=["POST"])
def api_acknowledge_alert(alert_id: int):
    """Acknowledge alert via JSON API."""
    db_path = current_app.config["DATABASE_PATH"]
    payload = request.get_json(silent=True) or {}
    actor = payload.get("acknowledged_by", "Monitoring Operator")
    updated = monitoring.acknowledge_patient_alert(
        alert_id=alert_id, acknowledged_by=actor, db_path=db_path
    )
    if not updated:
        return jsonify({"error": "Alert not found"}), 404
    return jsonify({"status": "ok", "alert": updated.to_dict()})


@api_bp.route("/demo/seed", methods=["POST"])
def api_seed_demo():
    """Seed or reset simulated patients and evaluate all risk histories."""
    db_path = current_app.config["DATABASE_PATH"]
    payload = request.get_json(silent=True) or {}
    reset_flag = bool(payload.get("reset", False))
    seed_res = sample_data.seed_database(db_path=db_path, reset=reset_flag)
    eval_res = monitoring.evaluate_all_patient_histories(
        reset_existing=True, db_path=db_path
    )
    return jsonify({"status": "ok", "seed": seed_res, "evaluation": eval_res})
