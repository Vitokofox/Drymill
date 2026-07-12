// Dynamic Sidebar and Header Injection for DryMill 2.0 V2
document.addEventListener("DOMContentLoaded", () => {
    injectLayout();
});

function injectLayout() {
    const wrapper = document.getElementById("layout-wrapper");
    if (!wrapper) return;

    // 1. Create and Inject Sidebar
    const sidebar = document.createElement("div");
    sidebar.id = "sidebar";
    sidebar.innerHTML = `
        <div class="logo-container">
            <div class="logo-text">DryMill <span>2.0 V2</span></div>
        </div>
        <ul class="menu-list">
            <li class="menu-item" id="nav-dashboard">
                <a href="../pages/dashboard.html">
                    <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M4 6a2 2 0 012-2h2a2 2 0 012 2v4a2 2 0 01-2 2H6a2 2 0 01-2-2V6zM14 6a2 2 0 012-2h2a2 2 0 012 2v10a2 2 0 01-2 2h-2a2 2 0 01-2-2V6zM4 16a2 2 0 012-2h2a2 2 0 012 2v2a2 2 0 01-2 2H6a2 2 0 01-2-2v-2z"></path></svg>
                    Dashboard
                </a>
            </li>
            <li class="menu-item" id="nav-turnos">
                <a href="../pages/turnos.html">
                    <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M12 8v4l3 3m6-3a9 9 0 11-18 0 9 9 0 0118 0z"></path></svg>
                    Turnos
                </a>
            </li>
            <li class="menu-item" id="nav-programas">
                <a href="../pages/programas.html">
                    <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2m-3 7h3m-3 4h3m-6-4h.01M9 16h.01"></path></svg>
                    Programas
                </a>
            </li>
            <li class="menu-item" id="nav-velocidad">
                <a href="../pages/velocidad.html">
                    <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M13 10V3L4 14h7v7l9-11h-7z"></path></svg>
                    Velocidad
                </a>
            </li>
            <li class="menu-item" id="nav-reportes">
                <a href="../pages/reportes.html">
                    <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M9 17v-2m3 2v-4m3 4v-6m2 10H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
                    Reportes
                </a>
            </li>
            <li class="menu-item" id="nav-configuracion">
                <a href="../pages/configuracion.html">
                    <svg width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path d="M10.325 4.317c.426-1.756 2.924-1.756 3.35 0a1.724 1.724 0 002.573 1.066c1.543-.94 3.31.826 2.37 2.37a1.724 1.724 0 001.065 2.572c1.756.426 1.756 2.924 0 3.35a1.724 1.724 0 00-1.066 2.573c.94 1.543-.826 3.31-2.37 2.37a1.724 1.724 0 00-2.572 1.065c-.426 1.756-2.924 1.756-3.35 0a1.724 1.724 0 00-2.573-1.066c-1.543.94-3.31-.826-2.37-2.37a1.724 1.724 0 00-1.065-2.572c-1.756-.426-1.756-2.924 0-3.35a1.724 1.724 0 001.066-2.573c-.94-1.543.826-3.31 2.37-2.37.996.608 2.296.07 2.572-1.065z"></path><circle cx="12" cy="12" r="3"></circle></svg>
                    Configuración
                </a>
            </li>
        </ul>
        <div class="sidebar-footer">
            DryMill © 2026
        </div>
    `;
    wrapper.insertBefore(sidebar, wrapper.firstChild);

    // Highlight Active Link
    const path = window.location.pathname;
    if (path.includes("dashboard.html")) {
        document.getElementById("nav-dashboard").classList.add("active");
    } else if (path.includes("turnos.html")) {
        document.getElementById("nav-turnos").classList.add("active");
    } else if (path.includes("programas.html")) {
        document.getElementById("nav-programas").classList.add("active");
    } else if (path.includes("velocidad.html")) {
        document.getElementById("nav-velocidad").classList.add("active");
    } else if (path.includes("reportes.html")) {
        document.getElementById("nav-reportes").classList.add("active");
    } else if (path.includes("configuracion.html")) {
        document.getElementById("nav-configuracion").classList.add("active");
    }

    // 2. Create and Inject Header
    const mainContent = document.getElementById("main-content");
    if (mainContent) {
        const header = document.createElement("div");
        header.id = "header";
        
        let title = "DryMill Monitor";
        if (path.includes("dashboard.html")) title = "Panel de Control";
        else if (path.includes("turnos.html")) title = "Gestión de Turnos";
        else if (path.includes("programas.html")) title = "Programas de Producción";
        else if (path.includes("velocidad.html")) title = "Análisis de Velocidad";
        else if (path.includes("reportes.html")) title = "Reportes Generales";
        else if (path.includes("configuracion.html")) title = "Configuración del Sistema";

        header.innerHTML = `
            <div class="header-title">${title}</div>
            <div class="header-actions">
                <span id="shift-badge-container"></span>
                <span class="status-badge nodata" id="line-status-badge">Sin Datos</span>
            </div>
        `;
        mainContent.insertBefore(header, mainContent.firstChild);
    }

    // Query active shift status and update header badges automatically on load
    updateHeaderStatus();
}

async function updateHeaderStatus() {
    const badgeContainer = document.getElementById("shift-badge-container");
    const statusBadge = document.getElementById("line-status-badge");
    
    if (!badgeContainer || !statusBadge) return;

    try {
        if (!window.apiClientV2) return;
        const currentShift = await window.apiClientV2.getTurnoActivo().catch(() => null);
        
        if (currentShift) {
            badgeContainer.innerHTML = `
                <span class="status-badge active" style="font-size: 11px;">
                    Turno: ${currentShift.turno} (${currentShift.jornada})
                </span>
            `;
            
            // Check program active status
            const activeProg = await window.apiClientV2.getProgramaActual().catch(() => null);
            if (activeProg && activeProg.program) {
                statusBadge.textContent = "CORRIENDO";
                statusBadge.className = "status-badge active";
            } else {
                statusBadge.textContent = "SIN PROGRAMA";
                statusBadge.className = "status-badge warning";
            }
        } else {
            badgeContainer.innerHTML = `<span class="status-badge nodata">Sin Turno Activo</span>`;
            statusBadge.textContent = "DETENIDA";
            statusBadge.className = "status-badge stopped";
        }
    } catch (e) {
        console.error("Error updating header status:", e);
        statusBadge.textContent = "ERROR BACKEND";
        statusBadge.className = "status-badge stopped";
    }
}
