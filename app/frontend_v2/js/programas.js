// Programas Controller for DryMill 2.0 V2
document.addEventListener("DOMContentLoaded", () => {
    initProgramasPage();
});

let activeShift = null;

async function initProgramasPage() {
    setupDefaultDates();
    await loadCatalogs();
    await checkActiveShift();

    // Bind Form Events
    document.getElementById("create-program-form").addEventListener("submit", handleCreateProgram);
}

function setupDefaultDates() {
    const now = new Date();
    document.getElementById("prog_hora_inicio").value = formatTimeForInput(now);
}

function formatTimeForInput(date) {
    const hours = String(date.getHours()).padStart(2, '0');
    const minutes = String(date.getMinutes()).padStart(2, '0');
    return `${hours}:${minutes}`;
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
    const selectCepEsc = document.getElementById("cep_escuadria_id");
    const selectCepProd = document.getElementById("cep_producto_id");
    const selectSortEsc = document.getElementById("sort_escuadria_id");
    const selectSortProd = document.getElementById("sort_producto_id");

    try {
        // Load Escuadrías
        const escuadrias = await window.apiClientV2.getEscuadrias();
        escuadrias.forEach(esc => {
            const opt = document.createElement("option");
            opt.value = esc.id_escuadria;
            opt.textContent = `${esc.codigo} (${esc.potencial_lpm} LPM)`;
            
            // Append to both Cepilladora and Sorter selections
            selectCepEsc.appendChild(opt.cloneNode(true));
            selectSortEsc.appendChild(opt);
        });

        // Load Productos
        const productos = await window.apiClientV2.getProductos();
        productos.forEach(prod => {
            const opt = document.createElement("option");
            opt.value = prod.id_producto;
            opt.textContent = `${prod.nombre} - ${prod.mercado} [${prod.linea}]`;
            
            // Append depending on their compatible lines
            if (prod.linea === "CEPILLADORA" || prod.linea === "AMBAS") {
                selectCepProd.appendChild(opt.cloneNode(true));
            }
            if (prod.linea === "SORTER" || prod.linea === "AMBAS") {
                selectSortProd.appendChild(opt);
            }
        });
    } catch (e) {
        showError("No se pudieron cargar los catálogos de productos o escuadrías desde PostgreSQL: " + e.message);
    }
}

async function checkActiveShift() {
    const warningEl = document.getElementById("no-active-turn-warning");
    const idTurnoVis = document.getElementById("id_turno_visible");
    const createBtn = document.getElementById("btn-create-program");
    const form = document.getElementById("create-program-form");

    try {
        activeShift = await window.apiClientV2.getTurnoActivo();
        if (activeShift) {
            warningEl.style.display = "none";
            idTurnoVis.value = `${activeShift.fecha_turno} ${activeShift.turno} (${activeShift.jornada})`;
            createBtn.disabled = false;
            
            // Load shift programs
            await loadPrograms();
        } else {
            warningEl.style.display = "flex";
            idTurnoVis.value = "Ninguno activo";
            createBtn.disabled = true;
            disableFormInputs(form, true);
            idTurnoVis.disabled = true; // prevent disabling layout unifier
            
            // Render empty programs
            document.getElementById("programs-loading").style.display = "none";
            document.getElementById("programs-empty").style.display = "block";
            document.getElementById("programs-table-container").style.display = "none";
        }
    } catch (e) {
        showError("Error al verificar turno activo: " + e.message);
    }
}

function disableFormInputs(form, disable) {
    const inputs = form.querySelectorAll("input, select, textarea");
    inputs.forEach(el => el.disabled = disable);
}

async function loadPrograms() {
    const loadingEl = document.getElementById("programs-loading");
    const emptyEl = document.getElementById("programs-empty");
    const tableContainer = document.getElementById("programs-table-container");
    const tbody = document.getElementById("programs-table-body");

    loadingEl.style.display = "flex";
    emptyEl.style.display = "none";
    tableContainer.style.display = "none";
    tbody.innerHTML = "";

    try {
        const res = await window.apiClientV2.getProgramasTurno(activeShift.id_turno);
        loadingEl.style.display = "none";

        const programs = res.programas || [];
        if (programs.length > 0) {
            programs.forEach(prog => {
                const tr = document.createElement("tr");

                // Get Cepilladora and Sorter info from machines list
                const cepMaq = (prog.maquinas || []).find(m => m.maquina === "CEPILLADORA") || {};
                const sortMaq = (prog.maquinas || []).find(m => m.maquina === "SORTER") || {};

                // Find esc/prod labels in view details if available, else show UUID
                const cepInfo = prog.escuadria_cepilladora 
                    ? `${prog.escuadria_cepilladora} / ${prog.producto_cepilladora || '---'}`
                    : `Esc: ${cepMaq.escuadria_id ? cepMaq.escuadria_id.slice(0,8) : '---'}`;

                const sortInfo = prog.escuadria_sorter 
                    ? `${prog.escuadria_sorter} / ${prog.producto_sorter || '---'}`
                    : `Esc: ${sortMaq.escuadria_id ? sortMaq.escuadria_id.slice(0,8) : '---'}`;

                const isActivo = prog.estado === "ACTIVO";
                const actionBtn = isActivo 
                    ? `<button class="btn btn-danger" style="padding: 4px 8px; font-size: 11px;" onclick="handleCloseProgram('${prog.id_programa}')">Cerrar</button>`
                    : `<span style="color: var(--text-muted);">Cerrado</span>`;

                tr.innerHTML = `
                    <td>${prog.orden_programa}</td>
                    <td><span class="status-badge ${isActivo ? 'active' : 'stopped'}">${prog.estado}</span></td>
                    <td><strong>${prog.potencial_lpm || 'Sin datos'} LPM</strong></td>
                    <td>${cepInfo}</td>
                    <td>${sortInfo}</td>
                    <td>${window.apiClientV2.formatDateTimeLocal(prog.hora_inicio)}</td>
                    <td>${prog.hora_fin ? window.apiClientV2.formatDateTimeLocal(prog.hora_fin) : '---'}</td>
                    <td>${actionBtn}</td>
                `;
                tbody.appendChild(tr);
            });
            tableContainer.style.display = "block";
            
            // Set auto order
            document.getElementById("orden_programa").value = programs.length + 1;
        } else {
            emptyEl.style.display = "block";
            document.getElementById("orden_programa").value = 1;
        }
    } catch (e) {
        loadingEl.style.display = "none";
        showError("Error al cargar programas del turno: " + e.message);
    }
}

async function handleCreateProgram(e) {
    e.preventDefault();
    hideBanner();

    if (!activeShift) {
        showError("Error: No existe un turno activo en el sistema.");
        return;
    }

    // Collect machine configurations
    const cepEsc = document.getElementById("cep_escuadria_id").value;
    const cepProd = document.getElementById("cep_producto_id").value;
    const sortEsc = document.getElementById("sort_escuadria_id").value;
    const sortProd = document.getElementById("sort_producto_id").value;

    if (!cepEsc || !cepProd || !sortEsc || !sortProd) {
        showError("Debe seleccionar escuadría y producto para ambas máquinas.");
        return;
    }

    const horaInicioVal = document.getElementById("prog_hora_inicio").value;
    const horaFinVal = document.getElementById("prog_hora_fin").value;

    const fechaVal = activeShift.fecha_turno;
    const startDt = new Date(`${fechaVal}T${horaInicioVal}`);
    let endDt = null;
    if (horaFinVal) {
        endDt = new Date(`${fechaVal}T${horaFinVal}`);
        if (endDt <= startDt) {
            endDt.setDate(endDt.getDate() + 1);
        }
    }

    // Build payload. Explicitly check that we DO NOT send potencial, porcentaje, mix columns.
    const payload = {
        id_turno: activeShift.id_turno,
        orden_programa: parseInt(document.getElementById("orden_programa").value),
        hora_inicio: formatLocalISO(startDt),
        hora_fin: endDt ? formatLocalISO(endDt) : null,
        estado: document.getElementById("prog_estado").value,
        maquinas: [
            {
                maquina: "CEPILLADORA",
                escuadria_id: cepEsc,
                producto_id: cepProd
            },
            {
                maquina: "SORTER",
                escuadria_id: sortEsc,
                producto_id: sortProd
            }
        ]
    };

    try {
        document.getElementById("btn-create-program").disabled = true;
        const res = await window.apiClientV2.createPrograma(activeShift.id_turno, payload);
        
        showSuccess("Programa de producción creado correctamente en PostgreSQL.");
        
        // Refresh
        await loadPrograms();
        if (window.updateHeaderStatus) window.updateHeaderStatus();
    } catch (err) {
        showError("Error al crear programa: " + err.message);
    } finally {
        document.getElementById("btn-create-program").disabled = false;
    }
}

async function handleCloseProgram(idPrograma) {
    if (!confirm("¿Está seguro de que desea cerrar este programa de producción?")) return;

    const hora_fin = formatLocalISO(new Date());

    try {
        await window.apiClientV2.closePrograma(idPrograma, { hora_fin: hora_fin });
        alert("Programa cerrado con éxito.");
        await loadPrograms();
        if (window.updateHeaderStatus) window.updateHeaderStatus();
    } catch (e) {
        alert("Error al cerrar programa: " + e.message);
    }
}

// Make globally accessible
window.handleCloseProgram = handleCloseProgram;

// Banner Notifications helpers
function showError(msg) {
    const banner = document.getElementById("status-banner");
    const text = document.getElementById("status-banner-text");
    banner.style.backgroundColor = "var(--state-stopped)";
    text.textContent = msg;
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth" });
}

function showSuccess(msg) {
    const banner = document.getElementById("status-banner");
    const text = document.getElementById("status-banner-text");
    banner.style.backgroundColor = "var(--state-active)";
    text.textContent = msg;
    banner.style.display = "flex";
    banner.scrollIntoView({ behavior: "smooth" });
}

function hideBanner() {
    document.getElementById("status-banner").style.display = "none";
}
