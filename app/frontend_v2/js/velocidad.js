// Velocidad Controller for DryMill 2.0 V2
document.addEventListener("DOMContentLoaded", () => {
    initVelocidadPage();
});

let currentChart = null;
let currentLugsChart = null;
let currentBucketMinutes = 10;
let activeShift = null;
let speedData = null; // Store the raw API response for filtering

async function initVelocidadPage() {
    setupBucketButtons();
    setupProgramFilter();
    await checkActiveShift();
    await loadSpeedData(currentBucketMinutes);
}

function setupBucketButtons() {
    const buttons = document.querySelectorAll(".bucket-btn");
    buttons.forEach(btn => {
        btn.addEventListener("click", async (e) => {
            buttons.forEach(b => b.classList.remove("active"));
            e.target.classList.add("active");
            currentBucketMinutes = parseInt(e.target.dataset.minutes);
            await loadSpeedData(currentBucketMinutes);
        });
    });
}

function setupProgramFilter() {
    const filterSelect = document.getElementById("program-filter");
    if (filterSelect) {
        filterSelect.addEventListener("change", () => {
            applyProgramFilter();
        });
    }
}

function populateProgramFilter(programasKpis) {
    const filterSelect = document.getElementById("program-filter");
    if (!filterSelect) return;

    const currentSelected = filterSelect.value;
    
    // Clear dynamic options (leave only "Todos los programas")
    filterSelect.innerHTML = '<option value="all">Todos los programas</option>';
    
    if (programasKpis && Array.isArray(programasKpis)) {
        programasKpis.forEach(prog => {
            const id = prog.id_programa;
            if (!id) return;
            const name = prog.nombre_programa || prog.program_name || `Programa ${prog.orden_programa || id}`;
            const opt = document.createElement("option");
            opt.value = id;
            opt.textContent = name;
            filterSelect.appendChild(opt);
        });
    }

    // Restore selection if possible
    if (currentSelected && [...filterSelect.options].some(o => o.value === currentSelected)) {
        filterSelect.value = currentSelected;
    } else {
        filterSelect.value = "all";
    }
}

function applyProgramFilter() {
    if (!speedData) {
        resetKPIs();
        resetChart();
        return;
    }

    const filterSelect = document.getElementById("program-filter");
    const selectedValue = filterSelect ? filterSelect.value : "all";

    let normalizedKPI = {};
    let filteredItems = [];

    if (selectedValue === "all") {
        // Use global_summary
        const g = speedData.global_summary || {};
        normalizedKPI = {
            potential_lpm: g.potencial_global_lpm,
            real_lpm: g.velocidad_real_global_lpm,
            compliance_percent: g.cumplimiento_velocidad_global_percent,
            lugs_filled: g.lugs_llenos_global,
            lugs_total: g.lugs_total_global,
            lugs_compliance_percent: g.cumplimiento_lugs_global_percent,
            minutes_stopped: g.minutos_detenido_global,
            availability_percent: g.disponibilidad_global_percent
        };

        // Fallback to legacy summary if global_summary is missing
        if (!speedData.global_summary && speedData.summary) {
            const s = speedData.summary;
            normalizedKPI.potential_lpm = s.potential_lpm_avg;
            normalizedKPI.real_lpm = s.real_lpm_avg;
            normalizedKPI.compliance_percent = s.cumplimiento_percent;
            normalizedKPI.lugs_filled = s.bmr_pieces_total;
            normalizedKPI.lugs_total = s.bmw_pieces_total;
            normalizedKPI.lugs_compliance_percent = s.lug_fill_percent;
        }

        filteredItems = speedData.items || [];
    } else {
        // Specific program
        const prog = (speedData.programas_kpis || []).find(p => String(p.id_programa) === String(selectedValue));
        if (prog) {
            const potLpm = prog.potencial_lpm || 0;
            const realLpm = prog.velocidad_real_limpia_lpm || 0;
            const complVel = potLpm > 0 ? (realLpm / potLpm) * 100 : 0;
            
            const lugsTotal = prog.lugs_total_programa || 0;
            const lugsFilled = prog.lugs_llenos_programa || 0;
            const complLugs = lugsTotal > 0 ? (lugsFilled / lugsTotal) * 100 : 0;

            normalizedKPI = {
                potential_lpm: potLpm,
                real_lpm: realLpm,
                compliance_percent: complVel,
                lugs_filled: lugsFilled,
                lugs_total: lugsTotal,
                lugs_compliance_percent: complLugs,
                minutes_stopped: prog.minutos_detenido_programa,
                availability_percent: prog.disponibilidad_programa_percent
            };
        }

        // Filter items
        filteredItems = (speedData.items || []).filter(item => 
            String(item.program_id) === String(selectedValue) || 
            String(item.id_programa) === String(selectedValue)
        );
    }

    renderKPIs(normalizedKPI);
    renderChart(filteredItems);
    renderLugsChart(filteredItems);
    renderBucketsTable(filteredItems);

    // Call legacy mixers safely
    renderProductMix(speedData.product_mix);
    renderLugsCounter(selectedValue === "all" ? speedData.summary : null, speedData.lug_counter);
}

async function checkActiveShift() {
    const warningEl = document.getElementById("no-active-turn-warning");
    try {
        activeShift = await window.apiClientV2.getTurnoActivo();
        if (!activeShift) {
            if (warningEl) warningEl.style.display = "flex";
        } else {
            if (warningEl) warningEl.style.display = "none";
        }
    } catch (e) {
        console.warn("Error checking active shift:", e);
        if (warningEl) warningEl.style.display = "flex";
    }
}

function resetKPIs() {
    const kpis = [
        "kpi-potencial", 
        "kpi-velocidad", 
        "kpi-cumplimiento", 
        "kpi-lugs", 
        "kpi-lugs-cumplimiento",
        "kpi-detenido",
        "kpi-disponibilidad"
    ];
    kpis.forEach(id => {
        const el = document.getElementById(id);
        if (el) {
            el.textContent = "---";
            if(el.classList.contains("kpi-value")) {
                el.className = "kpi-value";
            }
        }
    });
}

function resetChart() {
    if (currentChart) {
        currentChart.destroy();
        currentChart = null;
    }
    if (currentLugsChart) {
        currentLugsChart.destroy();
        currentLugsChart = null;
    }
    const chartWrapper = document.getElementById("chart-wrapper");
    if (chartWrapper) chartWrapper.style.display = "none";

    const canvas = document.getElementById("lugs-chart");
    if (canvas) {
        const card = canvas.closest(".card");
        if (card) card.style.display = "none";
    }
}

function showError(msg) {
    const banner = document.getElementById("status-banner");
    const text = document.getElementById("status-banner-text");
    if (!banner || !text) return;
    banner.style.backgroundColor = "var(--state-stopped)";
    text.textContent = msg;
    banner.style.display = "flex";
}

function hideBanner() {
    const banner = document.getElementById("status-banner");
    if (banner) banner.style.display = "none";
}

async function loadSpeedData(bucketMinutes) {
    hideBanner();
    const loadingEl = document.getElementById("chart-loading");
    if (loadingEl) loadingEl.style.display = "flex";
    
    const wrapperEl = document.getElementById("chart-wrapper");
    if (wrapperEl) wrapperEl.style.display = "none";

    const canvas = document.getElementById("lugs-chart");
    if (canvas) {
        const card = canvas.closest(".card");
        if (card) card.style.display = "none";
    }

    try {
        const res = await window.apiClientV2.getSpeedShiftSeries(bucketMinutes);
        
        if (loadingEl) loadingEl.style.display = "none";
        
        if (res && res.status === "ok") {
            speedData = res;
            populateProgramFilter(res.programas_kpis);
            applyProgramFilter();
        } else {
            speedData = null;
            showError("La API no devolvió una respuesta válida de velocidad.");
            resetKPIs();
            resetChart();
        }
    } catch (e) {
        speedData = null;
        if (loadingEl) loadingEl.style.display = "none";
        showError("Error al cargar datos de velocidad: " + e.message);
        resetKPIs();
        resetChart();
    }
}

function renderKPIs(normalized) {
    if (!normalized || Object.keys(normalized).length === 0) {
        resetKPIs();
        return;
    }

    // 1. Potential Line
    const potentialVal = normalized.potential_lpm;
    const potencialEl = document.getElementById("kpi-potencial");
    if (potencialEl) {
        if (potentialVal !== undefined && potentialVal !== null) {
            potencialEl.textContent = `${Number(potentialVal).toFixed(1)} LPM`;
        } else {
            potencialEl.textContent = "Sin datos";
        }
    }

    // 2. Real Speed
    const realVal = normalized.real_lpm;
    const velocidadEl = document.getElementById("kpi-velocidad");
    if (velocidadEl) {
        if (realVal !== undefined && realVal !== null) {
            velocidadEl.textContent = `${Number(realVal).toFixed(1)} LPM`;
        } else {
            velocidadEl.textContent = "Sin datos";
        }
    }

    // 3. Speed Compliance %
    const compliance = normalized.compliance_percent;
    const cumplimientoEl = document.getElementById("kpi-cumplimiento");
    if (cumplimientoEl) {
        if (compliance !== undefined && compliance !== null) {
            cumplimientoEl.textContent = `${Number(compliance).toFixed(1)}%`;
            cumplimientoEl.className = "kpi-value " + (compliance >= 90 ? "positive" : compliance >= 70 ? "warning" : "negative");
        } else {
            cumplimientoEl.textContent = "Sin datos";
            cumplimientoEl.className = "kpi-value";
        }
    }

    // 4. Lugs counts
    const bmw = normalized.lugs_total; // BMW = total
    const bmr = normalized.lugs_filled; // BMR = filled
    const lugsEl = document.getElementById("kpi-lugs");
    if (lugsEl) {
        if (bmw !== undefined && bmr !== undefined && bmw !== null && bmr !== null) {
            lugsEl.textContent = `${bmw} / ${bmr}`;
        } else {
            lugsEl.textContent = "Sin datos";
        }
    }

    // 5. Lug Fill Compliance %
    const fillPct = normalized.lugs_compliance_percent;
    const fillEl = document.getElementById("kpi-lugs-cumplimiento");
    if (fillEl) {
        if (fillPct !== undefined && fillPct !== null) {
            fillEl.textContent = `${Number(fillPct).toFixed(1)}%`;
            fillEl.className = "kpi-value " + (fillPct >= 85 ? "positive" : fillPct >= 65 ? "warning" : "negative");
        } else {
            fillEl.textContent = "Sin datos";
            fillEl.className = "kpi-value";
        }
    }

    // 6. Tiempo Detenido
    const detenido = normalized.minutes_stopped;
    const detenidoEl = document.getElementById("kpi-detenido");
    if (detenidoEl) {
        if (detenido !== undefined && detenido !== null) {
            detenidoEl.textContent = `${Number(detenido).toFixed(0)} min`;
        } else {
            detenidoEl.textContent = "Sin datos";
        }
    }

    // 7. Disponibilidad
    const disp = normalized.availability_percent;
    const dispEl = document.getElementById("kpi-disponibilidad");
    if (dispEl) {
        if (disp !== undefined && disp !== null) {
            dispEl.textContent = `${Number(disp).toFixed(1)}%`;
            dispEl.className = "kpi-value " + (disp >= 90 ? "positive" : disp >= 70 ? "warning" : "negative");
        } else {
            dispEl.textContent = "Sin datos";
            dispEl.className = "kpi-value";
        }
    }
}

function renderChart(items) {
    const wrapper = document.getElementById("chart-wrapper");
    if (wrapper) wrapper.style.display = "block";
    
    const canvas = document.getElementById("speed-chart");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    
    if (currentChart) {
        currentChart.destroy();
    }

    if (!items || items.length === 0) {
        ctx.clearRect(0, 0, ctx.canvas.width, ctx.canvas.height);
        return;
    }

    const labels = items.map(item => item.label);
    const realData = items.map(item => item.real_lpm);
    const potentialData = items.map(item => item.potential_lpm);
    const programmedData = items.map(item => item.speed_programmed || 0);

    // Grid color & style
    const gridStyle = {
        color: '#28374c',
        borderColor: '#28374c'
    };

    currentChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Velocidad Real (LPM)',
                    data: realData,
                    borderColor: '#10b981', // Neon Emerald
                    backgroundColor: 'rgba(16, 185, 129, 0.05)',
                    borderWidth: 3,
                    fill: true,
                    tension: 0.3
                },
                {
                    label: 'Potencial Exigible (LPM)',
                    data: potentialData,
                    borderColor: '#2563eb', // Electric Blue
                    backgroundColor: 'transparent',
                    borderWidth: 2,
                    borderDash: [5, 5],
                    fill: false,
                    tension: 0.1
                },
                {
                    label: 'Velocidad Programada (LPM)',
                    data: programmedData,
                    borderColor: '#8b5cf6', // Electric Purple
                    backgroundColor: 'transparent',
                    borderWidth: 2,
                    borderDash: [2, 4],
                    fill: false,
                    tension: 0.1
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: {
                    grid: gridStyle,
                    ticks: {
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 11 }
                    }
                },
                y: {
                    grid: gridStyle,
                    ticks: {
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 11 }
                    },
                    min: 0
                }
            },
            plugins: {
                legend: {
                    labels: {
                        color: '#f1f5f9',
                        font: { family: 'Outfit', size: 12 }
                    }
                }
            }
        }
    });
}

function renderLugsChart(items) {
    const canvas = document.getElementById("lugs-chart");
    if (!canvas) return;

    const card = canvas.closest(".card");

    if (currentLugsChart) {
        currentLugsChart.destroy();
        currentLugsChart = null;
    }

    if (!items || items.length === 0) {
        if (card) card.style.display = "none";
        return;
    }

    if (card) card.style.display = "block";

    const labels = [];
    const totalData = [];
    const filledData = [];
    const emptyData = [];

    items.forEach(item => {
        labels.push(item.label);
        const total = item.bmr_pieces_count || 0; // BMR = total lugs
        const filled = item.bmw_pieces_count || 0; // BMW = lugs filled
        if (filled > total) {
            console.warn(`Advertencia: lugs_llenos (${filled}) mayor a lugs_total (${total}) en bucket ${item.label}`);
        }
        const empty = Math.max(total - filled, 0);
        totalData.push(total);
        filledData.push(filled);
        emptyData.push(empty);
    });

    const ctx = canvas.getContext("2d");
    const gridStyle = {
        color: '#28374c',
        borderColor: '#28374c'
    };

    currentLugsChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Lugs Llenos',
                    data: filledData,
                    borderColor: '#2ecc71', // verde esmeralda
                    backgroundColor: 'rgba(46, 204, 113, 0.1)',
                    fill: false,
                    tension: 0.2,
                    pointRadius: 3
                },
                {
                    label: 'Lugs Totales',
                    data: totalData,
                    borderColor: '#3498db', // azul
                    backgroundColor: 'rgba(52, 152, 219, 0.1)',
                    fill: false,
                    tension: 0.2,
                    pointRadius: 3
                },
                {
                    label: 'Lugs Vacíos',
                    data: emptyData,
                    borderColor: '#f1c40f', // ámbar
                    backgroundColor: 'rgba(241, 196, 15, 0.1)',
                    fill: false,
                    tension: 0.2,
                    pointRadius: 3
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: {
                    grid: gridStyle,
                    ticks: {
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 11 }
                    }
                },
                y: {
                    grid: gridStyle,
                    ticks: {
                        color: '#94a3b8',
                        font: { family: 'Inter', size: 11 }
                    },
                    beginAtZero: true
                }
            },
            plugins: {
                legend: {
                    labels: {
                        color: '#f1f5f9',
                        font: { family: 'Outfit', size: 12 }
                    }
                },
                tooltip: {
                    callbacks: {
                        label: function(context) {
                            const label = context.dataset.label || '';
                            const value = context.parsed.y;
                            return `${label}: ${value}`;
                        }
                    }
                }
            }
        }
    });
}

function renderProductMix(mix) {
    const tbody = document.getElementById("mix-table-body");
    const container = document.getElementById("mix-table-container");
    const emptyEl = document.getElementById("mix-empty");

    if (!tbody || !container || !emptyEl) return;

    if (!mix || mix.length === 0) {
        container.style.display = "none";
        emptyEl.style.display = "block";
        return;
    }

    tbody.innerHTML = "";
    mix.forEach(item => {
        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td>${item.product_name || item.product_id}</td>
            <td style="text-align: right; font-weight: 600;">${item.pieces_count}</td>
            <td style="text-align: right; color: var(--accent-blue); font-weight: 700;">${item.share_percent.toFixed(1)}%</td>
        `;
        tbody.appendChild(tr);
    });

    emptyEl.style.display = "none";
    container.style.display = "block";
}

function renderLugsCounter(sum, counter) {
    const sourceEl = document.getElementById("lugs-source");
    const snapsEl = document.getElementById("lugs-snapshots-count");
    const piecesTotalEl = document.getElementById("pieces-total-count");
    const piecesExpEl = document.getElementById("pieces-expected-count");

    if (sourceEl) sourceEl.textContent = counter ? counter.source : "Sin datos";
    if (snapsEl) snapsEl.textContent = counter ? counter.snapshots_count : "Sin datos";
    
    if (sum) {
        if (piecesTotalEl) piecesTotalEl.textContent = sum.pieces_total !== undefined ? `${sum.pieces_total} piezas` : "Sin datos";
        if (piecesExpEl) piecesExpEl.textContent = sum.expected_total !== undefined ? `${sum.expected_total.toFixed(0)} piezas` : "Sin datos";
    } else {
        if (piecesTotalEl) piecesTotalEl.textContent = "Sin datos";
        if (piecesExpEl) piecesExpEl.textContent = "Sin datos";
    }
}

function renderBucketsTable(items) {
    const tbody = document.getElementById("buckets-table-body");
    const emptyEl = document.getElementById("buckets-empty");

    if (!tbody) return;

    if (!items || items.length === 0) {
        tbody.innerHTML = "";
        if (emptyEl) emptyEl.style.display = "block";
        return;
    }

    tbody.innerHTML = "";
    items.forEach(item => {
        const tr = document.createElement("tr");

        const hasReal = item.real_lpm !== undefined && item.real_lpm !== null;
        const hasPot = item.potential_lpm !== undefined && item.potential_lpm !== null;
        
        const complianceVal = item.cumplimiento_percent;
        const complianceText = complianceVal !== undefined && complianceVal !== null 
            ? `<span class="status-badge ${complianceVal >= 90 ? 'active' : complianceVal >= 70 ? 'warning' : 'stopped'}" style="font-size: 11px;">${complianceVal.toFixed(1)}%</span>`
            : "Sin datos";

        const fillVal = item.lug_fill_percent;
        const fillText = fillVal !== undefined && fillVal !== null
            ? `<span class="status-badge ${fillVal >= 85 ? 'active' : fillVal >= 65 ? 'warning' : 'stopped'}" style="font-size: 11px;">${fillVal.toFixed(1)}%</span>`
            : "Sin datos";

        tr.innerHTML = `
            <td>${item.label}</td>
            <td><strong>${item.program_name || 'Sin programa'}</strong></td>
            <td style="text-align: right;">${hasReal ? Number(item.real_lpm).toFixed(1) + ' LPM' : 'Sin datos'}</td>
            <td style="text-align: right;">${hasPot ? Number(item.potential_lpm).toFixed(1) + ' LPM' : 'Sin datos'}</td>
            <td style="text-align: right;">${complianceText}</td>
            <td style="text-align: right; color: var(--text-secondary);">${item.bmw_pieces_count} / ${item.bmr_pieces_count}</td>
            <td style="text-align: right;">${fillText}</td>
        `;
        tbody.appendChild(tr);
    });

    if (emptyEl) emptyEl.style.display = "none";
}
