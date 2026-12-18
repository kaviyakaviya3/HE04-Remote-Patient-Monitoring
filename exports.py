"""CSV Export Blueprint for Vitals, Risk Assessments, and Alerts."""

from __future__ import annotations

from flask import Blueprint, Response, abort, current_app, request

import database


exports_bp = Blueprint("exports", __name__, url_prefix="/export")


def _csv_response(csv_text: str, filename: str) -> Response:
    return Response(
        csv_text,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@exports_bp.route("/vitals.csv")
def export_all_vitals_csv():
    """Download vital readings CSV (optionally filtered by patient_id)."""
    db_path = current_app.config["DATABASE_PATH"]
    patient_id = request.args.get("patient_id", type=int)
    df = database.get_vitals_dataframe(patient_id=patient_id, db_path=db_path)
    filename = (
        f"patient_{patient_id}_vitals_simulated.csv"
        if patient_id
        else "all_patients_vitals_simulated.csv"
    )
    return _csv_response(df.to_csv(index=False), filename)


@exports_bp.route("/patients/<int:patient_id>/vitals.csv")
def export_patient_vitals_csv(patient_id: int):
    """Download vital readings CSV for a specific patient."""
    db_path = current_app.config["DATABASE_PATH"]
    patient = database.get_patient(patient_id, db_path=db_path)
    if not patient:
        abort(404)
    df = database.get_vitals_dataframe(patient_id=patient_id, db_path=db_path)
    return _csv_response(
        df.to_csv(index=False), f"{patient.patient_code}_vitals_simulated.csv"
    )


@exports_bp.route("/assessments.csv")
def export_assessments_csv():
    """Download risk assessments CSV."""
    db_path = current_app.config["DATABASE_PATH"]
    patient_id = request.args.get("patient_id", type=int)
    df = database.get_assessments_dataframe(patient_id=patient_id, db_path=db_path)
    return _csv_response(df.to_csv(index=False), "risk_assessments_simulated.csv")


@exports_bp.route("/alerts.csv")
def export_alerts_csv():
    """Download alert history CSV."""
    db_path = current_app.config["DATABASE_PATH"]
    patient_id = request.args.get("patient_id", type=int)
    df = database.get_alerts_dataframe(patient_id=patient_id, db_path=db_path)
    return _csv_response(df.to_csv(index=False), "alert_history_simulated.csv")
