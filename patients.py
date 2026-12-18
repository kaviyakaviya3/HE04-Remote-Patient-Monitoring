"""Patient Management, Registration, Details, and Vitals Entry Blueprint."""

from __future__ import annotations

import sqlite3

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)

import config
import monitoring


patients_bp = Blueprint("patients", __name__, url_prefix="/patients")


@patients_bp.route("")
def list_patients_view():
    """Patient directory with search, scenario, and priority filters."""
    db_path = current_app.config["DATABASE_PATH"]
    search = (request.args.get("q") or "").strip() or None
    scenario = (request.args.get("scenario") or "").strip() or None
    priority = (request.args.get("priority") or "").strip() or None

    patients = monitoring.list_patients_with_latest_vitals(
        search=search,
        scenario_tag=scenario,
        priority_filter=priority,
        db_path=db_path,
    )
    return render_template(
        "patients.html",
        patients=patients,
        search=search or "",
        scenario=scenario or "",
        priority=priority or "",
    )


@patients_bp.route("/register", methods=["GET", "POST"])
def register_patient_view():
    """Register a new simulated/educational patient profile."""
    if request.method == "GET":
        return render_template("register_patient.html")

    db_path = current_app.config["DATABASE_PATH"]
    patient_code = (request.form.get("patient_code") or "").strip()
    full_name = (request.form.get("full_name") or "").strip()
    age_raw = request.form.get("age", "")
    gender = (request.form.get("gender") or "Other").strip()
    ward = (request.form.get("ward") or "Sim-Ward-A").strip()
    bed_number = (request.form.get("bed_number") or "B-01").strip()
    scenario_tag = (request.form.get("scenario_tag") or "manual_entry").strip()
    notes = (request.form.get("notes") or "").strip()

    try:
        age = int(age_raw)
        created = monitoring.register_patient(
            patient_code=patient_code,
            full_name=full_name,
            age=age,
            gender=gender,
            ward=ward,
            bed_number=bed_number,
            scenario_tag=scenario_tag,
            is_simulated=True,
            data_source="SIMULATED_UI_FORM",
            notes=notes or "SIMULATED / EDUCATIONAL PATIENT RECORD ONLY",
            db_path=db_path,
        )
        flash(
            f"Registered simulated patient {created.patient_code} ({created.full_name}).",
            "success",
        )
        return redirect(url_for("patients.patient_detail_view", patient_id=created.id))
    except sqlite3.IntegrityError:
        flash(
            f"Patient code '{patient_code}' already exists. Please use a unique ID.",
            "danger",
        )
    except (ValueError, TypeError) as exc:
        flash(f"Validation error: {exc}", "danger")

    return render_template("register_patient.html", form_data=request.form), 400


@patients_bp.route("/<int:patient_id>")
def patient_detail_view(patient_id: int):
    """Display patient details, 6 Chart.js graphs, risk explanation, vitals, and alerts."""
    db_path = current_app.config["DATABASE_PATH"]
    overview = monitoring.get_patient_overview(patient_id, db_path=db_path)
    if not overview:
        abort(404)

    return render_template(
        "patient_detail.html",
        overview=overview,
        patient=overview["patient"],
        latest_reading=overview["latest_reading"],
        latest_assessment=overview["latest_assessment"],
        live_analysis=overview["live_analysis"],
        readings=list(reversed(overview["readings"])),
        active_alerts=overview["active_alerts"],
        alert_history=overview["alert_history"],
        thresholds=config.VITAL_THRESHOLDS,
    )


@patients_bp.route("/<int:patient_id>/vitals", methods=["POST"])
def add_vital_reading_view(patient_id: int):
    """Record a new vital sign set for a patient and evaluate risk immediately."""
    db_path = current_app.config["DATABASE_PATH"]
    try:
        reading = monitoring.record_vital_reading(
            patient_id=patient_id,
            heart_rate=float(request.form["heart_rate"]),
            spo2=float(request.form["spo2"]),
            systolic_bp=float(request.form["systolic_bp"]),
            diastolic_bp=float(request.form["diastolic_bp"]),
            temperature=float(request.form["temperature"]),
            respiratory_rate=float(request.form["respiratory_rate"]),
            is_simulated=True,
            data_source="SIMULATED_UI_MANUAL",
            notes=(request.form.get("notes") or "").strip()
            or "SIMULATED MANUAL ENTRY - Educational Prototype Only",
            auto_assess=True,
            db_path=db_path,
        )
        overview = monitoring.get_patient_overview(patient_id, db_path=db_path)
        latest_a = overview["latest_assessment"] if overview else None
        if latest_a:
            flash(
                f"Recorded simulated reading #{reading.id}. Updated Risk: "
                f"{latest_a.priority_level.upper()} PRIORITY (Score {latest_a.risk_score:.2f}).",
                "success" if latest_a.priority_level == "Low" else "warning",
            )
        else:
            flash(f"Recorded simulated reading #{reading.id}.", "success")
    except (KeyError, ValueError, TypeError) as exc:
        flash(f"Could not record vital reading: {exc}", "danger")

    return redirect(url_for("patients.patient_detail_view", patient_id=patient_id))


@patients_bp.route("/<int:patient_id>/simulate-next", methods=["POST"])
def simulate_next_reading_view(patient_id: int):
    """Generate the next simulated 30-minute reading for this patient."""
    db_path = current_app.config["DATABASE_PATH"]
    scenario_override = (request.form.get("scenario_override") or "").strip() or None
    try:
        outcome = monitoring.generate_next_simulated_reading(
            patient_id=patient_id,
            scenario_override=scenario_override,
            db_path=db_path,
        )
        a = outcome["latest_assessment"]
        flash(
            f"Generated next simulated reading (Priority: {a.priority_level.upper()}, "
            f"Score: {a.risk_score:.2f}).",
            "info",
        )
    except ValueError as exc:
        flash(str(exc), "danger")

    return redirect(url_for("patients.patient_detail_view", patient_id=patient_id))


@patients_bp.route("/<int:patient_id>/report")
def patient_report_view(patient_id: int):
    """Render detailed patient monitoring summary report."""
    db_path = current_app.config["DATABASE_PATH"]
    report = monitoring.generate_patient_monitoring_report(patient_id, db_path=db_path)
    if not report:
        abort(404)
    return render_template("patient_report.html", report=report)
