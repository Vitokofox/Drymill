// Configuracion Controller for DryMill 2.0 V2
document.addEventListener("DOMContentLoaded", () => {
    initConfiguracionPage();
});

async function initConfiguracionPage() {
    // Bind Tab click events if needed, switchTab handles switching
    window.switchTab = switchTab;

    // Bind Form Events
    document.getElementById("form-supervisor").addEventListener("submit", handleCreateSupervisor);
    document.getElementById("form-operador").addEventListener("submit", handleCreateOperador);
    document.getElementById("form-producto").addEventListener("submit", handleCreateProducto);
    document.getElementById("form-escuadria").addEventListener("submit", handleCreateEscuadria);

    // Initial Load of all Catalogs
    await refreshAllCatalogs();
}

function switchTab(tabId) {
    // Deactivate all buttons and contents
    document.querySelectorAll(".tab-btn").forEach(btn => btn.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach(content => content.classList.remove("active"));

    // Activate selected content
    document.getElementById(tabId).classList.add("active");

    // Activate matching button
    const btns = document.querySelectorAll(".tab-btn");
    if (tabId === "tab-supervisores") btns[0].classList.add("active");
    if (tabId === "tab-operadores") btns[1].classList.add("active");
    if (tabId === "tab-productos") btns[2].classList.add("active");
    if (tabId === "tab-escuadrias") btns[3].classList.add("active");
}

async function refreshAllCatalogs() {
    await Promise.all([
        loadSupervisores(),
        loadOperadores(),
        loadProductos(),
        loadEscuadrias()
    ]);
}

// 1. SUPERVISORES
async function loadSupervisores() {
    const loading = document.getElementById("sup-loading");
    const container = document.getElementById("sup-table-container");
    const tbody = document.getElementById("sup-table-body");
    
    loading.style.display = "flex";
    container.style.display = "none";
    tbody.innerHTML = "";

    try {
        const list = await window.apiClientV2.getSupervisores();
        loading.style.display = "none";

        if (list && list.length > 0) {
            list.forEach(item => {
                const tr = document.createElement("tr");
                const isAct = item.activo !== false;
                tr.innerHTML = `
                    <td><code>${item.id_supervisor ? item.id_supervisor.slice(0, 8) : '---'}</code></td>
                    <td><strong>${item.nombre}</strong></td>
                    <td><span class="status-badge ${isAct ? 'active' : 'stopped'}">${isAct ? 'ACTIVO' : 'INACTIVO'}</span></td>
                    <td>
                        <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" disabled title="Endpoint de edición no disponible en backend">Editar</button>
                        <button class="btn btn-danger" style="padding: 4px 8px; font-size: 11px; opacity: 0.4;" disabled title="Endpoint de eliminación no disponible en backend">Eliminar</button>
                    </td>
                `;
                tbody.appendChild(tr);
            });
            container.style.display = "block";
        } else {
            const tr = document.createElement("tr");
            tr.innerHTML = `<td colspan="4" style="text-align: center; color: var(--text-secondary);">No hay supervisores registrados.</td>`;
            tbody.appendChild(tr);
            container.style.display = "block";
        }
    } catch (e) {
        loading.style.display = "none";
        showError("Error al cargar supervisores: " + e.message);
    }
}

async function handleCreateSupervisor(e) {
    e.preventDefault();
    hideBanner();
    const input = document.getElementById("sup-nombre");
    const nombre = input.value.trim();

    if (!nombre) return;

    try {
        await window.apiClientV2.createSupervisor({ nombre });
        showSuccess(`Supervisor '${nombre}' registrado correctamente en PostgreSQL.`);
        input.value = "";
        await loadSupervisores();
    } catch (err) {
        showError("Error al crear supervisor: " + err.message);
    }
}

// 2. OPERADORES
async function loadOperadores() {
    const loading = document.getElementById("op-loading");
    const container = document.getElementById("op-table-container");
    const tbody = document.getElementById("op-table-body");
    
    loading.style.display = "flex";
    container.style.display = "none";
    tbody.innerHTML = "";

    try {
        const list = await window.apiClientV2.getOperadores();
        loading.style.display = "none";

        if (list && list.length > 0) {
            list.forEach(item => {
                const tr = document.createElement("tr");
                const isAct = item.activo !== false;
                tr.innerHTML = `
                    <td><code>${item.id_operador ? item.id_operador.slice(0, 8) : '---'}</code></td>
                    <td><strong>${item.nombre}</strong></td>
                    <td><span class="status-badge ${isAct ? 'active' : 'stopped'}">${isAct ? 'ACTIVO' : 'INACTIVO'}</span></td>
                    <td>
                        <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" disabled title="Endpoint de edición no disponible en backend">Editar</button>
                        <button class="btn btn-danger" style="padding: 4px 8px; font-size: 11px; opacity: 0.4;" disabled title="Endpoint de eliminación no disponible en backend">Eliminar</button>
                    </td>
                `;
                tbody.appendChild(tr);
            });
            container.style.display = "block";
        } else {
            const tr = document.createElement("tr");
            tr.innerHTML = `<td colspan="4" style="text-align: center; color: var(--text-secondary);">No hay operadores registrados.</td>`;
            tbody.appendChild(tr);
            container.style.display = "block";
        }
    } catch (e) {
        loading.style.display = "none";
        showError("Error al cargar operadores: " + e.message);
    }
}

async function handleCreateOperador(e) {
    e.preventDefault();
    hideBanner();
    const input = document.getElementById("op-nombre");
    const nombre = input.value.trim();

    if (!nombre) return;

    try {
        await window.apiClientV2.createOperador({ nombre });
        showSuccess(`Operador '${nombre}' registrado correctamente en PostgreSQL.`);
        input.value = "";
        await loadOperadores();
    } catch (err) {
        showError("Error al crear operador: " + err.message);
    }
}

// 3. PRODUCTOS
async function loadProductos() {
    const loading = document.getElementById("prod-loading");
    const container = document.getElementById("prod-table-container");
    const tbody = document.getElementById("prod-table-body");
    
    loading.style.display = "flex";
    container.style.display = "none";
    tbody.innerHTML = "";

    try {
        const list = await window.apiClientV2.getProductos();
        loading.style.display = "none";

        if (list && list.length > 0) {
            list.forEach(item => {
                const tr = document.createElement("tr");
                const isAct = item.activo !== false;
                tr.innerHTML = `
                    <td><strong>${item.nombre}</strong></td>
                    <td>${item.mercado}</td>
                    <td><span class="status-badge active" style="font-size: 11px;">${item.linea}</span></td>
                    <td><span class="status-badge ${isAct ? 'active' : 'stopped'}">${isAct ? 'ACTIVO' : 'INACTIVO'}</span></td>
                    <td>
                        <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" disabled title="Endpoint de edición no disponible en backend">Editar</button>
                        <button class="btn btn-danger" style="padding: 4px 8px; font-size: 11px; opacity: 0.4;" disabled title="Endpoint de eliminación no disponible en backend">Eliminar</button>
                    </td>
                `;
                tbody.appendChild(tr);
            });
            container.style.display = "block";
        } else {
            const tr = document.createElement("tr");
            tr.innerHTML = `<td colspan="5" style="text-align: center; color: var(--text-secondary);">No hay productos registrados.</td>`;
            tbody.appendChild(tr);
            container.style.display = "block";
        }
    } catch (e) {
        loading.style.display = "none";
        showError("Error al cargar productos: " + e.message);
    }
}

async function handleCreateProducto(e) {
    e.preventDefault();
    hideBanner();
    
    const nombre = document.getElementById("prod-nombre").value.trim();
    const mercado = document.getElementById("prod-mercado").value.trim();
    const linea = document.getElementById("prod-linea").value;

    if (!nombre || !mercado || !linea) return;

    try {
        await window.apiClientV2.createProducto({ nombre, mercado, linea });
        showSuccess(`Producto '${nombre}' registrado correctamente en PostgreSQL.`);
        document.getElementById("prod-nombre").value = "";
        document.getElementById("prod-mercado").value = "";
        await loadProductos();
    } catch (err) {
        showError("Error al crear producto: " + err.message);
    }
}

// 4. ESCUADRIAS
async function loadEscuadrías() {
    const loading = document.getElementById("esc-loading");
    const container = document.getElementById("esc-table-container");
    const tbody = document.getElementById("esc-table-body");
    
    loading.style.display = "flex";
    container.style.display = "none";
    tbody.innerHTML = "";

    try {
        const list = await window.apiClientV2.getEscuadrias();
        loading.style.display = "none";

        if (list && list.length > 0) {
            list.forEach(item => {
                const tr = document.createElement("tr");
                const isAct = item.activo !== false;
                const espesor = item.espesor_mm !== null ? `${item.espesor_mm} mm` : '---';
                const ancho = item.ancho_mm !== null ? `${item.ancho_mm} mm` : '---';
                tr.innerHTML = `
                    <td><strong>${item.codigo}</strong></td>
                    <td>${espesor}</td>
                    <td>${ancho}</td>
                    <td><span style="color: var(--accent-blue); font-weight: 700;">${item.potencial_lpm} LPM</span></td>
                    <td><span class="status-badge ${isAct ? 'active' : 'stopped'}">${isAct ? 'ACTIVO' : 'INACTIVO'}</span></td>
                    <td>
                        <button class="btn btn-secondary" style="padding: 4px 8px; font-size: 11px;" disabled title="Endpoint de edición no disponible en backend">Editar</button>
                        <button class="btn btn-danger" style="padding: 4px 8px; font-size: 11px; opacity: 0.4;" disabled title="Endpoint de eliminación no disponible en backend">Eliminar</button>
                    </td>
                `;
                tbody.appendChild(tr);
            });
            container.style.display = "block";
        } else {
            const tr = document.createElement("tr");
            tr.innerHTML = `<td colspan="6" style="text-align: center; color: var(--text-secondary);">No hay escuadrías registradas.</td>`;
            tbody.appendChild(tr);
            container.style.display = "block";
        }
    } catch (e) {
        loading.style.display = "none";
        showError("Error al cargar escuadrías: " + e.message);
    }
}

async function handleCreateEscuadria(e) {
    e.preventDefault();
    hideBanner();
    
    const codigo = document.getElementById("esc-codigo").value.trim();
    const espesorRaw = document.getElementById("esc-espesor").value;
    const anchoRaw = document.getElementById("esc-ancho").value;
    const potencial = parseInt(document.getElementById("esc-potencial").value);

    if (!codigo || isNaN(potencial)) return;

    const payload = {
        codigo: codigo,
        potencial_lpm: potencial,
        espesor_mm: espesorRaw ? parseFloat(espesorRaw) : null,
        ancho_mm: anchoRaw ? parseFloat(anchoRaw) : null
    };

    try {
        await window.apiClientV2.createEscuadria(payload);
        showSuccess(`Escuadría '${codigo}' registrada correctamente en PostgreSQL.`);
        document.getElementById("esc-codigo").value = "";
        document.getElementById("esc-espesor").value = "";
        document.getElementById("esc-ancho").value = "";
        document.getElementById("esc-potencial").value = "";
        await loadEscuadrías();
    } catch (err) {
        showError("Error al crear escuadría: " + err.message);
    }
}

// Banner Notification helpers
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
