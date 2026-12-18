/**
 * Interactive Live Dashboard Controller for HE-04 Remote Patient Monitoring.
 * Fetches live updates from /api/dashboard, supports alert acknowledgement,
 * client-side filtering, and one-click simulated reading progression.
 */

(function () {
  const patientsBody = document.getElementById("dashboardPatientsBody");
  const alertsContainer = document.getElementById("recentAlertsContainer");
  const searchInput = document.getElementById("dashboardSearchInput");
  const priorityFilter = document.getElementById("dashboardPriorityFilter");
  const autoRefreshToggle = document.getElementById("autoRefreshToggle");
  const manualRefreshBtn = document.getElementById("manualRefreshBtn");
  const lastSyncEl = document.getElementById("last-sync-time");

  let refreshTimer = null;

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function priorityBadgeHtml(prio) {
    if (prio === "High") {
      return '<span class="badge badge-priority-high">HIGH PRIORITY</span>';
    }
    if (prio === "Medium") {
      return '<span class="badge badge-priority-medium">MEDIUM PRIORITY</span>';
    }
    return '<span class="badge badge-priority-low">LOW PRIORITY</span>';
  }

  function applyLocalFilters() {
    if (!patientsBody) return;
    const term = (searchInput ? searchInput.value : "").trim().toLowerCase();
    const prio = priorityFilter ? priorityFilter.value : "";

    patientsBody.querySelectorAll("tr[data-search]").forEach((row) => {
      const hay = row.getAttribute("data-search") || "";
      const rowPrio = row.getAttribute("data-priority") || "";
      const matchSearch = !term || hay.includes(term);
      const matchPrio = !prio || rowPrio === prio;
      row.style.display = matchSearch && matchPrio ? "" : "none";
    });
  }

  function renderPatientsRows(patients) {
    if (!patientsBody) return;
    if (!patients.length) {
      patientsBody.innerHTML =
        '<tr><td colspan="9" class="text-center text-muted py-4">No patients registered yet.</td></tr>';
      return;
    }

    patientsBody.innerHTML = patients
      .map((entry) => {
        const p = entry.patient;
        const r = entry.latest_reading;
        const a = entry.latest_assessment;
        const prio = a ? a.priority_level : "Low";
        const score = a ? Number(a.risk_score).toFixed(2) : "0.00";
        const flags =
          a && a.pattern_flags && a.pattern_flags.length
            ? `<div class="small text-muted mt-1" style="font-size:0.72rem;">${escapeHtml(
                a.pattern_flags.join(", ")
              )}</div>`
            : "";

        const vitalsCells = r
          ? `<td class="text-end tabular-nums">${Number(r.heart_rate).toFixed(0)}</td>
             <td class="text-end tabular-nums">${Number(r.spo2).toFixed(1)}%</td>
             <td class="text-end tabular-nums">${Number(r.systolic_bp).toFixed(0)}/${Number(
              r.diastolic_bp
            ).toFixed(0)}</td>
             <td class="text-end tabular-nums">${Number(r.temperature).toFixed(1)}°C</td>
             <td class="text-end tabular-nums">${Number(r.respiratory_rate).toFixed(0)}</td>`
          : '<td colspan="5" class="text-center text-muted small">No readings yet</td>';

        const searchMeta = `${p.patient_code} ${p.full_name} ${p.ward} ${p.scenario_tag}`.toLowerCase();

        return `
          <tr data-search="${escapeHtml(searchMeta)}" data-priority="${escapeHtml(prio)}">
            <td>
              <div class="fw-semibold">
                <a href="/patients/${p.id}" class="text-decoration-none">${escapeHtml(
          p.full_name
        )}</a>
              </div>
              <div class="small text-muted">
                ${escapeHtml(p.patient_code)} &bull; ${escapeHtml(p.ward)} (${escapeHtml(
          p.bed_number
        )})
                <span class="badge badge-simulated ms-1">SIM</span>
              </div>
            </td>
            ${vitalsCells}
            <td class="text-end fw-bold tabular-nums">${score}</td>
            <td>${priorityBadgeHtml(prio)}${flags}</td>
            <td class="text-end text-nowrap">
              <button type="button" class="btn btn-outline-primary btn-sm sim-next-btn" data-patient-id="${
                p.id
              }" title="Generate next simulated 30-min reading">
                <i class="bi bi-plus-circle"></i> Sim Step
              </button>
              <a href="/patients/${p.id}" class="btn btn-primary btn-sm">Details</a>
            </td>
          </tr>
        `;
      })
      .join("");

    applyLocalFilters();
  }

  function renderRecentAlerts(alerts) {
    if (!alertsContainer) return;
    const top = alerts.slice(0, 6);
    if (!top.length) {
      alertsContainer.innerHTML =
        '<div class="p-4 text-center text-muted small">No non-suppressed alerts recorded.</div>';
      return;
    }

    alertsContainer.innerHTML = top
      .map((al) => {
        const cls =
          al.severity === "High"
            ? "badge-priority-high"
            : al.severity === "Medium"
            ? "badge-priority-medium"
            : "badge-priority-low";
        const ackBtn =
          al.status === "Active"
            ? `<button type="button" class="btn btn-sm btn-outline-success ack-alert-btn" data-alert-id="${al.id}">Acknowledge</button>`
            : "";

        return `
          <div class="list-group-item">
            <div class="d-flex justify-content-between align-items-start gap-2">
              <div>
                <span class="badge ${cls} me-1">${escapeHtml(
          String(al.severity).toUpperCase()
        )}</span>
                <a href="/patients/${al.patient_id}" class="fw-semibold text-decoration-none">${escapeHtml(
          al.patient_code
        )}</a>
                <span class="badge bg-light text-dark border ms-1">${escapeHtml(al.status)}</span>
              </div>
              ${ackBtn}
            </div>
            <div class="small fw-semibold mt-1">${escapeHtml(al.title)}</div>
            <div class="small text-muted">${escapeHtml(al.message)}</div>
            <div class="text-muted mt-1" style="font-size:0.72rem;">
              <i class="bi bi-clock me-1"></i>${escapeHtml(al.created_at)}
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function refreshDashboard() {
    try {
      const resp = await fetch("/api/dashboard", {
        headers: { Accept: "application/json" },
      });
      if (!resp.ok) return;
      const data = await resp.json();
      const s = data.summary;

      const map = {
        "kpi-total": s.total_patients,
        "kpi-low": s.normal_low_count,
        "kpi-medium": s.medium_priority_count,
        "kpi-high": s.high_priority_count,
        activeAlertsBadge: s.active_alerts_count,
        suppressedAlertsBadge: s.suppressed_alerts_count,
        "sum-active": s.active_alerts_count,
        "sum-acked": s.acknowledged_alerts_count,
        "sum-suppressed": s.suppressed_alerts_count,
        "sum-resolved": s.resolved_alerts_count,
      };
      Object.entries(map).forEach(([id, val]) => {
        const el = document.getElementById(id);
        if (el) el.textContent = val;
      });

      renderPatientsRows(data.patients || []);
      renderRecentAlerts(data.recent_alerts || []);

      if (lastSyncEl) {
        lastSyncEl.textContent = new Date().toLocaleTimeString();
      }
    } catch (err) {
      console.error("Dashboard refresh failed:", err);
    }
  }

  document.addEventListener("click", async (event) => {
    const simBtn = event.target.closest(".sim-next-btn");
    if (simBtn) {
      const patientId = simBtn.getAttribute("data-patient-id");
      simBtn.disabled = true;
      try {
        await fetch(`/api/patients/${patientId}/simulate-next`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({}),
        });
        await refreshDashboard();
      } finally {
        simBtn.disabled = false;
      }
      return;
    }

    const ackBtn = event.target.closest(".ack-alert-btn");
    if (ackBtn) {
      const alertId = ackBtn.getAttribute("data-alert-id");
      ackBtn.disabled = true;
      try {
        await fetch(`/api/alerts/${alertId}/acknowledge`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ acknowledged_by: "Dashboard Operator" }),
        });
        await refreshDashboard();
      } finally {
        ackBtn.disabled = false;
      }
    }
  });

  if (searchInput) searchInput.addEventListener("input", applyLocalFilters);
  if (priorityFilter) priorityFilter.addEventListener("change", applyLocalFilters);
  if (manualRefreshBtn) manualRefreshBtn.addEventListener("click", refreshDashboard);

  function syncTimer() {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
    if (autoRefreshToggle && autoRefreshToggle.checked) {
      refreshTimer = setInterval(refreshDashboard, 15000);
    }
  }

  if (autoRefreshToggle) {
    autoRefreshToggle.addEventListener("change", syncTimer);
    syncTimer();
  }
})();
