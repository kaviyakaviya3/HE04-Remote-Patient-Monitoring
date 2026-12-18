# HE-04 – Remote Patient Monitoring & Early Warning System

> **Educational Prototype & Safety Notice:** This application is an **educational decision-support prototype**. All thresholds, scoring weights, pattern rules, and alert cooldown settings in `config.py` are configurable prototype assumptions—**not universal clinical standards**. All patient identities and vital-sign datasets are **fictional/simulated**. This system provides decision support only, does **not** perform medical diagnoses or treatment recommendations, and is **not clinically validated**.

---

## 1. Project Overview
Traditional patient monitors often rely on isolated single-threshold alarms, which cause alarm fatigue during temporary variations and miss evolving multi-parameter deterioration. **HE-04** demonstrates an explainable, multi-parameter Remote Patient Monitoring and Early Warning prototype that combines six vital signs, analyzes sliding-window trends over time, classifies patients into **LOW**, **MEDIUM**, and **HIGH PRIORITY**, suppresses redundant duplicate alerts during configurable cooldown windows, and visualizes everything in an interactive hospital telemetry dashboard.

### Monitored Vital Parameters
1. **Heart Rate** (`bpm`)
2. **SpO2** (`%`)
3. **Systolic Blood Pressure** (`mmHg`)
4. **Diastolic Blood Pressure** (`mmHg`)
5. **Body Temperature** (`°C`)
6. **Respiratory Rate** (`breaths/min`)

---

## 2. Technology Stack
- **Backend:** Python 3.14, Flask 3.1.3
- **Database:** SQLite 3 (relational schema with foreign keys & `CHECK` constraints)
- **Data Analysis & Trends:** Pandas 3.1.2, sliding-window analytics
- **Frontend:** HTML5, CSS3, Bootstrap 5.3.3, Bootstrap Icons, Vanilla JavaScript (`fetch`)
- **Visualizations:** Chart.js 4.4.4 (6 interactive time-series charts per patient)
- **Testing:** pytest 9.2.0

---

## 3. Project Architecture & Folder Structure
```text
HE04_Remote_Patient_Monitoring/
├── app.py                     # Flask application factory, context processor & /health
├── config.py                  # Configurable educational thresholds, weights & cooldowns
├── database.py                # SQLite schema, constraints, CRUD & Pandas queries
├── risk_engine.py             # Explainable multi-parameter scoring, trends & alert logic
├── monitoring.py              # Orchestration service (vitals, risk, simulation, reports)
├── sample_data.py             # 12 fictional patients & 5-scenario time-series generator
├── requirements.txt           # Python dependencies (Flask, pandas, pytest)
├── README.md                  # Project documentation & demonstration guide
├── models/
│   ├── __init__.py
│   └── patient.py             # Dataclasses: Patient, VitalReading, RiskAssessment, Alert
├── routes/
│   ├── __init__.py            # Blueprint registration
│   ├── dashboard.py           # Main dashboard, Smart Alerts & Reports HTML views
│   ├── patients.py            # Patient directory, registration, detail, vitals & report
│   ├── api.py                 # JSON REST APIs for live refresh, charts & simulation
│   └── exports.py             # CSV export endpoints (vitals, assessments, alerts)
├── templates/
│   ├── base.html              # Responsive sidebar layout + persistent safety banner
│   ├── dashboard.html         # KPI cards, priority queue & live alerts panel
│   ├── patients.html          # Searchable/filterable patient directory
│   ├── register_patient.html  # Fictional patient registration form
│   ├── patient_detail.html    # Risk breakdown, 6 Chart.js charts & vital entry/sim
│   ├── alerts.html            # Smart Alert Dashboard & duplicate suppression audit
│   ├── reports.html           # Cohort reports & CSV export hub
│   └── patient_report.html    # Printable statistical patient monitoring report
├── static/
│   ├── css/style.css          # Clinical telemetry theme & responsive styling
│   └── js/
│       ├── dashboard.js       # 15s live polling, inline simulation & alert ack
│       └── charts.js          # 6 Chart.js trend renderers & live simulation updates
├── tests/
│   ├── test_phase2_database_and_sample_data.py
│   ├── test_phase3_risk_engine.py
│   └── test_phase4_routes_and_dashboard.py
├── reports/
│   ├── monitoring_summary_report.md
│   └── validation_report.md
├── docs/
│   └── screenshots/           # Verified application screenshots
└── data/
    ├── patient_monitoring.db  # Pre-seeded SQLite simulated database
    └── simulated_dataset.csv  # Exported simulated cohort CSV
```

---

## 4. Key Features & Intelligent Risk Engine

1. **Multi-Parameter Scoring & Combined Warning Patterns (`risk_engine.py`)**
   - Scores each vital (`0` normal, `+1` mild, `+2` moderate, `+3` severe) using configurable bands in `config.py`.
   - Detects non-diagnostic software warning patterns:
     - `RESPIRATORY_CONCERN`
     - `CIRCULATORY_CONCERN`
     - `TEMPERATURE_CONCERN`
     - `MULTI_PARAMETER_DETERIORATION`
2. **Sliding-Window Trend & Noise Filtering**
   - Computes rate of change, trend direction (`worsening`, `improving`, `stable`), persistence streaks (`persistence_window = 3`), and sudden deterioration spikes across recent readings.
   - Dampens isolated mild single-parameter variations (`temporary_variation`) to reduce false alarms, and applies a recovery discount when trends normalize.
   - Safely handles missing (`None`/`NaN`) values and irregular/duplicate timestamps.
3. **Smart Alert Management**
   - Suppresses duplicate alerts of the same/lower severity within the configurable `45`-minute cooldown window (`Suppressed` audit status).
   - **Escalation Safety Rule:** Never suppresses a genuinely worsening `HIGH PRIORITY` event during cooldown.
   - Tracks acknowledgements (`Acknowledge`) and automatically marks prior active alerts `Resolved` upon recovery to `LOW PRIORITY`.
4. **Simulated Cohort Scenarios (`sample_data.py`)**
   - 12 fictional patients (`SIM-PAT-001` to `SIM-PAT-012`) × 12 time-series readings (`144` readings) across: `normal`, `temporary_variation`, `gradual_deterioration`, `multi_abnormal`, and `recovery`.

---

## 5. Installation & Execution (Windows PowerShell)

### Step 1: Create and Activate Virtual Environment
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```
*(If PowerShell blocks script execution, run `.\venv\Scripts\python.exe` directly instead of activating.)*

### Step 2: Install Dependencies
```powershell
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

### Step 3: Seed Simulated Database & Run Initial Risk Evaluation (Optional Reset)
```powershell
.\venv\Scripts\python.exe sample_data.py
```
This initializes `data/patient_monitoring.db`, inserts 12 fictional patients and 144 readings, runs the risk engine across all trajectories, and exports `data/simulated_dataset.csv`.

### Step 4: Start the Flask Application
```powershell
.\venv\Scripts\python.exe app.py
```
Open your browser and visit **`http://127.0.0.1:5000/`**.

---

## 6. Running Automated Tests
Run the complete `pytest` suite (19 tests covering SQLite schema, CRUD, constraints, simulated generator, risk scoring, trend analysis, smart alert suppression/escalation, Flask routes, Chart.js APIs, and CSV exports):
```powershell
.\venv\Scripts\python.exe -m pytest -v
```

---

## 7. Application Routes & API Endpoints

| Route | Purpose |
|---|---|
| `GET /` | Main Dashboard (KPI cards, prioritized patient queue, active alerts, live refresh) |
| `GET /patients` | Searchable patient directory with scenario & priority filters |
| `GET, POST /patients/register` | Register a new fictional/simulated patient |
| `GET /patients/<id>` | Patient monitor view: explainable risk score, 6 Chart.js graphs, vital form & live simulation |
| `POST /patients/<id>/vitals` | Log manual simulated vitals & immediately run risk engine |
| `POST /patients/<id>/simulate-next` | Generate next 30-minute simulated reading for the patient |
| `GET /patients/<id>/report` | Printable patient monitoring report with Pandas summary statistics |
| `GET /alerts` | Smart Alert Management & History (Active, Acknowledged, Suppressed, Resolved) |
| `POST /alerts/<id>/acknowledge` | Acknowledge an active alert |
| `GET /reports` | Cohort summary, recent risk assessments & CSV download hub |
| `GET /export/vitals.csv` | Download simulated vital readings CSV |
| `GET /export/assessments.csv` | Download risk assessments CSV |
| `GET /export/alerts.csv` | Download alert history CSV |
| `GET /api/dashboard`, `GET /api/patients/<id>/charts` | JSON APIs for live dashboard & Chart.js rendering |
| `GET /health` | Health check and database counts JSON |

---

## 8. Verified Screenshots

### Main Healthcare Dashboard
![Main Dashboard](docs/screenshots/01_dashboard.png)

### Patient Details & Explainable Risk Assessment
![Patient Details](docs/screenshots/02_patient_details.png)

### Six Interactive Chart.js Vital & Risk Trends
![Six Chart.js Trend Graphs](docs/screenshots/03_six_charts.png)

### Smart Alert Management & Duplicate Suppression Log
![Smart Alert Management](docs/screenshots/04_smart_alerts.png)

### Monitoring Reports & CSV Exports
![Reports and CSV Exports](docs/screenshots/05_reports.png)

---

## 9. Final Project Demonstration Guide
1. Start the server (`.\venv\Scripts\python.exe app.py`) and open `http://127.0.0.1:5000/`.
2. Show the **KPI Cards** (`Total: 12`, `Low: 7`, `High: 5`) and point out the **Educational Prototype Safety Banner**.
3. Compare a **normal** patient (`SIM-PAT-001`), a **temporary variation** patient (`SIM-PAT-004` — dampened noise), and a **gradual deterioration** patient (`SIM-PAT-006`).
4. Open `SIM-PAT-006` (`Details`) to present the **6 Chart.js graphs**, **4 combined warning patterns**, and click **Simulate Next Reading** to show real-time score and chart updates.
5. Open **Smart Alerts** (`/alerts`) to demonstrate **duplicate alert suppression** (`26` suppressed duplicates) and click **Acknowledge** on an active alert.
6. Open **Reports & CSV** (`/reports`) to show the statistical patient report and download CSV files.
