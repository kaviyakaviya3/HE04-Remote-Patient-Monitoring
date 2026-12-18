/**
 * Chart.js Telemetry & Risk Score Renderer for Patient Detail View.
 * Renders 6 interactive charts and updates them live on Simulate Next Reading.
 */

(function () {
  const section = document.getElementById("chartsSection");
  if (!section || typeof Chart === "undefined") return;

  const patientId = section.getAttribute("data-patient-id");
  const chartInstances = {};

  function buildLineChart(canvasId, datasets, yOptions) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return null;
    if (chartInstances[canvasId]) {
      chartInstances[canvasId].destroy();
    }
    chartInstances[canvasId] = new Chart(canvas.getContext("2d"), {
      type: "line",
      data: { labels: [], datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { position: "top", labels: { boxWidth: 12, font: { size: 11 } } },
        },
        scales: {
          x: {
            ticks: { maxRotation: 35, autoSkip: true, maxTicksLimit: 8, font: { size: 10 } },
          },
          y: yOptions || { beginAtZero: false },
        },
      },
    });
    return chartInstances[canvasId];
  }

  function applyChartPayload(payload) {
    const labels = payload.labels || [];
    const s = payload.series || {};

    buildLineChart(
      "chartHeartRate",
      [
        {
          label: "Heart Rate (bpm)",
          data: s.heart_rate || [],
          borderColor: "#dc2626",
          backgroundColor: "rgba(220, 38, 38, 0.1)",
          tension: 0.25,
          fill: true,
        },
      ],
      { suggestedMin: 45, suggestedMax: 145 }
    );
    chartInstances["chartHeartRate"].data.labels = labels;
    chartInstances["chartHeartRate"].update();

    buildLineChart(
      "chartSpO2",
      [
        {
          label: "SpO2 (%)",
          data: s.spo2 || [],
          borderColor: "#0284c7",
          backgroundColor: "rgba(2, 132, 199, 0.12)",
          tension: 0.25,
          fill: true,
        },
      ],
      { suggestedMin: 82, suggestedMax: 100 }
    );
    chartInstances["chartSpO2"].data.labels = labels;
    chartInstances["chartSpO2"].update();

    buildLineChart(
      "chartBP",
      [
        {
          label: "Systolic BP (mmHg)",
          data: s.systolic_bp || [],
          borderColor: "#7c3aed",
          backgroundColor: "rgba(124, 58, 237, 0.08)",
          tension: 0.25,
        },
        {
          label: "Diastolic BP (mmHg)",
          data: s.diastolic_bp || [],
          borderColor: "#a78bfa",
          backgroundColor: "rgba(167, 139, 250, 0.08)",
          tension: 0.25,
        },
      ],
      { suggestedMin: 45, suggestedMax: 165 }
    );
    chartInstances["chartBP"].data.labels = labels;
    chartInstances["chartBP"].update();

    buildLineChart(
      "chartTemp",
      [
        {
          label: "Temperature (°C)",
          data: s.temperature || [],
          borderColor: "#d97706",
          backgroundColor: "rgba(217, 119, 6, 0.12)",
          tension: 0.25,
          fill: true,
        },
      ],
      { suggestedMin: 35.5, suggestedMax: 40.0 }
    );
    chartInstances["chartTemp"].data.labels = labels;
    chartInstances["chartTemp"].update();

    buildLineChart(
      "chartRR",
      [
        {
          label: "Respiratory Rate (/min)",
          data: s.respiratory_rate || [],
          borderColor: "#0f766e",
          backgroundColor: "rgba(15, 118, 110, 0.12)",
          tension: 0.25,
          fill: true,
        },
      ],
      { suggestedMin: 10, suggestedMax: 32 }
    );
    chartInstances["chartRR"].data.labels = labels;
    chartInstances["chartRR"].update();

    buildLineChart(
      "chartRiskScore",
      [
        {
          label: "Prototype Risk Score",
          data: s.risk_scores || [],
          borderColor: "#be123c",
          backgroundColor: "rgba(190, 18, 60, 0.14)",
          tension: 0.2,
          fill: true,
        },
      ],
      { beginAtZero: true, suggestedMax: 14 }
    );
    chartInstances["chartRiskScore"].data.labels = labels;
    chartInstances["chartRiskScore"].update();
  }

  async function loadCharts() {
    try {
      const resp = await fetch(`/api/patients/${patientId}/charts`);
      if (!resp.ok) return;
      const payload = await resp.json();
      applyChartPayload(payload);
    } catch (err) {
      console.error("Failed to load patient charts:", err);
    }
  }

  // Intercept Simulate Next Reading form to provide live AJAX chart & summary updates
  const simForm = document.getElementById("simulateNextForm");
  const simBtn = document.getElementById("simulateNextBtn");
  if (simForm && simBtn) {
    simForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      simBtn.disabled = true;
      try {
        const resp = await fetch(`/api/patients/${patientId}/simulate-next`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        });
        if (!resp.ok) {
          simForm.submit();
          return;
        }
        // Reload page smoothly or update charts + refresh overview so table/alerts stay 100% synced
        const data = await resp.json();
        if (data.charts) {
          applyChartPayload(data.charts);
        }
        window.location.reload();
      } catch (err) {
        console.error("Simulation step failed:", err);
        simForm.submit();
      } finally {
        simBtn.disabled = false;
      }
    });
  }

  loadCharts();
})();
