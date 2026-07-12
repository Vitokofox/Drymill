// Turnos Controller for DryMill 2.0 V2
document.addEventListener("DOMContentLoaded", () => {
    initTurnosPage();
});

let activeShiftId = null;

async function initTurnosPage() {
    setupDefaultDates();
    await loadCatalogs();
    await checkActiveShift();

    // Bind Form Events
    document.getElementById("start-shift-form").addEventListener("submit", handleStartShift);
    document.getElementById("close-shift-form").addEventListener("submit", handleCloseShift);

    // Bind Jornada Change suggestion
    document.getElementById("jornada").addEventListener("change", (e) => {
        const jornada = e.target.value;
        if (jornada === "DIA") {
            document.getElementById("hora_inicio").value = "08:00";
            document.getElementById("hora_colacion").value = "13:00";
            document.getElementById("hora_fin").value = "20:00";
        } else if (jornada === "NOCHE") {
            document.getElementById("hora_inicio").value = "00:00";
            document.getElementById("hora_colacion").value = "01:00";
            document.getElementById("hora_fin").value = "12:00";
        }
    });
}

function setupDefaultDates() {
    const now = new Date();
    
    // 1. Fecha del turno (YYYY-MM-DD)
    const year = now.getFullYear();
    const month = String(now.getMonth() + 1).padStart(2, '0');
    const day = String(now.getDate()).padStart(2, '0');
    document.getElementById("fecha_turno").value = `${year}-${month}-${day}`;

    // 2. Default suggestions (DIA is default value of select)
    document.getElementById("hora_inicio").value = "08:00";
    document.getElementById("hora_colacion").value = "13:00";
    document.getElementById("hora_fin").value = "20:00";
}

function formatLocalISO(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    const seconds = String(date.getSeconds()).padStart(2, '0');
    return `${year}-${month}-${day}T${hours}:${minutes}:${seconds}`;
}

async function loadCatalogs() {
    const selectSup = document.getElementById("id_supervisor");
    const selectOp = document.getElementById("id_operador");

    try {
        const supervisores = await window.apiClientV2.getSupervisores();
        supervisores.forEach(sup => {
            const opt = document.createElement("option");
            opt.value = sup.id_supervisor;
            opt.textContent = sup.nombre;
            selectSup.appendChild(opt);
        });

        const operadores = await window.apiClientV2.getOperadores();
        operadores.forEach(op => {
            const opt = document.createElement("option");
            opt.value = op.id_operador;
            opt.textContent = op.nombre;
            selectOp.appendChild(opt);
        });
    } catch (e) {
        showError("No se pudieron cargar los catálogos de supervisores y operadores desde PostgreSQL: " + e.message);
    }
}

async function checkActiveShift() {
    const loadingEl = document.getElementById("current-shift-loading");
    const infoEl = document.getElementById("current-shift-info");
    const emptyEl = document.getElementById("current-shift-empty");
    
    const startForm = document.getElementById("start-shift-form");
    const startBtn = document.getElementById("btn-start-shift");
    const closeBtn = document.getElementById("btn-close-shift");

    loadingEl.style.display = "flex";
    infoEl.style.display = "none";
    emptyEl.style.display = "none";

    try {
        const shift = await window.apiClientV2.getTurnoActivo();
        loadingEl.style.display = "none";

        if (shift) {
            activeShiftId = shift.id_turno;
            
            // Populate Shift Card
            document.getElementById("shift-status-text").textContent = shift.estado;
            document.getElementById("shift-status-text").className = "status-badge active";
            document.getElementById("shift-date-text").textContent = shift.fecha_turno;
            document.getElementById("shift-name-text").textContent = `${shift.turno} (${shift.jornada})`;
            document.getElementById("shift-supervisor-text").textContent = shift.supervisor || "No definido";
            document.getElementById("shift-operador-text").textContent = shift.operador || "No definido";
            document.getElementById("shift-start-time-text").textContent = window.apiClientV2.formatDateTimeLocal(shift.hora_inicio);
            document.getElementById("shift-end-time-text").textContent = window.apiClientV2.formatDateTimeLocal(shift.hora_fin);
            document.getElementById("shift-observations-text").textContent = shift.observaciones || "Sin observaciones.";
            
            infoEl.style.display = "block";

            // Configure Form States
            disableFormInputs(startForm, true);
            startBtn.disabled = true;
            closeBtn.disabled = false;
        } else {
            activeShiftId = null;
            emptyEl.style.display = "block";

            // Configure Form States
            disableFormInputs(startForm, false);
            startBtn.disabled = false;
            closeBtn.disabled = true;
        }
    } catch (e) {
        loadingEl.style.display = "none";
        showError("Error al verificar turno activo: " + e.message);
    }
}

function disableFormInputs(form, disable) {
    const inputs = form.querySelectorAll("input, select, textarea");
    inputs.forEach(el => el.disabled = disable);
}

async function handleStartShift(e) {
    e.preventDefault();
    hideMessage();

    const fechaVal = document.getElementById("fecha_turno").value;
    const timeInicio = document.getElementById("hora_inicio").value;
    const timeColacion = document.getElementById("hora_colacion").value;
    const timeFin = document.getElementById("hora_fin").value;

    const startDt = new Date(`${fechaVal}T${timeInicio}`);
    let endDt = new Date(`${fechaVal}T${timeFin}`);
    if (endDt <= startDt) {
        endDt.setDate(endDt.getDate() + 1);
    }

    const payload = {
        fecha_turno: fechaVal,
        turno: document.getElementById("turno").value,
        jornada: document.getElementById("jornada").value,
        id_supervisor: document.getElementById("id_supervisor").value || null,
        id_operador: document.getElementById("id_operador").value || null,
        hora_inicio: formatLocalISO(startDt),
        hora_fin: formatLocalISO(endDt),
        hora_colacion: timeColacion ? timeColacion + ":00" : null,
        estado: "ACTIVO",
        observaciones: "Turno iniciado desde el nuevo frontend v2"
    };

    try {
        document.getElementById("btn-start-shift").disabled = true;
        await window.apiClientV2.createTurno(payload);
        showSuccess("Turno iniciado correctamente en PostgreSQL.");
        await checkActiveShift();
        if (window.updateHeaderStatus) window.updateHeaderStatus();
    } catch (error) {
        showError("Error al iniciar turno: " + error.message);
        document.getElementById("btn-start-shift").disabled = false;
    }
}

async function handleCloseShift(e) {
    e.preventDefault();
    hideMessage();

    if (!activeShiftId) {
        showError("No hay un turno activo para cerrar.");
        return;
    }

    const payload = {
        hora_fin: formatLocalISO(new Date()),
        observaciones: document.getElementById("close_observaciones").value
    };

    try {
        document.getElementById("btn-close-shift").disabled = true;
        await window.apiClientV2.closeTurno(activeShiftId, payload);
        showSuccess("Turno cerrado correctamente.");
        document.getElementById("close_observaciones").value = "";
        await checkActiveShift();
        if (window.updateHeaderStatus) window.updateHeaderStatus();
    } catch (error) {
        showError("Error al cerrar turno: " + error.message);
        document.getElementById("btn-close-shift").disabled = false;
    }
}

// Global Banner Notifications helpers
function showError(msg) {
    const banner = document.getElementById("status-message-banner");
    const text = document.getElementById("status-message-text");
    banner.style.backgroundColor = "var(--state-stopped)";
    text.textContent = msg;
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth" });
}

function showSuccess(msg) {
    const banner = document.getElementById("status-message-banner");
    const text = document.getElementById("status-message-text");
    banner.style.backgroundColor = "var(--state-active)";
    text.textContent = msg;
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth" });
}

function hideMessage() {
    document.getElementById("status-message-banner").style.display = "none";
}
