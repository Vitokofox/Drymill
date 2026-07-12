// Reportes Controller for DryMill 2.0 V2
document.addEventListener("DOMContentLoaded", () => {
    initReportesPage();
});

function initReportesPage() {
    setupDefaultDates();

    // Bind Filter Form Events
    document.getElementById("report-filter-form").addEventListener("submit", handleGenerateReport);
    document.getElementById("btn-export-excel").addEventListener("click", handleExportExcel);
}

function setupDefaultDates() {
    const now = new Date();
    // Default start date: 12 hours ago
    const start = new Date(now.getTime() - 12 * 60 * 60 * 1000);

    document.getElementById("rep-start-date").value = formatDateForInput(start);
    document.getElementById("rep-end-date").value = formatDateForInput(now);
}

function formatDateForInput(date) {
    const tzoffset = date.getTimezoneOffset() * 60000;
    const localISOTime = (new Date(date - tzoffset)).toISOString().slice(0, 16);
    return localISOTime;
}

async function handleGenerateReport(e) {
    e.preventDefault();
    hideBanner();
    
    const startInput = document.getElementById("rep-start-date").value;
    const endInput = document.getElementById("rep-end-date").value;

    if (!startInput || !endInput) return;

    // Convert local inputs to ISO-8601 strings
    const startIso = new Date(startInput).toISOString();
    const endIso = new Date(endInput).toISOString();

    const loadingEl = document.getElementById("report-loading");
    const resultsEl = document.getElementById("report-results");
    const emptyEl = document.getElementById("report-empty");
    const exportBtn = document.getElementById("btn-export-excel");
    const degradedWarning = document.getElementById("degraded-report-warning");

    loadingEl.style.display = "flex";
    resultsEl.style.display = "none";
    emptyEl.style.display = "none";
    degradedWarning.style.display = "none";
    exportBtn.disabled = true;

    try {
        const url = `/api/reports/summary?start=${encodeURIComponent(startIso)}&end=${encodeURIComponent(endIso)}`;
        const res = await window.apiClientV2._requestJson(url);
        
        loadingEl.style.display = "none";

        if (res && res.status === "ok") {
            const metrics = res.metrics || {};
            
            // Headline KPIs
            document.getElementById("rep-kpi-total").textContent = metrics.total_pieces !== undefined ? metrics.total_pieces.toLocaleString() : "Sin datos";
            document.getElementById("rep-kpi-volumen").textContent = metrics.vol_production_m3 !== undefined ? `${metrics.vol_production_m3.toFixed(3)} m³` : "Sin datos";
            document.getElementById("rep-kpi-ppm").textContent = metrics.ppm !== undefined ? `${metrics.ppm.toFixed(1)} PPM` : "Sin datos";
            
            const foVal = metrics.fo_percent;
            if (foVal !== undefined && foVal !== null) {
                document.getElementById("rep-kpi-fo").textContent = `${foVal.toFixed(1)}%`;
                document.getElementById("rep-kpi-fo-footer").textContent = `Fórmula de Ocupación (${metrics.fo_method || '---'})`;
            } else {
                document.getElementById("rep-kpi-fo").textContent = "Sin datos";
                document.getElementById("rep-kpi-fo-footer").textContent = "Sin datos";
            }

            // Quality Control Card
            document.getElementById("rep-accepted-pieces").textContent = metrics.accepted_pieces !== undefined ? metrics.accepted_pieces.toLocaleString() : "Sin datos";
            document.getElementById("rep-rejected-pieces").textContent = metrics.reject_count !== undefined ? metrics.reject_count.toLocaleString() : "Sin datos";
            document.getElementById("rep-reject-pct").textContent = metrics.reject_percent !== undefined ? `${metrics.reject_percent.toFixed(2)}%` : "Sin datos";
            document.getElementById("rep-yield-pct").textContent = metrics.yield_percent !== undefined ? `${metrics.yield_percent.toFixed(2)}%` : "Sin datos";

            // Capacidad y Gaps
            document.getElementById("rep-shortage-minutes").textContent = metrics.wood_shortage_minutes !== undefined ? `${metrics.wood_shortage_minutes.toFixed(1)} min` : "Sin datos";
            document.getElementById("rep-shortage-events").textContent = metrics.wood_shortage_events !== undefined ? metrics.wood_shortage_events : "Sin datos";
            document.getElementById("rep-potencial-avg").textContent = metrics.fo_restriction_lpm_avg !== undefined ? `${metrics.fo_restriction_lpm_avg.toFixed(1)} LPM` : "Sin datos";
            document.getElementById("rep-base-lpm").textContent = metrics.target_lpm_base !== undefined ? `${metrics.target_lpm_base.toFixed(1)} LPM` : "Sin datos";

            // Empaquetado St1
            document.getElementById("rep-stacker-packages").textContent = metrics.stacker1_packages_closed !== undefined ? metrics.stacker1_packages_closed : "Sin datos";
            document.getElementById("rep-stacker-effectiveness").textContent = metrics.stacker1_stacking_effectiveness_percent !== undefined ? `${metrics.stacker1_stacking_effectiveness_percent.toFixed(1)}%` : "Sin datos";
            
            const st2Pieces = metrics.stacker2_pieces || metrics.staker2_pieces;
            const st2Usage = metrics.stacker2_usage_percent || metrics.staker2_usage_percent;
            document.getElementById("rep-stacker2-pieces").textContent = st2Pieces !== undefined ? st2Pieces.toLocaleString() : "Sin datos";
            document.getElementById("rep-stacker-capacity").textContent = st2Usage !== undefined ? `${st2Usage.toFixed(1)}%` : "Sin datos";

            // Warning if degraded mode
            if (res.degraded_mode) {
                degradedWarning.style.display = "flex";
            }

            resultsEl.style.display = "flex";
            exportBtn.disabled = false;
        } else {
            showError("El servidor devolvió un formato de reporte inesperado.");
            emptyEl.style.display = "block";
        }
    } catch (err) {
        loadingEl.style.display = "none";
        emptyEl.style.display = "block";
        showError("Error al generar el reporte del período: " + err.message);
    }
}

async function handleExportExcel() {
    const startInput = document.getElementById("rep-start-date").value;
    const endInput = document.getElementById("rep-end-date").value;

    if (!startInput || !endInput) return;

    const startIso = new Date(startInput).toISOString();
    const endIso = new Date(endInput).toISOString();

    const exportBtn = document.getElementById("btn-export-excel");
    exportBtn.disabled = true;
    const originalText = exportBtn.textContent;
    exportBtn.textContent = "Exportando...";

    try {
        const url = `/api/reports/export?start=${encodeURIComponent(startIso)}&end=${encodeURIComponent(endIso)}`;
        const response = await window.apiClientV2.fetch(url);
        
        if (!response.ok) {
            throw new Error(`Código de error HTTP ${response.status}`);
        }

        const blob = await response.blob();
        const downloadUrl = window.URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = downloadUrl;
        a.download = `Reporte_DryMill_2.0_${startInput.slice(0, 10)}.xlsx`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        window.URL.revokeObjectURL(downloadUrl);
    } catch (e) {
        showError("Error al descargar el archivo Excel: " + e.message);
    } finally {
        exportBtn.disabled = false;
        exportBtn.textContent = originalText;
    }
}

function showError(msg) {
    const banner = document.getElementById("status-banner");
    const text = document.getElementById("status-banner-text");
    if (!banner || !text) return;
    banner.style.backgroundColor = "var(--state-stopped)";
    text.textContent = msg;
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth" });
}

function showSuccess(msg) {
    const banner = document.getElementById("status-banner");
    const text = document.getElementById("status-banner-text");
    if (!banner || !text) return;
    banner.style.backgroundColor = "var(--state-active)";
    text.textContent = msg;
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth" });
}

function hideBanner() {
    const banner = document.getElementById("status-banner");
    if (banner) banner.style.display = "none";
}
