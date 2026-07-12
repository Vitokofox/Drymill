// Dashboard Controller for DryMill 2.0 V2
let updateInFlight = false;
let updatePending = false;
let lastUpdateMs = 0;

document.addEventListener("DOMContentLoaded", () => {
    initDashboardPage();
    // Auto-refresh dashboard data every 10 seconds (fallback)
    setInterval(updateDashboardData, 10000);

    // Conectar WebSocket para actualizaciones en tiempo real pieza a pieza
    if (window.wsClient) {
        window.wsClient.addListener((event) => {
            if (event.type === 'message') {
                const payload = event.data;
                if (!payload || payload.type === 'piece_update') {
                    triggerDashboardUpdate();
                }
            }
        });
        window.wsClient.connect();
    }
});

function triggerDashboardUpdate() {
    const nowMs = Date.now();
    // Throttling de 300ms para evitar sobrecarga de peticiones cuando pasan piezas rápido
    if (nowMs - lastUpdateMs < 300) {
        updatePending = true;
        return;
    }
    if (updateInFlight) {
        updatePending = true;
        return;
    }

    updateInFlight = true;
    updatePending = false;
    lastUpdateMs = nowMs;

    updateDashboardData().finally(() => {
        updateInFlight = false;
        if (updatePending) {
            updatePending = false;
            triggerDashboardUpdate();
        }
    });
}

async function initDashboardPage() {
    await updateDashboardData();
}

async function updateDashboardData() {
    hideBanner();
    
    try {
        const activeShift = await window.apiClientV2.getTurnoActivo();
        
        if (activeShift) {
            // Render Shift Details
            document.getElementById("shift-loading").style.display = "none";
            document.getElementById("shift-empty").style.display = "none";
            document.getElementById("shift-details").style.display = "block";
            
            document.getElementById("shift-status-badge").textContent = activeShift.estado;
            document.getElementById("shift-status-badge").className = "status-badge active";
            document.getElementById("shift-date").textContent = activeShift.fecha_turno;
            document.getElementById("shift-name-jornada").textContent = `${activeShift.turno} (${activeShift.jornada})`;
            document.getElementById("shift-supervisor").textContent = activeShift.supervisor || "Sin supervisor";
            document.getElementById("shift-operador").textContent = activeShift.operador || "Sin operador";
            document.getElementById("shift-start").textContent = window.apiClientV2.formatDateTimeLocal(activeShift.hora_inicio);
            document.getElementById("shift-end").textContent = window.apiClientV2.formatDateTimeLocal(activeShift.hora_fin);

            // Load current active program
            await loadActiveProgram();
            
            // Load live Speed series & KPI summary
            await loadLiveKPIs(activeShift.id_turno);
            
            // Load programs list
            await loadProgramsList(activeShift.id_turno);
        } else {
            // Shift is empty
            document.getElementById("shift-loading").style.display = "none";
            document.getElementById("shift-details").style.display = "none";
            document.getElementById("shift-status-badge").textContent = "INACTIVO";
            document.getElementById("shift-status-badge").className = "status-badge stopped";
            document.getElementById("shift-empty").style.display = "block";

            document.getElementById("program-loading").style.display = "none";
            document.getElementById("program-details").style.display = "none";
            document.getElementById("program-status-badge").textContent = "INACTIVO";
            document.getElementById("program-status-badge").className = "status-badge stopped";
            document.getElementById("program-empty").style.display = "block";

            document.getElementById("programs-loading").style.display = "none";
            document.getElementById("programs-table-container").style.display = "none";
            document.getElementById("programs-empty").style.display = "block";

            resetKPIs();
        }
    } catch (e) {
        showError("Error al refrescar información del dashboard: " + e.message);
        document.getElementById("shift-loading").style.display = "none";
        document.getElementById("program-loading").style.display = "none";
        document.getElementById("programs-loading").style.display = "none";
        resetKPIs();
    }
}

async function loadActiveProgram() {
    const loadingEl = document.getElementById("program-loading");
    const detailsEl = document.getElementById("program-details");
    const emptyEl = document.getElementById("program-empty");
    const statusBadge = document.getElementById("program-status-badge");

    try {
        const res = await window.apiClientV2.getProgramaActual();
        loadingEl.style.display = "none";

        const prog = res ? res.program : null;

        if (prog) {
            statusBadge.textContent = prog.estado;
            statusBadge.className = `status-badge ${prog.estado === "ACTIVO" ? "active" : "warning"}`;
            
            document.getElementById("program-orden").textContent = `#${prog.orden_programa}`;
            document.getElementById("program-start").textContent = window.apiClientV2.formatTimeLocal(prog.hora_inicio);
            
            const cepMaq = (prog.maquinas || []).find(m => m.maquina === "CEPILLADORA") || {};
            const sortMaq = (prog.maquinas || []).find(m => m.maquina === "SORTER") || {};

            // Render Cepilladora Machine Details
            document.getElementById("cep-escuadria").textContent = prog.escuadria_cepilladora || (cepMaq.escuadria_id ? cepMaq.escuadria_id.slice(0, 8) : "Sin datos");
            document.getElementById("cep-producto").textContent = prog.producto_cepilladora || (cepMaq.producto_id ? cepMaq.producto_id.slice(0, 8) : "Sin datos");
            document.getElementById("cep-potential").textContent = cepMaq.potencial_lpm !== undefined ? `${cepMaq.potencial_lpm} LPM` : "Sin datos";

            // Render Sorter Machine Details
            document.getElementById("sort-escuadria").textContent = prog.escuadria_sorter || (sortMaq.escuadria_id ? sortMaq.escuadria_id.slice(0, 8) : "Sin datos");
            document.getElementById("sort-producto").textContent = prog.producto_sorter || (sortMaq.producto_id ? sortMaq.producto_id.slice(0, 8) : "Sin datos");
            document.getElementById("sort-potential").textContent = sortMaq.potencial_lpm !== undefined ? `${sortMaq.potencial_lpm} LPM` : "Sin datos";

            emptyEl.style.display = "none";
            detailsEl.style.display = "flex";
        } else {
            statusBadge.textContent = "SIN PROGRAMA";
            statusBadge.className = "status-badge warning";
            detailsEl.style.display = "none";
            emptyEl.style.display = "block";
        }
    } catch (e) {
        console.error("Error al cargar programa activo:", e);
        statusBadge.textContent = "ERROR";
        statusBadge.className = "status-badge stopped";
        detailsEl.style.display = "none";
        emptyEl.style.display = "block";
    }
}

async function loadLiveKPIs(idTurno) {
    try {
        // Fetch active program dashboard stats
        const res = await window.apiClientV2.getActiveProgramDashboard();
        console.log("Dashboard active program:", res);
        
        if (res && res.programa_activo) {
            const activeProg = res.programa_activo;
            
            // 1. Potential Line
            const potentialVal = activeProg.potencial_linea_lpm;
            if (potentialVal !== undefined && potentialVal !== null) {
                document.getElementById("kpi-potencial").textContent = `${potentialVal.toFixed(1)} LPM`;
                document.getElementById("kpi-potencial-footer").textContent = "Ponderación 70% Cep. / 30% Sorter";
            } else {
                document.getElementById("kpi-potencial").textContent = "Sin datos";
                document.getElementById("kpi-potencial-footer").textContent = "Sin datos";
            }

            // 2. Programmed Speed
            const progVal = activeProg.velocidad_programada_lpm;
            if (progVal !== undefined && progVal !== null) {
                document.getElementById("kpi-programada").textContent = `${progVal.toFixed(1)} LPM`;
                const diff = activeProg.diferencia_programada_vs_potencial_lpm;
                if (diff !== undefined && diff !== null) {
                    if (diff > 0) {
                        document.getElementById("kpi-programada-footer").textContent = `+${diff.toFixed(1)} LPM sobre potencial`;
                    } else if (diff < 0) {
                        document.getElementById("kpi-programada-footer").textContent = `${diff.toFixed(1)} LPM bajo potencial`;
                    } else {
                        document.getElementById("kpi-programada-footer").textContent = `Igual al potencial`;
                    }
                } else {
                    document.getElementById("kpi-programada-footer").textContent = "Setpoint del PLC";
                }
            } else {
                document.getElementById("kpi-programada").textContent = "Sin datos";
                document.getElementById("kpi-programada-footer").textContent = "Setpoint del PLC";
            }

            // 3. Real Speed (Clean)
            const realVal = activeProg.velocidad_real_limpia_lpm;
            if (realVal !== undefined && realVal !== null) {
                document.getElementById("kpi-velocidad").textContent = `${realVal.toFixed(1)} LPM`;
                document.getElementById("kpi-velocidad-footer").textContent = "Excluye paradas y colación";
            } else {
                document.getElementById("kpi-velocidad").textContent = "Sin datos";
                document.getElementById("kpi-velocidad-footer").textContent = "Excluye paradas y colación";
            }

            // 4. Speed Compliance %
            const compliance = activeProg.cumplimiento_velocidad_percent;
            if (compliance !== undefined && compliance !== null) {
                const el = document.getElementById("kpi-cumplimiento");
                el.textContent = `${compliance.toFixed(1)}%`;
                el.className = "kpi-value " + (compliance >= 90 ? "positive" : compliance >= 70 ? "warning" : "negative");
                document.getElementById("kpi-cumplimiento-footer").textContent = "Eficiencia de velocidad";
            } else {
                document.getElementById("kpi-cumplimiento").textContent = "Sin datos";
                document.getElementById("kpi-cumplimiento").className = "kpi-value";
                document.getElementById("kpi-cumplimiento-footer").textContent = "Sin datos";
            }

            // 5. Lugs Filled counts
            const bmw = activeProg.lugs_llenos_programa;
            const bmr = activeProg.lugs_total_programa;
            if (bmw !== undefined && bmr !== undefined && bmw !== null && bmr !== null) {
                document.getElementById("kpi-lugs").textContent = `${bmw} / ${bmr}`;
                document.getElementById("kpi-lugs-footer").textContent = "BMW (Llenos) / BMR (Total)";
            } else {
                document.getElementById("kpi-lugs").textContent = "Sin datos";
                document.getElementById("kpi-lugs-footer").textContent = "BMW (Llenos) / BMR (Total)";
            }

            // 6. Lug Fill Compliance %
            const fillPct = activeProg.cumplimiento_lugs_percent;
            if (fillPct !== undefined && fillPct !== null) {
                const el = document.getElementById("kpi-lugs-cumplimiento");
                el.textContent = `${fillPct.toFixed(1)}%`;
                el.className = "kpi-value " + (fillPct >= 85 ? "positive" : fillPct >= 65 ? "warning" : "negative");
                document.getElementById("kpi-lugs-cumplimiento-footer").textContent = "Ocupación de lugs";
            } else {
                document.getElementById("kpi-lugs-cumplimiento").textContent = "Sin datos";
                document.getElementById("kpi-lugs-cumplimiento").className = "kpi-value";
                document.getElementById("kpi-lugs-cumplimiento-footer").textContent = "Sin datos";
            }

            // 7. Downtime minutes
            const detMin = activeProg.minutos_detenido_programa;
            const baseMin = activeProg.minutos_programa_maquina_base;
            if (detMin !== undefined && baseMin !== undefined && detMin !== null && baseMin !== null) {
                document.getElementById("kpi-detenido").textContent = `${detMin.toFixed(1)} min`;
                document.getElementById("kpi-detenido-footer").textContent = `Detenido ${detMin.toFixed(1)} de ${baseMin.toFixed(1)} min base`;
            } else {
                document.getElementById("kpi-detenido").textContent = "Sin datos";
                document.getElementById("kpi-detenido-footer").textContent = "---";
            }

            // 8. Availability %
            const avail = activeProg.disponibilidad_programa_percent;
            if (avail !== undefined && avail !== null) {
                const el = document.getElementById("kpi-disponibilidad");
                el.textContent = `${avail.toFixed(1)}%`;
                el.className = "kpi-value " + (avail >= 90 ? "positive" : avail >= 75 ? "warning" : "negative");
                document.getElementById("kpi-disponibilidad-footer").textContent = "Tiempo operativo vs base";
            } else {
                document.getElementById("kpi-disponibilidad").textContent = "Sin datos";
                document.getElementById("kpi-disponibilidad").className = "kpi-value";
                document.getElementById("kpi-disponibilidad-footer").textContent = "---";
            }

        } else {
            resetKPIs();
        }
    } catch (e) {
        console.warn("Error al cargar KPIs de velocidad/lugs del programa activo:", e);
        resetKPIs();
    }
}

async function loadProgramsList(idTurno) {
    const loadingEl = document.getElementById("programs-loading");
    const emptyEl = document.getElementById("programs-empty");
    const tableContainer = document.getElementById("programs-table-container");
    const tbody = document.getElementById("programs-table-body");

    try {
        const res = await window.apiClientV2.getProgramasTurno(idTurno);
        loadingEl.style.display = "none";

        const programs = res.programas || [];
        if (programs.length > 0) {
            tbody.innerHTML = "";
            programs.forEach(prog => {
                const tr = document.createElement("tr");

                const cepMaq = (prog.maquinas || []).find(m => m.maquina === "CEPILLADORA") || {};
                const sortMaq = (prog.maquinas || []).find(m => m.maquina === "SORTER") || {};

                const cepInfo = prog.escuadria_cepilladora 
                    ? `${prog.escuadria_cepilladora} / ${prog.producto_cepilladora || '---'}`
                    : `Esc: ${cepMaq.escuadria_id ? cepMaq.escuadria_id.slice(0,8) : '---'}`;

                const sortInfo = prog.escuadria_sorter 
                    ? `${prog.escuadria_sorter} / ${prog.producto_sorter || '---'}`
                    : `Esc: ${sortMaq.escuadria_id ? sortMaq.escuadria_id.slice(0,8) : '---'}`;

                const isActivo = prog.estado === "ACTIVO";

                tr.innerHTML = `
                    <td>${prog.orden_programa}</td>
                    <td><span class="status-badge ${isActivo ? 'active' : prog.estado === 'CERRADO' ? 'nodata' : 'warning'}">${prog.estado}</span></td>
                    <td><strong>${prog.potencial_lpm !== undefined && prog.potencial_lpm !== null ? prog.potencial_lpm.toFixed(1) + ' LPM' : 'Sin datos'}</strong></td>
                    <td>${cepInfo}</td>
                    <td>${sortInfo}</td>
                    <td>${window.apiClientV2.formatDateTimeLocal(prog.hora_inicio)}</td>
                    <td>${prog.hora_fin ? window.apiClientV2.formatDateTimeLocal(prog.hora_fin) : '---'}</td>
                `;
                tbody.appendChild(tr);
            });
            emptyEl.style.display = "none";
            tableContainer.style.display = "block";
        } else {
            tableContainer.style.display = "none";
            emptyEl.style.display = "block";
        }
    } catch (e) {
        console.error("Error al cargar lista de programas:", e);
        loadingEl.style.display = "none";
        tableContainer.style.display = "none";
        emptyEl.style.display = "block";
    }
}

function resetKPIs() {
    document.getElementById("kpi-potencial").textContent = "Sin datos";
    document.getElementById("kpi-potencial-footer").textContent = "---";
    
    document.getElementById("kpi-programada").textContent = "Sin datos";
    document.getElementById("kpi-programada-footer").textContent = "---";
    
    document.getElementById("kpi-velocidad").textContent = "Sin datos";
    document.getElementById("kpi-velocidad-footer").textContent = "---";
    
    document.getElementById("kpi-cumplimiento").textContent = "Sin datos";
    document.getElementById("kpi-cumplimiento").className = "kpi-value";
    document.getElementById("kpi-cumplimiento-footer").textContent = "---";
    
    document.getElementById("kpi-lugs").textContent = "Sin datos";
    document.getElementById("kpi-lugs-footer").textContent = "---";
    
    document.getElementById("kpi-lugs-cumplimiento").textContent = "Sin datos";
    document.getElementById("kpi-lugs-cumplimiento").className = "kpi-value";
    document.getElementById("kpi-lugs-cumplimiento-footer").textContent = "---";

    document.getElementById("kpi-detenido").textContent = "Sin datos";
    document.getElementById("kpi-detenido-footer").textContent = "---";

    document.getElementById("kpi-disponibilidad").textContent = "Sin datos";
    document.getElementById("kpi-disponibilidad").className = "kpi-value";
    document.getElementById("kpi-disponibilidad-footer").textContent = "---";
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
