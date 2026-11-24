"use strict";
/* Contador de mensajes sin leer en la pestaña «Mensajes» (páginas Cargar prenda e Inventario). */
(function () {
  async function contar() {
    if (document.hidden) return;
    try {
      const r = await fetch("/api/mensajes/resumen", { cache: "no-store" }); const j = await r.json();
      const n = Number(j.sin_leer || 0);
      document.querySelectorAll("[data-nav-num]").forEach(b => { b.hidden = !n; b.textContent = n; b.setAttribute("aria-label", `${n} sin leer`); });
    } catch { /* el programa está cerrado: la página ya lo avisa */ }
  }
  contar(); setInterval(contar, 60000);
})();


/* Panel en internet: aviso si la PC está apagada (lo de Facebook espera a que se prenda), estado «PC apagada» y «Salir». */
(function () {
  if (["127.0.0.1", "localhost"].includes(location.hostname)) return;
  const top = document.querySelector("header.top");
  if (!top) return;
  const css = document.createElement("style");
  css.textContent = [
    ".salir-panel{margin:0}.salir-panel .btn{gap:6px}",
    // el aviso alineado con el contenido (.page: máx. 1240 px con 24 px de margen)
    ".aviso-pc{width:min(1192px,calc(100% - 48px));margin:16px auto 0}.aviso-pc:empty{display:none}",
    // la 1.ª fila nunca se desborda: si no alcanza, el nombre se corta con «…»
    ".top .marca{min-width:0;flex:1 1 0}.top .marca>div{min-width:0}.top .marca b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}",
    ".top .estado-pub{flex:none;white-space:nowrap}",
    "@media (max-width:680px){.aviso-pc{width:calc(100% - 32px)}.salir-panel{order:4;flex:none;padding-left:8px;border-left:1px solid var(--border)}",
    // salir: 44 + 8 + 1 = 53 px; más el gap (12 px, o 6 px en ≤420) y unos px de holgura para que no baje de fila
    ".salir-panel .salir-txt{display:none}.salir-panel .btn{width:44px;padding:0}.top:has(.salir-panel) .nav{width:calc(100% - 70px)}}",
    "@media (max-width:420px){.top:has(.salir-panel) .nav{width:calc(100% - 64px)}}",
  ].join("");
  document.head.append(css);

  // Salir con POST (un enlace GET lo podría disparar cualquier otra página).
  const salir = document.createElement("form");
  salir.method = "post"; salir.action = "/salir"; salir.className = "salir-panel";
  salir.innerHTML = '<button type="submit" class="btn btn-ghost" aria-label="Salir del panel" title="Salir">' +
    '<i class="ph ph-sign-out" aria-hidden="true"></i><span class="salir-txt">Salir</span></button>';
  const tema = document.getElementById("tema");
  tema ? tema.after(salir) : top.append(salir);

  // Región viva siempre presente y vacía: al llenarla, el lector de pantalla la anuncia.
  const aviso = document.createElement("div");
  aviso.className = "aviso-pc"; aviso.setAttribute("role", "status");
  top.after(aviso);

  async function revisar() {
    if (document.hidden) return;
    try {
      const r = await fetch("/api/pc", { cache: "no-store" });
      if (r.status === 401) { location.href = "/entrar?vencio=1"; return; }
      const j = await r.json();
      const apagada = !!(j.remoto && !j.conectada);
      window.PC_APAGADA = apagada;
      if (apagada && !aviso.firstChild) {
        aviso.innerHTML = '<div class="aviso aviso-warn"><i class="ph ph-warning" aria-hidden="true"></i><div>' +
          "<b>Tu PC está apagada</b><p>Puedes cargar y aprobar prendas. Lo de Facebook se hará cuando la prendas.</p></div></div>";
      } else if (!apagada && aviso.firstChild) aviso.textContent = "";
      const est = document.getElementById("estado-txt");
      if (est && apagada) { est.textContent = "PC apagada"; document.getElementById("estado-pub")?.classList.add("activo"); }
    } catch { /* sin internet: el resto de la página ya avisa */ }
  }
  revisar(); setInterval(revisar, 60000);
})();
