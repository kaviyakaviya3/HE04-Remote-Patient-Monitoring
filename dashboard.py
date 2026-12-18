"""Dashboard, Alerts, and Reports Blueprints for HE-04 Remote Patient Monitoring."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

import config
import database
import monitoring
import sample_data


dashboard_bp = Blueprint("dashboard", __name__)


def _priority_sort_key(entry: dict) -> tuple[int, float, str]:
    rank_map = {"High": 0, "Medium": 1, "Low": 2}
    assessment = entry.get("latest_assessment")
    prio = assessment.priority_level if assessment else "Low"
    score = float(assessment.risk_score) if assessment else 0.0
    return (rank_map.get(prio, 3), -score, entry["patient"].patient_code)


@dashboard_bp.route("/")
def index():
    """Main interactive healthcare monitoring dashboard."""
    db_path = current_app.config["DATABASE_PATH"]
    summary = monitoring.get_dashboard_summary(db_path=db_path)
    patients = monitoring.list_patients_with_latest_vitals(db_path=db_path)
    patients.sort(key=_priority_sort_key)

    recent_alerts = database.list_alerts_with_patient(
        include_suppressed=False, limit=10, db_path=db_path
    )
    high_alerts = [a for a in recent_alerts if a["severity"] == "High" and a["status"] == "Active"]
    medium_alerts = [a for a in recent_alerts if a["severity"] == "Medium" and a["status"] == "Active"]

    return render_template(
        "dashboard.html",
        summary=summary,
        patients=patients,
        recent_alerts=recent_alerts,
        high_alerts=high_alerts,
        medium_alerts=medium_alerts,
        thresholds=config.VITAL_THRESHOLDS,
    )


@dashboard_bp.route("/alerts")
def alerts_view():
    """Smart Alert Management & Alert History page."""
    db_path = current_app.config["DATABASE_PATH"]
    status_filter = request.args.get("status") or None
    severity_filter = request.args.get("severity") or None
    show_suppressed = request.args.get("show_suppressed", "1") == "1"

    summary = monitoring.get_dashboard_summary(db_path=db_path)
    alerts = database.list_alerts_with_patient(
        status=status_filter,
        severity=severity_filter,
        include_suppressed=show_suppressed,
        limit=200,
        db_path=db_path,
    )
    high_active = [a for a in alerts if a["severity"] == "High" and a["status"] == "Active"]
    medium_active = [a for a in alerts if a["severity"] == "Medium" and a["status"] == "Active"]

    return render_template(
        "alerts.html",
        summary=summary,
        alerts=alerts,
        high_active=high_active,
        medium_active=medium_active,
        status_filter=status_filter or "",
        severity_filter=severity_filter or "",
        show_suppressed=show_suppressed,
    )


@dashboard_bp.route("/alerts/<int:alert_id>/acknowledge", methods=["POST"])
def acknowledge_alert_route(alert_id: int):
    """Acknowledge an alert from UI form or AJAX request."""
    db_path = current_app.config["DATABASE_PATH"]
    actor = request.form.get("acknowledged_by") or "Monitoring Operator"
    if request.is_json:
        actor = (request.get_json(silent=True) or {}).get("acknowledged_by", actor)

    updated = monitoring.acknowledge_patient_alert(
        alert_id=alert_id, acknowledged_by=actor, db_path=db_path
    )
    if request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest":
        if not updated:
            return jsonify({"error": "Alert not found"}), 404
        return jsonify({"status": "ok", "alert": updated.to_dict()})

    if updated:
        flash(f"Alert #{alert_id} acknowledged by {updated.acknowledged_by}.", "success")
    else:
        flash(f"Alert #{alert_id} was not found.", "warning")
    return redirect(request.referrer or url_for("dashboard.alerts_view"))


@dashboard_bp.route("/reports")
def reports_view():
    """Monitoring reports, risk assessment audit log, and CSV export hub."""
    db_path = current_app.config["DATABASE_PATH"]
    summary = monitoring.get_dashboard_summary(db_path=db_path)
    patients = monitoring.list_patients_with_latest_vitals(db_path=db_path)
    patients.sort(key=_priority_sort_key)

    assessments = database.list_all_risk_assessments_with_patient(
        limit=50, db_path=db_path
    )
    alerts = database.list_alerts_with_patient(
        include_suppressed=True, limit=50, db_path=db_path
    )

    saved_reports = []
    if config.REPORTS_DIR.exists():
        saved_reports = sorted(
            [p.name for p in config.REPORTS_DIR.iterdir() if p.is_file()]
        )

    return render_template(
        "reports.html",
        summary=summary,
        patients=patients,
        assessments=assessments,
        alerts=alerts,
        saved_reports=saved_reports,
    )


@dashboard_bp.route("/reports/generate", methods=["POST"])
def generate_report_route():
    """Save a Markdown monitoring summary report into reports/."""
    db_path = current_app.config["DATABASE_PATH"]
    report_path = monitoring.save_cohort_markdown_report(
        output_dir=config.REPORTS_DIR, db_path=db_path
    )
    flash(f"Saved cohort monitoring report to reports/{report_path.name}.", "success")
    return redirect(url_for("dashboard.reports_view"))


@dashboard_bp.route("/demo/seed", methods=["POST"])
def seed_demo_route():
    """Seed or reset the 12 simulated patients and evaluate all histories."""
    db_path = current_app.config["DATABASE_PATH"]
    reset_flag = request.form.get("reset", "0") == "1"
    seed_res = sample_data.seed_database(db_path=db_path, reset=reset_flag)
    eval_res = monitoring.evaluate_all_patient_histories(
        reset_existing=True, db_path=db_path
    )
    flash(
        f"Simulated dataset ready: {eval_res['patients_processed']} patients, "
        f"{eval_res['assessments_created']} assessments, "
        f"{eval_res['active_alerts_created']} active alerts "
        f"({eval_res['suppressed_alerts_created']} duplicate alerts suppressed). "
        f"New patients added: {seed_res['patients_inserted']}.",
        "success",
    )
    return redirect(request.referrer or url_for("dashboard.index"))
