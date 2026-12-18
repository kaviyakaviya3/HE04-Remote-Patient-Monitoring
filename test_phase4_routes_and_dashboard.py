"""
Phase 4 Tests: Flask Routes, Dashboard, Patient UI, Chart.js APIs, Alerts,
Reports, CSV Exports, and Empty Database Handling.
"""

from pathlib import Path

import pytest

from app import create_app
import database
import monitoring
import sample_data


@pytest.fixture()
def client_and_db(tmp_path: Path):
    db_file = tmp_path / "test_phase4.db"
    app = create_app({"DATABASE_PATH": db_file, "TESTING": True})
    return app.test_client(), db_file


def test_empty_database_handling_across_routes(client_and_db) -> None:
    client, _ = client_and_db

    for path in ("/", "/patients", "/patients/register", "/alerts", "/reports"):
        resp = client.get(path)
        assert resp.status_code == 200, f"Failed on empty DB route {path}"

    dash_json = client.get("/api/dashboard").get_json()
    assert dash_json["summary"]["total_patients"] == 0
    assert dash_json["patients"] == []
    assert dash_json["recent_alerts"] == []

    assert client.get("/api/patients").get_json()["patients"] == []
    assert client.get("/api/alerts").get_json()["alerts"] == []

    for csv_path in (
        "/export/vitals.csv",
        "/export/assessments.csv",
        "/export/alerts.csv",
    ):
        csv_resp = client.get(csv_path)
        assert csv_resp.status_code == 200
        assert "text/csv" in csv_resp.content_type

    assert client.get("/patients/9999").status_code == 404
    assert client.get("/api/patients/9999/charts").status_code == 404


def test_patient_registration_details_and_search(client_and_db) -> None:
    client, db_file = client_and_db

    # HTML registration
    resp = client.post(
        "/patients/register",
        data={
            "patient_code": "SIM-UI-001",
            "full_name": "Sim-Patient UI Demo",
            "age": "48",
            "gender": "Female",
            "ward": "Sim-Ward-A",
            "bed_number": "A-110",
            "scenario_tag": "gradual_deterioration",
            "notes": "Simulated test patient",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"SIM-UI-001" in resp.data

    # Duplicate patient_code must return 400 with warning
    dup_resp = client.post(
        "/patients/register",
        data={
            "patient_code": "SIM-UI-001",
            "full_name": "Duplicate Patient",
            "age": "40",
            "gender": "Male",
        },
    )
    assert dup_resp.status_code == 400

    # JSON API registration
    api_resp = client.post(
        "/api/patients",
        json={
            "patient_code": "SIM-API-002",
            "full_name": "Sim-Patient API Demo",
            "age": 61,
            "gender": "Male",
        },
    )
    assert api_resp.status_code == 201
    p1 = database.get_patient_by_code("SIM-UI-001", db_path=db_file)
    assert p1 is not None

    # Search filter
    list_resp = client.get("/patients?q=SIM-UI-001")
    assert list_resp.status_code == 200
    assert b"Sim-Patient UI Demo" in list_resp.data
    assert b"Sim-Patient API Demo" not in list_resp.data


def test_vital_entry_risk_display_and_chart_apis(client_and_db) -> None:
    client, db_file = client_and_db
    patient = monitoring.register_patient(
        patient_code="SIM-VIT-001",
        full_name="Fictional Vitals Patient",
        age=65,
        gender="Male",
        scenario_tag="gradual_deterioration",
        db_path=db_file,
    )

    # Submit high-risk vital signs via HTML form
    post_resp = client.post(
        f"/patients/{patient.id}/vitals",
        data={
            "heart_rate": "128",
            "spo2": "87",
            "systolic_bp": "86",
            "diastolic_bp": "54",
            "temperature": "39.1",
            "respiratory_rate": "28",
            "notes": "Simulated severe test entry",
        },
        follow_redirects=True,
    )
    assert post_resp.status_code == 200
    assert b"HIGH PRIORITY" in post_resp.data
    assert b"RESPIRATORY_CONCERN" in post_resp.data

    # Simulate next step via API
    sim_resp = client.post(
        f"/api/patients/{patient.id}/simulate-next",
        json={},
    )
    assert sim_resp.status_code == 200
    sim_json = sim_resp.get_json()
    assert sim_json["reading"]["is_simulated"] is True
    assert sim_json["reading"]["data_source"] == "SIMULATED_LIVE_STEP"

    # Chart.js API payload verification
    chart_resp = client.get(f"/api/patients/{patient.id}/charts")
    assert chart_resp.status_code == 200
    chart_data = chart_resp.get_json()
    assert chart_data["is_simulated"] is True
    assert len(chart_data["labels"]) == 2
    for key in (
        "heart_rate",
        "spo2",
        "systolic_bp",
        "diastolic_bp",
        "temperature",
        "respiratory_rate",
        "risk_scores",
    ):
        assert len(chart_data["series"][key]) == 2


def test_alert_acknowledgement_dashboard_reports_and_csv_export(
    client_and_db, tmp_path: Path
) -> None:
    client, db_file = client_and_db

    # Seed simulated cohort via API endpoint
    seed_resp = client.post("/api/demo/seed", json={"reset": True})
    assert seed_resp.status_code == 200
    seed_data = seed_resp.get_json()
    assert seed_data["evaluation"]["patients_processed"] == 12
    assert seed_data["evaluation"]["assessments_created"] == 144

    # Dashboard HTML & JSON summary match DB
    dash_html = client.get("/")
    assert dash_html.status_code == 200
    assert b"Remote Patient Monitoring Dashboard" in dash_html.data

    dash_api = client.get("/api/dashboard").get_json()
    assert dash_api["summary"]["total_patients"] == 12
    assert dash_api["summary"]["high_priority_count"] >= 2
    assert dash_api["summary"]["active_alerts_count"] >= 1

    # Acknowledge an active alert via API and verify persistence
    active_alerts = database.list_alerts(
        status="Active", include_suppressed=False, db_path=db_file
    )
    assert len(active_alerts) >= 1
    target_alert_id = active_alerts[0].id

    ack_resp = client.post(
        f"/api/alerts/{target_alert_id}/acknowledge",
        json={"acknowledged_by": "ECE Reviewer"},
    )
    assert ack_resp.status_code == 200
    assert ack_resp.get_json()["alert"]["status"] == "Acknowledged"
    assert ack_resp.get_json()["alert"]["acknowledged_by"] == "ECE Reviewer"

    # Alerts page renders acknowledged and suppressed logs
    alerts_page = client.get("/alerts")
    assert alerts_page.status_code == 200
    assert b"ECE Reviewer" in alerts_page.data

    # Reports & Patient Report views
    reports_page = client.get("/reports")
    assert reports_page.status_code == 200
    assert b"Recent Multi-Parameter Risk Assessments Report" in reports_page.data

    patients = database.list_patients(db_path=db_file)
    p_report = client.get(f"/patients/{patients[0].id}/report")
    assert p_report.status_code == 200
    assert b"Vital Signs Summary Statistics" in p_report.data

    # CSV exports contain actual headers and rows
    vitals_csv = client.get("/export/vitals.csv")
    assert vitals_csv.status_code == 200
    assert "attachment" in vitals_csv.headers["Content-Disposition"]
    assert b"SIM-PAT-001" in vitals_csv.data

    p_csv = client.get(f"/export/patients/{patients[0].id}/vitals.csv")
    assert p_csv.status_code == 200
    assert patients[0].patient_code.encode() in p_csv.data

    assess_csv = client.get("/export/assessments.csv")
    assert assess_csv.status_code == 200
    assert b"risk_score" in assess_csv.data

    alerts_csv = client.get("/export/alerts.csv")
    assert alerts_csv.status_code == 200
    assert b"suppression_reason" in alerts_csv.data
