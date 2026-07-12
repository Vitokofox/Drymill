(function () {
  var LINKS = [
    { href: "/", label: "Inicio" },
    { href: "/turno_manejo.html", label: "Manejo de Turno" },
    { href: "/indicadores_en_linea.html", label: "Indicadores" },
    { href: "/velocidad_turno.html", label: "Velocidad Turno" },
    { href: "/turnos_tablero.html", label: "Historial Turnos" },
    { href: "/programacion_consumo.html", label: "Programación Consumo" },
    { href: "/piezas_online.html", label: "Piezas Online" },
    { href: "/live_buzones.html", label: "Buzones en Línea" },
    { href: "/reports.html", label: "Reportes" },
    { href: "/configuracion.html", label: "Configuración" }
  ];

  function normalizePath(pathname) {
    if (!pathname) return "/";
    var p = pathname.toLowerCase();
    if (p === "/index.html") return "/";
    return p;
  }

  function buildStyle() {
    var style = document.createElement("style");
    style.id = "dm-left-nav-style";
    style.textContent = [
      ".dm-leftnav{position:fixed;left:0;top:0;bottom:0;width:230px;z-index:1200;",
      "background:linear-gradient(180deg,#181510 0%,#13110d 100%);",
      "border-right:1px solid rgba(223,209,167,.18);padding:16px 12px;overflow:auto}",
      ".dm-leftnav-title{margin:0 0 14px 0;padding:0 8px;color:#d8bf00;font-weight:700;",
      "font-size:12px;letter-spacing:.7px;text-transform:uppercase}",
      ".dm-leftnav-list{display:flex;flex-direction:column;gap:6px}",
      ".dm-leftnav-link{display:block;padding:9px 10px;border-radius:8px;text-decoration:none;",
      "color:#cfc6b0;border:1px solid transparent;font-size:13px;line-height:1.25}",
      ".dm-leftnav-link:hover{color:#f3ead3;border-color:rgba(216,191,0,.35);background:rgba(216,191,0,.08)}",
      ".dm-leftnav-link.active{color:#f3ead3;border-color:rgba(216,191,0,.5);background:rgba(216,191,0,.16)}",
      "body.dm-leftnav-enabled{padding-left:230px}",
      "@media (max-width:1024px){",
      ".dm-leftnav{position:sticky;top:0;left:auto;right:auto;bottom:auto;width:100%;height:auto;padding:10px 12px;",
      "border-right:0;border-bottom:1px solid rgba(223,209,167,.18)}",
      ".dm-leftnav-title{display:none}",
      ".dm-leftnav-list{flex-direction:row;flex-wrap:wrap;gap:6px}",
      ".dm-leftnav-link{padding:7px 9px;font-size:12px}",
      "body.dm-leftnav-enabled{padding-left:0}",
      "}"
    ].join("");
    document.head.appendChild(style);
  }

  function buildNav() {
    if (!document.body || document.getElementById("dm-left-nav")) return;

    var nav = document.createElement("aside");
    nav.id = "dm-left-nav";
    nav.className = "dm-leftnav";

    var title = document.createElement("h2");
    title.className = "dm-leftnav-title";
    title.textContent = "DryMill 2.0";
    nav.appendChild(title);

    var list = document.createElement("nav");
    list.className = "dm-leftnav-list";

    var current = normalizePath(window.location.pathname);
    for (var i = 0; i < LINKS.length; i++) {
      var item = LINKS[i];
      var a = document.createElement("a");
      a.className = "dm-leftnav-link";
      a.href = item.href;
      a.textContent = item.label;
      if (normalizePath(item.href) === current) {
        a.classList.add("active");
      }
      list.appendChild(a);
    }

    nav.appendChild(list);
    document.body.classList.add("dm-leftnav-enabled");
    document.body.insertBefore(nav, document.body.firstChild);
  }

  if (!document.getElementById("dm-left-nav-style")) {
    buildStyle();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", buildNav);
  } else {
    buildNav();
  }
})();
