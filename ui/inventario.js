"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const soles = n => "S/ " + Number(n || 0).toLocaleString("es-PE");
const PUBLICAR_PAGE = location.pathname === "/publicar";
const st = { prendas: [], firma: "", filtro: PUBLICAR_PAGE ? "aprobar" : "publicado", ordenar: "reciente", q: "", publicador: null, valores: {}, enVuelo: new Set(), error: false, resumenDicho: "" };
let cargaInventario = 0, cargando = 0;

/* ---------- utilidades ---------- */
function toast(msg, icon = "check-circle", accion = null) {
  const t = document.createElement("div"); t.className = "toast";
  t.innerHTML = `<i class="ph ph-${icon}" aria-hidden="true"></i><span></span>`;
  t.children[1].textContent = msg;
  if (accion) {
    const b = document.createElement("button"); b.type = "button"; b.className = "toast-acc"; b.textContent = accion.texto;
    b.onclick = () => { t.remove(); accion.fn(); };
    t.append(b);
    const cerrar = document.createElement("button");
    cerrar.type = "button"; cerrar.className = "toast-acc"; cerrar.textContent = "Cerrar";
    cerrar.onclick = () => t.remove();
    t.append(cerrar);
  } else {
    setTimeout(() => t.remove(), 5500);
  }
  $("toasts").append(t);
}
const REMOTO = !["127.0.0.1", "localhost"].includes(location.hostname);
const DISPOSITIVO_KEY = "auto-marketplace-dispositivo-id";
function dispositivoId() {
  try {
    let id = localStorage.getItem(DISPOSITIVO_KEY);
    if (!id) {
      id = globalThis.crypto?.randomUUID?.() ||
        ("cel-" + Math.random().toString(36).slice(2) + Date.now().toString(36));
      localStorage.setItem(DISPOSITIVO_KEY, id);
    }
    return id;
  } catch {
    return null;
  }
}
async function api(url, cuerpo) {
  const op = cuerpo === undefined ? { cache: "no-store", signal: AbortSignal.timeout?.(60000) }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) };
  const r = await fetch(url, op).catch(() => {
    throw Object.assign(new Error("Sin conexión. Revisa tu internet y vuelve a intentar."), { red: true });
  });
  if (r.status === 401 && REMOTO) { location.href = "/entrar?vencio=1"; throw new Error("Tu sesión terminó."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(j.error || "No se pudo completar. Vuelve a intentar.");
  return j;
}
function ocupado(btn, si) { if (!btn) return; btn.disabled = si; si ? btn.setAttribute("aria-busy", "true") : btn.removeAttribute("aria-busy"); }


/* ---------- grupos ---------- */
const CERRADA = ["vendido", "por_quitar", "descartado"];
const ACTIVA = p => !CERRADA.includes(p.estado);
const POR_APROBAR = p => p.estado === "borrador" || p.estado === "error";
const EN_TURNO = p => p.estado === "en_cola" || p.estado === "publicando";
function publicadaEnMarketplace(p) {
  const url = String(p.url || "").trim();
  if (url) return /^https?:\/\/(?:[a-z0-9-]+\.)*facebook\.com\/marketplace\/item\/\d+(?:[/?#]|$)/i.test(url);
  // El publicador puede confirmar la publicación aunque Facebook no devuelva el enlace.
  return Boolean(p.publicado && /\bmarketplace\b/i.test(p.detalle || ""));
}
const PUBLICADA = p => p.estado === "publicado" && publicadaEnMarketplace(p);
const VENDIDA = p => p.estado === "vendido" || p.estado === "por_quitar";
const FILTROS = PUBLICAR_PAGE ? [
  ["aprobar", "Por aprobar", POR_APROBAR],
  ["turno", "Por subir", EN_TURNO],
  ["descartadas", "Descartadas", p => p.estado === "descartado"],
] : [
  ["publicado", "Publicadas", PUBLICADA],
  ["vendidas", "Vendidas", VENDIDA],
];
const ESTADO_TXT = { borrador: "Por aprobar", en_cola: "Aprobada · en turno para subir", publicando: "Publicando ahora…",
  publicado: "Publicada", error: "Por aprobar · hubo un problema", por_quitar: "Vendida · se quita de Marketplace", vendido: "Vendida",
  descartado: "Descartada" };
const ESTADO_ICONO = { publicado: "check-circle", publicando: "circle-notch", borrador: "circle-dashed", en_cola: "clock",
  error: "warning-circle", por_quitar: "hand-coins", vendido: "hand-coins", descartado: "x-circle" };
const cuando = s => s ? new Date(s).toLocaleString("es-PE", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "";
const pendiente = p => p.estado === "por_quitar" || (p.estado === "publicado" && p.precio_pendiente);
st.guardandoPrecio = new Set();
st.borradores = {};  // lo que van escribiendo en las tarjetas «Por aprobar» (sobrevive al repintar)
// El celular puede recargar la página sola: el filtro, la búsqueda y lo escrito se recuperan en esta pestaña.
// No se guarda el tope (recargar con muchas fotos la volvería a tumbar) ni las confirmaciones de precio.
const MEMORIA = "modastore-" + location.pathname;
const NO_GUARDAR = ["speechOcupado", "speechError", "confirmacion", "estimado"];
function recordar() {
  if (!st.filtroElegido) return;
  const { filtro, revision, ordenar, q, valores, borradores } = st;
  try { sessionStorage.setItem(MEMORIA, JSON.stringify({ filtro, revision, ordenar, q, valores, borradores }, (k, v) => NO_GUARDAR.includes(k) ? undefined : v)); } catch { /* sin almacenamiento: sigue en memoria */ }
}
function recuperar() {
  try {
    const m = JSON.parse(sessionStorage.getItem(MEMORIA) || "null");
    if (!m) return;
    st.valores = m.valores || {}; st.borradores = m.borradores || {};
    if (new URLSearchParams(location.search).has("foco") || !FILTROS.some(f => f[0] === m.filtro)) return;
    st.filtro = m.filtro; st.revision = m.revision; st.ordenar = m.ordenar || "reciente"; st.q = $("buscar").value = m.q || ""; st.filtroElegido = true;
  } catch { /* memoria dañada: se empieza de cero */ }
}

function resumen() {
  const pub = st.prendas.filter(PUBLICADA);
  const aprobar = PUBLICAR_PAGE ? st.prendas.filter(POR_APROBAR) : [];
  const vend = st.prendas.filter(VENDIDA);
  const suma = l => l.reduce((a, p) => a + Number(p.ficha.precio || 0), 0);
  $("r-pub").textContent = pub.length; $("r-pub-valor").textContent = pub.length ? soles(suma(pub)) + " en total" : "";
  $("r-cola").textContent = aprobar.length;
  const enCola = PUBLICAR_PAGE ? st.prendas.filter(p => p.estado === "en_cola").length : 0;
  $("r-cola-txt").textContent = aprobar.length ? "Revísalas y apruébalas abajo" : (enCola ? `${enCola} aprobada${enCola > 1 ? "s" : ""} en turno` : "Nada pendiente");
  $("r-vend").textContent = vend.length; $("r-vend-valor").textContent = vend.length ? soles(suma(vend)) + " vendido" : "";

  const pend = PUBLICAR_PAGE ? [] : [...pub, ...vend].filter(pendiente);
  const precios = pend.filter(p => p.estado === "publicado").length, quitar = pend.length - precios;
  $("pendientes").hidden = !pend.length && !enCola;
  const partes = [];
  if (quitar) partes.push(`${quitar} vendida${quitar > 1 ? "s" : ""} por quitar`);
  if (precios) partes.push(`${precios} precio${precios > 1 ? "s" : ""} por cambiar`);
  if (enCola) partes.push(`${enCola} aprobada${enCola > 1 ? "s" : ""} por publicar`);
  $("pend-t").textContent = partes.length ? partes.join(" · ") : "Marketplace al día";
  const trabajando = !!st.publicador;
  $("pend-p").textContent = trabajando ? "Lo está haciendo ahora, sin abrir ventanas. No apagues la computadora."
    : st.freno || "Pulsa el botón para enviarlo a Marketplace. La computadora debe estar prendida.";
  $("aplicar").disabled = trabajando || !!st.freno;

  const dicho = (PUBLICAR_PAGE ? `${aprobar.length} por aprobar` : `${pub.length} publicadas en Marketplace`)
    + (partes.length ? " · " + partes.join(" · ") : "");
  if (dicho !== st.resumenDicho) { st.resumenDicho = dicho; $("inv-estado").textContent = dicho; }

  // Aviso de fotos nuevas en Drive que aún no se han importado.
  const pendDrive = PUBLICAR_PAGE ? st.drivePend || [] : [];
  const bp = $("drive-pend");
  if (bp) {
    bp.hidden = !pendDrive.length;
    if (pendDrive.length) {
      $("drive-pend-t").textContent = pendDrive.length === 1 ? "Foto nueva en Drive" : `${pendDrive.length} fotos nuevas en Drive`;
      $("drive-pend-p").textContent = "Se están importando y aparecerán en «Por aprobar» en unos minutos.";
    }
  }
}

function pintarFiltros() {
  // Se actualizan los botones existentes (no se reescriben) para no perder el foco.
  if (!$("filtros").children.length) {
    $("filtros").innerHTML = FILTROS.map(([k, t]) => `<button type="button" data-f="${k}" aria-pressed="false">${t}<span></span></button>`).join("");
    // Filtro recuperado tras recargar: en celular puede quedar fuera de la franja.
    // Se mueve solo la franja: scrollIntoView arrastraba la página y escondía el título de Publicar.
    setTimeout(() => {
      const f = $("filtros"), b = f.querySelector('[aria-pressed="true"]');
      if (b) f.scrollLeft += b.getBoundingClientRect().left - f.getBoundingClientRect().left - (f.clientWidth - b.offsetWidth) / 2;
    });
  }
  for (const [k, , fn] of FILTROS) {
    const b = $("filtros").querySelector(`[data-f="${k}"]`), n = st.prendas.filter(fn).length;
    b.setAttribute("aria-pressed", String(st.filtro === k));
    b.querySelector("span").textContent = n;
    b.hidden = (k === "turno" || k === "descartadas") && !n && st.filtro !== k;
  }
}

/* De dónde sale el sugerido: si es de Marketplace, con los anuncios que se compararon. */
function porQue(sug, id, clase = "") {
  if (!sug.razon) return "";
  const ref = (m, extra = "") => {
    const captura = m.captura ? `<a class="ref-captura" href="${esc(m.captura)}" target="_blank" rel="noopener" aria-label="Ver captura del anuncio"><i class="ph ph-image" aria-hidden="true"></i>Captura</a>` : "";
    const motivo = m.comparabilidad ? `<small class="ref-motivo">${esc(m.comparabilidad)}</small>` : "";
    return `<li><div class="ref-line"><a class="ref-anuncio" href="${esc(m.url)}" target="_blank" rel="noopener"><b class="ref-p">${soles(m.precio)}</b><span class="ref-t">${extra}${esc(m.titulo)}</span><span class="sr"> (se abre en otra pestaña)</span></a>${captura}</div>${motivo}</li>`;
  };
  const t = sug.tienda || {};
  const refs = (sug.muestras || []).map(m => ref(m, "Marketplace · ")).join("")
    + (t.muestras || []).map(m => ref(m, `Nueva en ${esc(t.tienda || "tienda")} · `)).join("");
  const todo = sug.busqueda ? `<a class="ref-todo" href="${esc(sug.busqueda)}" target="_blank" rel="noopener"><i class="ph ph-magnifying-glass" aria-hidden="true"></i>Ver la búsqueda en Marketplace<span class="sr"> (se abre en otra pestaña)</span></a>` : "";
  const cuando = sug.fecha ? `<small>Buscado el ${esc(new Date(sug.fecha).toLocaleDateString("es-PE", { day: "numeric", month: "short" }))}</small>` : "";
  return `<details data-det="${id}"${clase ? ` class="${clase}"` : ""}><summary><i class="ph ph-info" aria-hidden="true"></i>¿Por qué ese precio?</summary>
    <p>${esc(sug.razon)}${sug.confianza ? ` <b>Confianza ${Number(sug.confianza)}/5:</b> ${esc(sug.confianza_razon || "")}` : ""}</p>${refs ? `<ul class="refs">${refs}</ul>` : ""}${todo || cuando ? `<div class="ref-pie">${todo}${cuando}</div>` : ""}</details>`;
}
// «Marketplace S/ 55 · anuncios de S/ 40 a 140» (rango real) o «Estimado S/ 140 · 130–150».
const FUENTE = { mercado: "Marketplace", tienda: "Según tienda", estimado: "Estimado" };
const etiquetaSug = sug => FUENTE[sug.fuente] || "Estimado";
// Tu mínimo por precio de tienda puede pasar lo que piden otros: se dice, y no se ofrece «Usar».
const sobreRango = sug => Boolean(sug.piso_aplicado && Number(sug.precio) > Number(sug.max));
const rangoSug = sug => sug.fuente === "mercado" ? `anuncios de S/ ${Number(sug.min)} a ${Number(sug.max)}`
  : sug.fuente === "tienda" ? `nueva en tienda hasta S/ ${Number(sug.max)}` : `${Number(sug.min)}–${Number(sug.max)}`;

/* Qué tan confiable es el precio propuesto: 5 puntos (1 = casi adivinado, 5 = muchos anuncios iguales). */
const CONF_TXT = { 1: "Muy baja", 2: "Baja", 3: "Media", 4: "Alta", 5: "Muy alta" };
function confianzaHtml(sug) {
  const n = Number(sug.confianza) || 0;
  if (!n) return "";
  const puntos = [1, 2, 3, 4, 5].map(i => `<i class="${i <= n ? "on" : ""}"></i>`).join("");
  return `<span class="conf c${n}" title="${esc(sug.confianza_razon || "")}"><span class="conf-p" aria-hidden="true">${puntos}</span>Confianza ${n}/5 · ${CONF_TXT[n]}<span class="sr">. ${esc(sug.confianza_razon || "")}</span></span>`;
}

function fuentesPrecio(p) {
  const id = esc(p.id), r = p.revision_precio || {}, enlaces = r.enlaces || [];
  const sug = p.sugerido || {}, m = r.mercado || {}, n = Number(m.n) || 0;
  const informe = r.debate || r.debate_viejo || {};
  const opiniones = informe.opiniones || [], errores = informe.errores || [];
  const consultando = st.publicador?.modo === "debate" && st.publicador.actual === p.id;
  const montos = opiniones.map(o => Number(o.precio));
  const avisoBase = r.base_insuficiente ? " Menos de 3 comparables vigentes en Marketplace: estimado por las 3 IA con búsqueda web, no un precio de mercado confirmado." : "";
  let estado = "Aún no pediste opinión a las IA. Puedes aprobar sin ella.";
  if (consultando) estado = "Consultando a las IA… Puede tardar unos minutos. Puedes seguir con otra prenda.";
  else if (r.debate_viejo) estado = "Los anuncios cambiaron. Esta opinión ya no cuenta.";
  else if (informe.recomendado) estado = `Las 3 IA sugieren cerca de ${soles(informe.recomendado)}. Es solo una opinión.`;
  else if (montos.length >= 3) estado = `Las 3 IA dieron precios muy distintos: de ${soles(Math.min(...montos))} a ${soles(Math.max(...montos))}. No cambian tu precio.`;
  else if (montos.length) estado = `Respondieron ${montos.length} de 3 IA. Falta completar la opinión.`;
  else if (errores.length) estado = "Ninguna IA respondió. El precio no cambió.";
  estado += avisoBase;

  const mercado = !n ? "Sin anuncios" : m.fija ? `${n} anuncios · fija el precio`
    : m.nueva ? `${Number(sug.nuevas) || 0} de los ${Number(sug.min_nuevas) || 5} anuncios “nuevo” que hacen falta · guía` : `${n} anuncios · guía`;
  const tarjeta = (nombre, monto, detalle, clase = "") => `<li${clase ? ` class="${clase}"` : ""}>
    <b>${esc(nombre)}</b><strong>${monto ? soles(monto) : "—"}</strong>${detalle ? `<small>${esc(detalle)}</small>` : ""}
  </li>`;
  const tarjetas = (r.jurado || []).map(nombre => {
    const opinion = opiniones.find(o => o.ia === nombre);
    return tarjeta(nombre, opinion?.precio, opinion ? "" : (r.debate || r.debate_viejo ? "Sin respuesta" : "Sin consultar"), opinion && r.debate_viejo ? "opinion-vieja" : "");
  }).join("");
  const anuncios = enlaces.map(e => {
    const numero = Number(e.id);
    const motivo = /^comparable/i.test(e.motivo || "") ? "Referencia por tipo de prenda y marca." : e.motivo;
    return `<li><div class="ref-line"><a class="ref-anuncio" id="fuente-${id}-${numero}" href="${esc(e.url)}" target="_blank" rel="noopener"><b class="ref-p">${soles(e.precio)}</b><span><small>Anuncio ${numero} · ${esc(e.fuente)} <span aria-hidden="true">↗</span></small>${esc(e.titulo || "Ver anuncio")}</span></a>${e.captura ? `<a class="ref-captura" href="${esc(e.captura)}" target="_blank" rel="noopener">Ver captura</a>` : ""}</div><small class="ref-motivo">${esc(motivo)}</small></li>`;
  }).join("");
  const argumentos = opiniones.map(o => {
    const citas = r.debate ? (o.fuentes || []).filter(n => enlaces.some(e => Number(e.id) === Number(n))) : [];
    return `<li><div class="debate-voto${r.debate_viejo ? " opinion-vieja" : ""}"><b>${esc(o.ia)}</b><strong>${soles(o.precio)}</strong></div><p>${esc(o.argumento)}</p>
      ${citas.length ? `<div class="debate-citas">${citas.map(n => `<a href="#fuente-${id}-${Number(n)}" data-rev-fuente="fuente-${id}-${Number(n)}">Anuncio ${Number(n)}</a>`).join("")}</div>` : ""}</li>`;
  }).join("");
  const buscar = `<button type="button" class="btn btn-sm" data-buscar-precio="${id}"${!r.busqueda || st.publicador ? " disabled" : ""}>${n ? "Buscar anuncios otra vez" : "Buscar anuncios"}</button>`;
  const buscarVisible = !n && !r.firma;
  return {
    resumen: `<h4>¿Por qué este precio?</h4>
      <ul class="precios-opiniones">${tarjeta("Marketplace", m.mediana, mercado, "precio-marketplace")}${tarjetas}</ul>
      <p class="hint" role="status">${esc(estado)}</p>`,
    detalles: `${buscarVisible ? `<div class="ops">${buscar}</div>` : ""}
      <details class="ap-desc" data-det="anuncios-${id}">
        <summary>Ver anuncios y opiniones</summary>
        <div class="precio-detalles">
          ${anuncios ? `<p class="hint">Son prendas parecidas, no iguales.</p><ul class="refs">${anuncios}</ul>` : ""}
          ${argumentos ? `<ul class="debate-argumentos">${argumentos}</ul>` : ""}
          ${sug.razon ? `<p class="hint">${esc(sug.razon)}</p>` : ""}
          <div class="ops">${buscarVisible ? "" : buscar}
            ${r.puede_opinar ? `<button type="button" class="btn btn-sm" data-debate-precio="${id}"${st.publicador ? " disabled" : ""}>${r.debate || r.debate_viejo ? "Pedir opinión nueva" : "Pedir opinión a la IA"}</button>` : ""}
            ${r.busqueda ? `<a class="btn btn-sm btn-ghost" id="ap-busqueda-${id}" href="${esc(r.busqueda)}" target="_blank" rel="noopener">Abrir búsqueda <span aria-hidden="true">↗</span></a>` : ""}
          </div>
        </div>
      </details>`
  };
}

function precioPrevisto(sug, descuento) {
  const exacto = Number(sug.referencia || 0) * (100 - descuento) / 100;
  const cociente = exacto / 5, entero = Math.floor(cociente);
  const redondeado = exacto ? Math.max(5, (cociente - entero === 0.5 ? entero + entero % 2 : Math.round(cociente)) * 5) : 0;
  return { precio: Math.max(redondeado, Number(sug.piso) || 0), redondeado: redondeado !== exacto, piso_aplicado: Number(sug.piso) > redondeado };
}

function detallePrecio(sug, precio, previsto, descuento, id) {
  if (!previsto.precio) return "Sin sugerencia.";
  if (precio > 0 && precio !== previsto.precio) {
    return `Tú pusiste ${soles(precio)}. Lo sugerido es ${soles(previsto.precio)}.
      <button type="button" class="btn btn-ghost btn-xs" data-ap-usar="${id}" data-valor="${previsto.precio}">Usar ${soles(previsto.precio)}</button>`;
  }
  if (previsto.piso_aplicado) return `Subido al mínimo de tienda: ${soles(sug.piso)} (${Number(sug.piso_porcentaje ?? 50)} % de lo que cuesta nueva).`;
  return `Referencia ${soles(sug.referencia)} − ${descuento} %${previsto.redondeado ? `, redondeado a ${soles(previsto.precio)}` : ""}.`;
}

function avisosPrecio(precio, costo, sug, previsto, confirmacion = false) {
  const avisos = [];
  const diferencia = costo === "" ? null : precio - Number(costo);
  if (precio > 0 && diferencia === 0) avisos.push("A este precio no ganas nada.");
  if (precio > 0 && diferencia < 0) avisos.push(`A ${soles(precio)} pierdes ${soles(-diferencia)}: te costó ${soles(costo)}.`);
  if (precio > 0 && previsto.piso_aplicado && precio < Number(sug.piso)) avisos.push(`Está por debajo del mínimo de tienda (${soles(sug.piso)}).`);
  if (precioFueraRango(precio, sug)) {
    avisos.push(`¿Seguro? ${soles(precio)} es mucho ${precio < sug.min ? "menos" : "más"} de ${sug.fuente === "mercado" ? "lo que piden en Marketplace" : "lo que suele valer"} (${soles(sug.min)} a ${soles(sug.max)}).`);
  }
  if (confirmacion) avisos.push("Toca el botón de aprobación otra vez para dejarlo así.");
  return { aviso: avisos.join(" "), ganancia: precio > 0 && diferencia > 0 ? `Ganas ${soles(diferencia)} por prenda.` : "" };
}

function precioFueraRango(precio, sug) {
  return precio > 0 && sug.precio && (precio < sug.min * 0.5 || precio > Math.max(sug.max, sug.precio) * 2);
}

function textoAprobar(p, precio) {
  if (!p.revision_precio?.firma) return "Primero busca anuncios";
  const verbo = p.aprobaciones ? "Confirmar" : "Aprobar";
  return precio > 0 ? `${verbo} a ${soles(precio)}` : verbo;
}

function seccionPrecio(p, precio, b) {
  const id = esc(p.id), sug = p.sugerido || {}, r = p.revision_precio || {};
  const descuento = Number(sug.descuento ?? 0), costo = b.costo ?? p.costo ?? "";
  const opinion = fuentesPrecio(p), avisos = avisosPrecio(Number(precio), costo, sug, sug);
  const ocupado = st.guardandoPrecio.has(p.id);
  const marca = String(sug.marca || "").replace(/\b[a-z]/g, letra => letra.toUpperCase());
  return `<section class="evidencia-precio" aria-labelledby="ap-precio-t-${id}">
    <h3 id="ap-precio-t-${id}">Precio</h3>
    <div class="ap-calc">
      <div class="ap-final"><label class="label" for="ap-p-${id}">Se publicará a</label>
        <div class="input-pre"><span aria-hidden="true">S/</span><input class="input" id="ap-p-${id}" type="number" min="1" max="99999" step="1" inputmode="numeric" data-ap="precio" data-id="${id}" value="${esc(precio)}" aria-describedby="ap-w-${id}"${ocupado ? " readonly" : ""}></div></div>
      <div class="ap-dcto"><label class="label" for="ap-dc-${id}">Descuento</label>
        <div class="input-pos"><input class="input" id="ap-dc-${id}" type="number" min="0" max="90" step="1" inputmode="numeric" data-ap-desc="${id}" value="${esc(b.descuento ?? descuento)}"${ocupado ? " readonly" : ""}><span aria-hidden="true">%</span></div></div>
    </div>
    <div class="hint precio-calculo" data-ap-calculo>${detallePrecio(sug, Number(precio), sug, descuento, id)}</div>
    ${opinion.resumen}
    ${sug.confianza ? `<p class="hint">Confianza ${Number(sug.confianza)}/5 · ${esc(sug.confianza_razon)}</p>` : ""}
    ${sug.piso_posible ? `<label class="precio-casilla"><input type="checkbox" id="ap-marca-${id}" data-ap-marca="${id}"${sug.marca_confirmada ? " checked" : ` aria-describedby="ap-marca-h-${id}"`}${ocupado ? ' aria-disabled="true"' : ""}> Confirmo que es ${esc(marca)} original</label>
      ${sug.marca_confirmada ? "" : `<p class="hint" id="ap-marca-h-${id}">Al confirmarla, el precio sugerido no baja de ${soles(sug.piso_posible)}.</p>`}` : ""}
    <div class="field"><label class="label" for="ap-costo-${id}">¿Cuánto te costó? (opcional)</label>
      <div class="input-pre ap-costo"><span aria-hidden="true">S/</span><input class="input" id="ap-costo-${id}" type="number" min="0" max="99999" step="1" inputmode="numeric" data-ap-costo="${id}" value="${esc(costo)}" aria-describedby="ap-costo-h-${id}"${ocupado ? " readonly" : ""}></div>
      <p class="hint" id="ap-costo-h-${id}">Solo lo ves tú.</p>
    </div>
    <p class="aviso-precio" id="ap-w-${id}" role="status"${avisos.aviso ? "" : " hidden"}>${esc(avisos.aviso)}</p>
    <p class="hint" data-ap-ganancia${avisos.ganancia ? "" : " hidden"}>${esc(avisos.ganancia)}</p>
    <p class="hint" role="status" id="ap-guardado-${id}"></p>
    ${r.estimado || (sug.precio > 0 && sug.fuente === "estimado" && !sug.piso_aplicado) ? `<div class="aviso aviso-warn"><div><p>Precio calculado sin anuncios suficientes. Puede estar alto o bajo.</p>
      <label class="precio-casilla"><input type="checkbox" id="ap-estimado-${id}" data-ap-estimado="${id}"${b.estimado === String(precio) ? " checked" : ""}> Revisé este precio y quiero usarlo</label>
      <p class="hint" data-ap-revisar role="status"></p></div></div>` : ""}
    ${opinion.detalles}
  </section>`;
}

const CAMPOS_SPEECH = [["gancho", "Cómo empezar", 220], ["beneficio", "Por qué conviene", 220], ["pregunta", "Pregunta final", 120]];
const admiteSpeech = p => p.speech && (POR_APROBAR(p) || p.estado === "en_cola" || p.estado === "publicado");

function vistaSpeech(speech, precio) {
  const monto = Number(precio);
  return [speech.gancho, speech.beneficio, Number.isInteger(monto) && monto > 0 ? `Te queda en ${soles(monto)}.` : "", speech.pregunta]
    .map(texto => String(texto || "").trim().replace(/\s+/g, " ")).filter(Boolean).join(" ");
}

function editorSpeech(p, precio, aprobar) {
  if (!admiteSpeech(p)) return "";
  const id = esc(p.id), b = st.borradores[p.id] || {}, speech = b.speech || p.speech;
  return `<details class="ap-desc vd-editor" data-speech-editor="${id}">
    <summary><i class="ph ph-chat-text" aria-hidden="true"></i>Speech de venta</summary>
    <div class="vd-editor-campos">
      ${CAMPOS_SPEECH.map(([campo, rotulo, limite]) => `<label class="vd-editor-campo"><span class="label">${rotulo}</span>
        <textarea class="textarea" rows="2" maxlength="${limite}" data-speech-campo="${campo}">${esc(speech[campo])}</textarea></label>`).join("")}
      <p class="hint">El precio se agrega solo</p>
      <p class="vd-editor-previa"><strong>Vista previa</strong><span data-speech-previa>${esc(vistaSpeech(speech, precio))}</span></p>
      <button type="button" class="btn btn-sm" data-speech-accion="${aprobar ? "ia" : "guardar"}"${b.speechOcupado || (!aprobar && !b.speech) ? " disabled" : ""}>${b.speechOcupado ? (aprobar ? "Proponiendo…" : "Guardando…") : aprobar ? "Proponer con IA" : "Guardar"}</button>
      <p class="hint" role="status" data-speech-error>${esc(b.speechError)}</p>
    </div>
  </details>`;
}

function actualizarVistaSpeech(li) {
  const editor = li.querySelector("[data-speech-editor]");
  if (!editor) return;
  const speech = Object.fromEntries([...editor.querySelectorAll("[data-speech-campo]")].map(c => [c.dataset.speechCampo, c.value]));
  const precio = li.querySelector('[data-ap="precio"], [data-precio]')?.value ?? st.prendas.find(p => p.id === li.dataset.id)?.ficha.precio;
  editor.querySelector("[data-speech-previa]").textContent = vistaSpeech(speech, precio);
  return speech;
}

async function editarSpeech(id, accion) {
  const b = st.borradores[id] ||= {};
  if (b.speechOcupado) return;
  const speech = b.speech;
  b.speechOcupado = true;
  b.speechError = "";
  pintar();
  try {
    const ruta = `/api/inventario/${encodeURIComponent(id)}`;
    if (accion === "ia") {
      const j = await api(ruta + "/speech-ia", {});
      if (b.speech === speech) b.speech = j.speech;
    } else {
      const j = await api(ruta, { accion: "speech", speech });
      st.prendas = st.prendas.map(p => p.id === id ? { ...p, speech: j.prenda.speech } : p);
      if (b.speech === speech) delete b.speech;
    }
  } catch (err) { b.speechError = err.message; }
  finally {
    b.speechOcupado = false;
    pintar();
  }
}

function filaAprobar(p) {
  const f = p.ficha, id = esc(p.id), b = st.borradores[p.id] || {};
  const titulo = b.titulo ?? (/^prenda\b/i.test(f.titulo) ? "" : f.titulo);
  // La ficha ya trae el precio propuesto (precios.sincronizar): es el mismo que ves en «Cargar prenda».
  const precio = b.precio ?? (Number(f.precio) || "");
  const desc = b.descripcion ?? f.descripcion ?? "";
  const fotos = p.fotos || [];
  const variasFotos = fotos.length > 1;
  const foto = fotos.length ? `<div class="foto-galeria">
    <div class="foto-barra">${variasFotos ? `<b class="foto-contador" aria-live="polite">Foto 1 de ${fotos.length}</b><span class="hint">Toca una foto para verla grande</span>` : `<span class="hint">Imagen final · toca para ampliar</span>`}</div>
    <a class="foto-grande" data-foto-main href="${esc(fotos[0])}" target="_blank" rel="noopener" title="Abrir foto grande"><img src="${esc(fotos[0])}" alt="${esc(p.codigo_prenda || "Prenda")} · foto 1" loading="lazy"></a>
    ${variasFotos ? `<div class="fotos-todas" aria-label="Todas las fotos de la prenda">${fotos.map((src, i) => `<button type="button" class="foto-thumb" data-foto-src="${esc(src)}" data-foto-index="${i}" aria-current="${i === 0 ? "true" : "false"}" aria-label="Mostrar foto ${i + 1} de ${fotos.length}"><img src="${esc(src)}" alt="${esc(p.codigo_prenda || "Prenda")} · foto ${i + 1}" loading="lazy"></button>`).join("")}</div>` : ""}
  </div>` : `<span class="foto-galeria"><span class="foto-grande"></span></span>`;
  const visibles = st.aprobacionesVisibles || [];
  const pos = visibles.findIndex(x => x.id === p.id) + 1, total = visibles.length;
  const duplicado = p.posible_duplicado ? `<div class="aviso aviso-warn"><div>
    <p>Vimos un anuncio con este mismo título en tu Marketplace. Revisa si es esta prenda.</p>
    <div class="ops">
      <a class="btn btn-sm" id="ap-mis-anuncios-${id}" href="https://www.facebook.com/marketplace/you/selling" target="_blank" rel="noopener">Ver mis anuncios</a>
      <button type="button" class="btn btn-sm" data-acc="ya_publicada" data-id="${id}">Sí, ya está publicada</button>
      <button type="button" class="btn btn-sm" data-acc="es_otra" data-id="${id}">No, es otra prenda</button>
    </div>
  </div></div>` : "";
  const problema = !duplicado && p.estado === "error" && p.detalle ? `<div class="det">${esc(p.detalle)}</div>` : "";
  return `<li data-id="${id}" tabindex="-1" class="aprobar">
    ${foto}
    <div class="ap-campos">
      <div class="m">${p.codigo_prenda ? `<b>${esc(p.codigo_prenda)}</b>` : ""}<span class="estado e-${esc(p.estado)}"><i class="ph-fill ph-${ESTADO_ICONO[p.estado]}" aria-hidden="true"></i>${esc(ESTADO_TXT[p.estado])}</span>
        ${p.origen === "drive" ? `<span class="chip"><i class="ph ph-google-drive-logo" aria-hidden="true"></i>Foto ${esc(p.clave_drive.replace("prenda_", ""))} de Drive</span>` : ""}
        ${total > 1 ? `<span class="cuenta">${pos} de ${total}</span>` : ""}</div>
      ${duplicado || problema}
      <div class="field">
        <label class="label" for="ap-t-${id}">Título <small>lo primero que ve el comprador</small></label>
        <input class="input" id="ap-t-${id}" maxlength="100" data-ap="titulo" data-id="${id}" value="${esc(titulo)}" placeholder="ej. Vestido Zara verde neón · talla S"${p.texto_foto ? ` aria-describedby="ap-h-${id}"` : ""}>
        ${p.texto_foto ? `<p class="hint" id="ap-h-${id}">Dice en la foto: «${esc(p.texto_foto.slice(0, 140))}${p.texto_foto.length > 140 ? "…" : ""}»</p>` : ""}
      </div>
      ${seccionPrecio(p, precio, b)}
      <div class="ap-cierre">
        <div class="ops ap-ops-principal">
          ${duplicado ? "" : `<button type="button" class="btn btn-primary" data-aprobar="${id}"${!p.revision_precio?.firma || st.guardandoPrecio.has(p.id) ? " disabled" : ""}>${textoAprobar(p, Number(precio))}</button>`}
          <button type="button" class="btn btn-ghost" data-acc="descartar" data-id="${id}"><i class="ph ph-x" aria-hidden="true"></i>Descartar</button>
          ${duplicado ? "" : `<p class="hint aprobacion-paso">Falta tu aprobación</p>`}
        </div>
        <details class="ap-desc" data-desc="${id}">
          <summary><i class="ph ph-text-align-left" aria-hidden="true"></i>Descripción <small>(se publica así · toca para revisar)</small></summary>
          <label class="sr" for="ap-d-${id}">Descripción</label>
          <textarea class="textarea" id="ap-d-${id}" rows="8" maxlength="5000" data-ap="descripcion" data-id="${id}">${esc(desc)}</textarea>
        </details>
        ${editorSpeech(p, precio, true)}
      </div>
    </div>
  </li>`;
}

function fila(p) {
  if (POR_APROBAR(p)) return filaAprobar(p);
  const f = p.ficha, sug = p.sugerido || {}, id = esc(p.id);
  const foto = p.fotos.length ? `<div class="mini-fotos">${p.fotos.map((src, i) => `<img class="mini" src="${esc(src)}" alt="${esc(p.codigo_prenda || "Prenda")} · foto ${i + 1}" loading="lazy">`).join("")}</div>` : `<span class="mini"></span>`;
  const origen = p.origen === "drive" ? `<span class="chip"><i class="ph ph-google-drive-logo" aria-hidden="true"></i>Foto ${esc(p.clave_drive.replace("prenda_", ""))} de Drive</span>` : "";
  const link = p.url && p.url.includes("/item/") ? `<a href="${esc(p.url)}" target="_blank" rel="noopener">Ver en Marketplace<i class="ph ph-arrow-square-out" aria-hidden="true"></i><span class="sr">(se abre en otra pestaña)</span></a>` : "";
  let txt = ESTADO_TXT[p.estado] || p.estado_texto;
  if (p.estado === "publicado" && p.publicado) txt += " el " + cuando(p.publicado);
  if (p.estado === "vendido" && p.vendido) txt += " el " + cuando(p.vendido);
  const badge = `<span class="estado e-${esc(p.estado)}"><i class="ph-fill ph-${ESTADO_ICONO[p.estado] || "circle"}" aria-hidden="true"></i>${esc(txt)}</span>`;
  const avisos = [];
  if (p.estado === "publicado" && p.precio_pendiente) avisos.push(`<div class="det neutro"><i class="ph ph-clock" aria-hidden="true"></i> El precio nuevo se cambia en Marketplace en la próxima vuelta</div>`);
  else if (p.estado === "error" || /no se pudo/.test(p.detalle || "")) avisos.push(`<div class="det">${esc(p.detalle)}</div>`);
  if (ACTIVA(p) && p.precio_drive && Number(p.precio_drive) !== Number(f.precio))
    avisos.push(`<div class="det neutro gris">En Drive dice ${soles(p.precio_drive)} · vale el de aquí (${soles(f.precio)})</div>`);

  const vendida = !ACTIVA(p);
  let boton = "";
  if (ACTIVA(p) && p.estado !== "publicando") boton = `<button type="button" class="btn btn-sm" data-vendida="${id}"><i class="ph ph-hand-coins" aria-hidden="true"></i>Vendida</button>`;
  const precio = vendida ? `<div class="precio-fijo"><b>${soles(f.precio)}</b></div>` : `
    <div class="precio">
      <label class="sr" for="pr-${id}">Precio de ${esc(f.titulo)}</label>
      <div class="input-pre"><span aria-hidden="true">S/</span><input class="input" id="pr-${id}" type="number" min="1" max="99999" step="1" inputmode="numeric" value="${Number(f.precio) || ""}" data-precio="${id}" data-actual="${Number(f.precio) || ""}"></div>
      <button type="button" class="btn btn-sm btn-primary" data-guardar="${id}" hidden>Guardar</button>
      ${boton}
    </div>
    ${sug.precio ? `<div class="sug">
      <span>${sobreRango(sug) ? "Tu mínimo por precio de tienda" : etiquetaSug(sug)} <b>${soles(sug.precio)}</b> · ${sobreRango(sug) && sug.fuente !== "mercado" ? "suele valer " : ""}${rangoSug(sug)}</span>${confianzaHtml(sug)}
      ${Number(sug.precio) !== Number(f.precio) && !sobreRango(sug) ? `<button type="button" class="btn btn-ghost btn-xs" data-usar="${id}" data-valor="${Number(sug.precio)}">Usar ${soles(sug.precio)}</button>` : ""}
      ${porQue(sug, id)}
    </div>` : `<div class="sug"><span>${esc(sug.razon || "")}</span></div>`}`;

  let ops = "";
  if (p.estado === "en_cola") ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="desaprobar" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>Volver a revisar</button>`;
  if (p.estado === "publicado") ops += `<a class="btn btn-sm btn-ghost" href="/cargar?editar=${encodeURIComponent(p.id)}"><i class="ph ph-pencil-simple" aria-hidden="true"></i>Editar ficha</a>`;
  if (p.estado === "descartado") ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="deshacer" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>Recuperar</button>`;
  if (p.estado === "por_quitar") ops += `<button type="button" class="btn btn-sm" data-acc="deshacer" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>No se vendió</button>`;
  if (p.estado === "vendido") ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="republicar" data-id="${id}"><i class="ph ph-arrow-clockwise" aria-hidden="true"></i>Publicar de nuevo</button>`;
  if (p.estado === "vendido" && !publicadaEnMarketplace(p)) ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="deshacer" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>No se vendió</button>`;

  return `<li data-id="${id}" tabindex="-1" class="${vendida ? "es-vendida" : ""}">
    ${foto}
    <div class="info">
      <div class="t">${esc(p.codigo_prenda ? p.codigo_prenda + " · " : "")}${esc(f.titulo)}</div>
      <div class="m">${badge}${origen}${link}</div>
      ${avisos.join("")}
      ${ops ? `<div class="ops">${ops}</div>` : ""}
      ${editorSpeech(p, st.valores[p.id] ?? f.precio, false)}
    </div>
    <div class="col-precio">${precio}</div>
  </li>`;
}

/* Guarda qué tenía el foco y qué «¿Por qué?» estaban abiertos, para devolverlo tras repintar. */
function memoriaFoco() {
  const a = document.activeElement, li = a?.closest?.("li[data-id]");
  const attrs = ["precio", "guardar", "usar", "vendida", "acc", "det", "aprobar", "apUsar"];
  let sel = null;
  if (a.dataset?.verMas !== undefined) sel = "[data-ver-mas]";
  else if (li && $("lista").contains(a)) {
    const k = attrs.find(x => a.dataset?.[x] !== undefined);
    if (a.dataset?.fotoIndex !== undefined) sel = `li[data-id="${li.dataset.id}"] [data-foto-index="${a.dataset.fotoIndex}"]`;
    else if (a.id) sel = `#${CSS.escape(a.id)}`;
    else if (a.dataset?.ap) sel = `[data-ap="${a.dataset.ap}"][data-id="${li.dataset.id}"]`;
    else if (k === "acc") sel = `[data-acc="${a.dataset.acc}"][data-id="${li.dataset.id}"]`;
    else if (k === "apUsar") sel = `[data-ap-usar="${li.dataset.id}"]`;
    else if (k) sel = `[data-${k}="${a.dataset[k]}"]`;
    else if (a.closest("[data-speech-editor]")) {
      const control = a.dataset.speechCampo ? `[data-speech-campo="${a.dataset.speechCampo}"]` : a.dataset.speechAccion ? "[data-speech-accion]" : "summary";
      sel = `[data-speech-editor="${li.dataset.id}"] ${control}`;
    }
    else if (a.tagName === "SUMMARY") sel = a.closest("details[data-desc]") ? `[data-desc="${li.dataset.id}"] summary` : `[data-det="anuncios-${li.dataset.id}"] summary`;
    else if (a.tagName === "A") sel = `li[data-id="${li.dataset.id}"] .m a`;
    else sel = `li[data-id="${li.dataset.id}"]`;
  }
  const abiertos = [...document.querySelectorAll("details[data-det][open]")].map(d => d.dataset.det);
  const descs = [...document.querySelectorAll("details[data-desc][open]")].map(d => d.dataset.desc);
  const speeches = [...document.querySelectorAll("details[data-speech-editor][open]")].map(d => d.dataset.speechEditor);
  return { sel, li: li?.dataset.id, abiertos, descs, speeches, cursor: a.matches?.("textarea, input:not([type=number])") ? [a.selectionStart, a.selectionEnd] : null };
}
function restaurarFoco(m) {
  for (const id of m.abiertos) { const d = document.querySelector(`details[data-det="${id}"]`); if (d) d.open = true; }
  for (const id of m.descs) { const d = document.querySelector(`details[data-desc="${id}"]`); if (d) d.open = true; }
  for (const id of m.speeches) { const d = document.querySelector(`details[data-speech-editor="${id}"]`); if (d) d.open = true; }
  if (!m.sel) return;
  const el = document.querySelector(m.sel) || (m.li && document.querySelector(`li[data-id="${m.li}"]`));
  el?.focus({ preventScroll: true });
  if (m.cursor && m.cursor[0] !== null && el?.matches("textarea, input")) el.setSelectionRange(...m.cursor);
}
// Las fotos ya vistas se reutilizan al repintar: no vuelven a quedar en gris ni se descargan otra vez.
const claveFoto = i => [i.closest("li")?.dataset.id, i.className, i.parentElement.className, i.getAttribute("src")].join("|");
function ponerLista(html) {
  const vistas = new Map([...$("lista").querySelectorAll("img")].filter(i => i.complete && i.naturalWidth).map(i => [claveFoto(i), i]));
  $("lista").innerHTML = html;
  for (const img of $("lista").querySelectorAll("img")) {
    const vista = vistas.get(claveFoto(img));
    if (vista) { vista.alt = img.alt; img.replaceWith(vista); }
  }
}
let relojAnuncio = 0;
function anunciar(n) {
  const clave = [st.filtro, st.revision, st.q].join("|");
  if (clave === st.anunciado) return;
  const primera = st.anunciado === undefined; st.anunciado = clave;
  clearTimeout(relojAnuncio);
  if (!primera) relojAnuncio = setTimeout(() => { $("inv-estado").textContent = n === 1 ? "1 prenda" : `${n} prendas`; }, 700);
}

const tieneFuentes = p => Boolean(p.revision_precio?.firma && !p.revision_precio.estimado);
const claseRevision = p => p.revision_precio?.estimado ? "estimadas" : tieneFuentes(p) ? "con" : "sin";

function pintarRevision() {
  if (!PUBLICAR_PAGE) return;
  const grupo = $("revision-filtros");
  grupo.hidden = st.filtro !== "aprobar";
  if (grupo.hidden) return;
  const pendientes = st.prendas.filter(POR_APROBAR);
  const con = pendientes.filter(tieneFuentes).length;
  const estimadas = pendientes.filter(p => claseRevision(p) === "estimadas").length;
  const sin = pendientes.length - con - estimadas;
  const admiteEstimadas = pendientes.some(p => Object.hasOwn(p.revision_precio || {}, "estimado"));
  const texto = `${con} con anuncios parecidos${admiteEstimadas ? ` · ${estimadas} con precio calculado` : ""} · ${sin} sin anuncios`;
  const resumenPrecio = $("revision-resumen");
  if (resumenPrecio.textContent !== texto) resumenPrecio.textContent = texto;
  if (!grupo.querySelector('[data-revision="estimadas"]')) {
    const sinFuentes = grupo.querySelector('[data-revision="sin"]');
    const boton = sinFuentes.cloneNode();
    boton.dataset.revision = "estimadas";
    sinFuentes.before(boton);
  }
  const botones = {con: [`Con anuncios parecidos (${con})`, con], estimadas: [`Precio calculado (${estimadas})`, estimadas], sin: [`Sin anuncios (${sin})`, sin], todas: [`Todas (${pendientes.length})`, pendientes.length]};
  for (const b of grupo.querySelectorAll("[data-revision]")) {
    const [rotulo, cantidad] = botones[b.dataset.revision];
    const activo = st.filtro === "aprobar" && st.revision === b.dataset.revision;
    b.hidden = b.dataset.revision === "estimadas" && !admiteEstimadas;
    if (b.textContent !== rotulo) b.textContent = rotulo;
    b.disabled = !cantidad && !activo;
    b.setAttribute("aria-pressed", String(activo));
  }
}

const TANDA = 12;
function pintar() {
  resumen(); pintarFiltros();
  pintarRevision();
  if (st.error) return;
  const fn = FILTROS.find(x => x[0] === st.filtro)[2];
  const q = st.q.trim().toLowerCase();
  const lista = st.prendas.filter(fn).filter(p => !PUBLICAR_PAGE || st.filtro !== "aprobar" || st.revision === "todas"
    || claseRevision(p) === st.revision).filter(p => !q || [p.ficha.titulo, p.clave_drive, p.codigo_prenda]
    .some(valor => String(valor || "").toLowerCase().includes(q)));
  const nro = p => p.numero_prenda || 0, soles_ = p => Number(p.ficha.precio) || 0;
  lista.sort({ antigua: (a, b) => nro(a) - nro(b), "precio-asc": (a, b) => soles_(a) - soles_(b),
    "precio-desc": (a, b) => soles_(b) - soles_(a) }[st.ordenar] || ((a, b) => nro(b) - nro(a)));
  st.aprobacionesVisibles = lista.filter(POR_APROBAR);
  const enlazada = st.focoInicialResuelto ? -1 : lista.findIndex(p => p.id === new URLSearchParams(location.search).get("foco"));
  st.tope = Math.max(st.tope || TANDA, enlazada + 1);
  recordar(); anunciar(lista.length);
  const m = memoriaFoco();
  if (!lista.length) {
    const msg = q ? ["magnifying-glass", "No hay prendas con ese nombre", "Prueba con otra palabra."]
      : PUBLICAR_PAGE && st.filtro === "aprobar" && st.revision === "con" && st.prendas.some(POR_APROBAR)
        ? ["magnifying-glass", "Todavía no hay fichas con fuentes vigentes", "Revisa las fichas pendientes o busca más comparables."]
      : PUBLICAR_PAGE && st.filtro === "aprobar" && st.revision !== "todas" && st.prendas.some(POR_APROBAR)
        ? ["check-circle", "No hay fichas en este filtro", "Abre Todas para revisar las demás fichas."]
      : st.filtro === "vendidas" ? ["hand-coins", "Aún no hay vendidas", "Cuando vendas una, márcala con «Vendida» y se quita de Marketplace."]
      : st.filtro === "aprobar" ? ["check-circle", "Todo confirmado", "No hay borradores esperando confirmación."]
      : st.filtro === "turno" ? ["check-circle", "Nada por subir", "Aprueba prendas en «Por aprobar» y aparecerán aquí."]
      : st.filtro === "descartadas" ? ["package", "No hay descartadas", "Las prendas que descartes quedan aquí."]
      : ["package", "Aún no hay prendas publicadas", "Tus prendas aparecen aquí cuando se confirma su publicación en Marketplace."];
    $("lista").innerHTML = `<li class="vacio"><i class="ph ph-${msg[0]}" aria-hidden="true"></i><b>${msg[1]}</b><span>${msg[2]}</span></li>`;
    return;
  }
  // Por tandas: 67 fichas juntas eran ~240 MB de fotos y el navegador del celular se recargaba.
  // El data-id de «Ver más» es la ficha que sigue: así el foco pasa solo a ella.
  const resto = lista.length - st.tope;
  ponerLista(lista.slice(0, st.tope).map(fila).join("") + (resto > 0
    ? `<li class="ver-mas" data-id="${esc(lista[st.tope].id)}"><button type="button" class="btn" data-ver-mas>${resto === 1 ? "Ver la última" : resto <= TANDA ? `Ver las ${resto} que quedan` : `Ver ${TANDA} más (quedan ${resto})`}</button></li>` : ""));
  for (const [id, val] of Object.entries(st.valores)) {
    const inp = document.querySelector(`[data-precio="${id}"]`);
    if (inp) { inp.value = val; marcarCambio(inp); }
  }
  restaurarFoco(m);
}

async function cargar(manual = false, mantenerId = null) {
  const carga = ++cargaInventario;
  cargando++;
  try {
    const j = await api("/api/inventario");
    if (carga !== cargaInventario) return;
    st.publicador = j.publicador; st.freno = j.freno_publicar;
    const e = $("estado-pub"); e.classList.toggle("activo", !!j.publicador);
    const apagada = !j.publicador && window.PC_APAGADA; if (apagada) e.classList.add("activo");
    $("estado-txt").textContent = apagada ? "PC apagada" : !j.publicador ? "En espera" : j.publicador.modo === "precios" ? "Buscando precios…" : j.publicador.modo === "debate" ? `Debatiendo precios (${j.publicador.hechas || 0}/${j.publicador.total || 0})` : "Publicando…";
    st.descuento = j.descuento ?? 10; st.sinMercado = j.sin_mercado || 0;
    st.drivePend = j.drive_pendientes || [];
    if (st.publicador?.modo === "precios") st.vioPrecios = true;
    if (st.vioPrecios && !st.publicador) { st.vioPrecios = false; st.pidioPrecios = 0; avisarPrecios(j.prendas); }
    if (st.pidioPrecios && Date.now() - st.pidioPrecios > 60000) st.pidioPrecios = 0;  // nunca arrancó
    const firma = JSON.stringify([j.prendas, j.publicador?.modo, j.publicador?.actual]);
    const volvio = st.error || !!st.corte; st.error = false;
    st.prendas = j.prendas;
    pintarMercado(); avisoCorte("");
    // Nadie pierde el cursor: el repintado automático espera a que terminen de escribir.
    if (!manual && document.activeElement?.matches?.("#lista input, #lista textarea")) return;
    if (firma === st.firma && !volvio && !manual) return; // nada cambió: no se repinta
    st.firma = firma;
    for (const [id, b] of Object.entries(st.borradores)) {
      const p = st.prendas.find(x => x.id === id);
      if (!p || !(POR_APROBAR(p) || admiteSpeech(p))) delete st.borradores[id];
      else if (b.estimado !== String(b.precio ?? (Number(p.ficha.precio) || ""))) delete b.estimado;
    }
    const mantener = mantenerId && st.prendas.find(p => p.id === mantenerId && POR_APROBAR(p));
    if (PUBLICAR_PAGE && mantener && st.revision !== "todas" && st.revision !== claseRevision(mantener)) st.revision = "todas";
    if (!st.filtroElegido) {
      st.filtroElegido = true;
      st.revision = "todas";  // la prenda más nueva se ve primero, tenga fuentes o no
    }
    pintar();
    const foco = new URLSearchParams(location.search).get("foco");
    if (foco && !st.focoInicialResuelto) {
      const li = [...document.querySelectorAll("li[data-id]")].find(x => x.dataset.id === foco);
      if (li) {
        st.focoInicialResuelto = true;
        li.classList.add("foco-nuevo");
        if (li.tabIndex === -1) li.focus({ preventScroll: true });
        li.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
        setTimeout(() => li.classList.remove("foco-nuevo"), 3200);
      }
    }
  } catch (e) {
    if (carga !== cargaInventario) return;
    // Un corte de red no borra lo ya cargado: la lista y los filtros siguen sirviendo.
    if (st.firma) {
      $("estado-pub").classList.remove("activo");
      $("estado-txt").textContent = e.red ? "Sin conexión" : "Sin actualizar";
      avisoCorte(e.red ? "Sin conexión" : "No se pudo actualizar");
      return;
    }
    if (!st.error) {
      st.error = true;
      $("lista").innerHTML = `<li class="vacio"><i class="ph ph-plug" aria-hidden="true"></i><b>No pudimos abrir tu inventario</b>
        <span>Revisa tu conexión y vuelve a intentar.</span>
        <button type="button" class="btn btn-sm" id="reintentar"><i class="ph ph-arrow-clockwise" aria-hidden="true"></i>Reintentar</button></li>`;
      $("reintentar").onclick = () => cargar(true);
    }
  } finally { cargando--; }
}

function avisoCorte(titulo) {
  if (titulo === (st.corte || "")) return;
  st.corte = titulo;
  $("corte").innerHTML = titulo ? `<div class="aviso aviso-warn"><i class="ph ph-warning" aria-hidden="true"></i><div><b>${titulo}</b><p>Ves lo último que se cargó.</p></div>
    <button type="button" class="btn btn-sm">Reintentar</button></div>` : "";
}
$("corte").onclick = async e => {
  const b = e.target.closest("button"); if (!b) return;
  b.disabled = true; b.textContent = "Reintentando…";
  await cargar();
  if (st.corte && b.isConnected) { b.disabled = false; b.textContent = "Reintentar"; b.focus(); }
  if (st.corte) toast(st.corte === "Sin conexión" ? "Sigue sin conexión." : "Todavía no se pudo actualizar.", "warning");
};
addEventListener("online", () => cargar());

/* ---------- precio ---------- */
function marcarCambio(inp) {
  const id = inp.dataset.precio, cambia = inp.value !== "" && Number(inp.value) !== Number(inp.dataset.actual);
  document.querySelector(`[data-guardar="${id}"]`).hidden = !cambia;
  if (cambia) st.valores[id] = inp.value; else delete st.valores[id];
}
async function guardarPrecio(id, valor, btn) {
  if (st.enVuelo.has(id)) return;
  const n = Number(valor);
  if (!Number.isInteger(n) || n < 1 || n > 99999) { toast("Escribe el precio en soles, sin decimales, entre 1 y 99 999.", "warning"); return; }
  const p = st.prendas.find(x => x.id === id), antes = Number(p?.ficha.precio);
  const sug = p?.sugerido || {};
  if (btn && n !== antes && precioFueraRango(n, sug) && !confirm(`${soles(n)} es mucho ${n < sug.min ? "menos" : "más"} de lo que suele valer (${soles(sug.min)} a ${soles(sug.max)}).\n\n¿Guardar ese precio?`)) return;
  const inp = document.querySelector(`[data-precio="${id}"]`);
  st.enVuelo.add(id); ocupado(btn, true); if (inp) inp.readOnly = true;
  try {
    const j = await api(`/api/inventario/${id}`, { accion: "precio", precio: n });
    delete st.valores[id];
    const enMp = j.prenda.estado === "publicado";
    toast(`Precio ${soles(n)} guardado (antes ${soles(antes)}).` + (enMp ? " Se cambia en Marketplace en la próxima vuelta." : ""), "check-circle",
      antes && antes !== n ? { texto: "Deshacer", fn: () => guardarPrecio(id, antes) } : null);
    await cargar(true);
    document.querySelector(`[data-precio="${id}"]`)?.focus({ preventScroll: true });
  } catch (e) { toast(e.message, "warning"); ocupado(btn, false); }
  finally { st.enVuelo.delete(id); if (inp) inp.readOnly = false; }
}
$("lista").addEventListener("input", e => {
  if (e.target.dataset.precio) marcarCambio(e.target);
  const ap = e.target.dataset.ap;
  if (ap) { const id = e.target.dataset.id; (st.borradores[id] ||= {})[ap] = e.target.value; }
  if (ap === "precio" || e.target.dataset.apCosto || e.target.dataset.apDesc) {
    const li = e.target.closest("li.aprobar"), b = st.borradores[li.dataset.id] ||= {};
    if (e.target.dataset.apCosto) b.costo = e.target.value;
    if (e.target.dataset.apDesc) b.descuento = e.target.value;
    delete b.confirmacion;
    actualizarPrecioTarjeta(li);
  } else if (e.target.dataset.precio) actualizarVistaSpeech(e.target.closest("li"));
  if (e.target.dataset.speechCampo) {
    const li = e.target.closest("li");
    const b = st.borradores[li.dataset.id] ||= {};
    b.speech = actualizarVistaSpeech(li);
    const guardar = li.querySelector('[data-speech-accion="guardar"]');
    if (guardar && !b.speechOcupado) guardar.disabled = false;
  }
});
function actualizarPrecioTarjeta(li, confirmar = false) {
  const id = li.dataset.id, p = st.prendas.find(x => x.id === id);
  const sug = p.sugerido || {}, b = st.borradores[id] || {};
  const campo = $(`ap-p-${id}`), desc = $(`ap-dc-${id}`), costo = $(`ap-costo-${id}`).value;
  const descuento = desc.value !== "" && desc.validity.valid ? Number(desc.value) : Number(sug.descuento || 0);
  const cambiaDescuento = descuento !== Number(sug.descuento || 0);
  const previsto = cambiaDescuento ? precioPrevisto(sug, descuento) : sug;
  if (b.descuento !== undefined) {
    campo.value = cambiaDescuento ? previsto.precio || "" : b.precio ?? (Number(p.ficha.precio) || "");
  }
  const revisado = $(`ap-estimado-${id}`);
  if (revisado && b.estimado !== campo.value) {
    revisado.checked = false;
    delete b.estimado;
  }
  if (revisado && !confirmar) li.querySelector("[data-ap-revisar]").textContent = "";
  const detalle = li.querySelector("[data-ap-calculo]");
  detalle.innerHTML = detallePrecio(sug, Number(campo.value), previsto, descuento, esc(id));
  const avisos = avisosPrecio(Number(campo.value), costo, sug, previsto, confirmar);
  const aviso = $(`ap-w-${id}`), ganancia = li.querySelector("[data-ap-ganancia]");
  aviso.hidden = !avisos.aviso; aviso.textContent = avisos.aviso;
  ganancia.hidden = !avisos.ganancia; ganancia.textContent = avisos.ganancia;
  const btn = li.querySelector("[data-aprobar]");
  if (btn) btn.textContent = textoAprobar(p, Number(campo.value));
  actualizarVistaSpeech(li);
  return avisos.aviso;
}

function bloquearPrecio(id, bloqueado) {
  const li = $(`ap-p-${id}`)?.closest("li");
  if (!li) return;
  for (const inp of li.querySelectorAll('[data-ap-desc], [data-ap-costo], [data-ap="precio"]')) inp.readOnly = bloqueado;
  const marca = $(`ap-marca-${id}`);
  if (marca) marca.setAttribute("aria-disabled", String(bloqueado));
  const btn = li.querySelector("[data-aprobar]");
  if (btn) btn.disabled = bloqueado || !st.prendas.find(p => p.id === id)?.revision_precio?.firma;
}

async function guardarCampoPrecio(inp, accion) {
  const li = inp.closest("li.aprobar"), id = li.dataset.id;
  const p = st.prendas.find(x => x.id === id), b = st.borradores[id] ||= {};
  const actual = accion === "marca" ? !!p.sugerido?.marca_confirmada : accion === "costo" ? p.costo ?? "" : p.sugerido?.descuento ?? 0;
  if (st.guardandoPrecio.has(id)) {
    if (accion === "marca") inp.checked = actual;
    return;
  }
  const v = inp.value.trim(), vacio = accion === "costo" && v === "" && !inp.validity.badInput;
  if (accion !== "marca" && !vacio && (!/^\d+$/.test(v) || !inp.validity.valid)) {
    toast(accion === "costo" ? "Escribe el costo en soles, de 0 a 99 999." : "Escribe el descuento en %, de 0 a 90.", "warning");
    inp.focus();
    return;
  }
  const valor = accion === "marca" ? inp.checked : vacio ? "" : Number(v);
  if (valor === actual) {
    delete b[accion];
    return;
  }
  st.guardandoPrecio.add(id);
  bloquearPrecio(id, true);
  try {
    await api(`/api/inventario/${id}`, { accion, [accion === "marca" ? "confirmada" : accion]: valor });
    delete b[accion];
    if (accion === "descuento") delete b.precio;
    await cargar(true, id);
    const estado = $(`ap-guardado-${id}`);
    if (estado) {
      const final = $(`ap-p-${id}`).value;
      estado.textContent = final ? `Guardado. Se publicará a ${soles(final)}. Ahora toca «Aprobar».` : "Sin sugerencia de precio.";
    }
  } catch (err) {
    toast(err.message, "warning");
    if (accion === "marca") {
      const marca = $(`ap-marca-${id}`);
      if (marca) marca.checked = actual;
    }
  } finally {
    st.guardandoPrecio.delete(id);
    bloquearPrecio(id, false);
  }
}
$("lista").addEventListener("change", e => {
  const { apDesc, apCosto, apMarca, apEstimado } = e.target.dataset;
  if (apDesc || apCosto || apMarca) return guardarCampoPrecio(e.target, apDesc ? "descuento" : apCosto ? "costo" : "marca");
  if (apEstimado) {
    const b = st.borradores[apEstimado] ||= {};
    b.estimado = e.target.checked ? $(`ap-p-${apEstimado}`).value : undefined;
    e.target.closest("li").querySelector("[data-ap-revisar]").textContent = "";
  }
});
$("lista").addEventListener("keydown", e => {
  if ((e.target.dataset.apDesc || e.target.dataset.apCosto) && e.key === "Enter") {
    e.preventDefault();
    if (!e.repeat) guardarCampoPrecio(e.target, e.target.dataset.apDesc ? "descuento" : "costo");
    return;
  }
  const id = e.target.dataset.precio; if (!id) return;
  if (e.key === "Enter") { e.preventDefault(); if (!e.repeat) guardarPrecio(id, e.target.value, document.querySelector(`[data-guardar="${id}"]`)); }
  if (e.key === "Escape") { e.target.value = e.target.dataset.actual; marcarCambio(e.target); }
});

/* ---------- acciones ---------- */
$("lista").addEventListener("click", async e => {
  if (e.detail > 1 && e.target.closest("[data-foto-main]")) {
    e.preventDefault();
    return;
  }
  const cita = e.target.closest("[data-rev-fuente]");
  if (cita) {
    const enlace = $(cita.dataset.revFuente);
    if (enlace) {
      e.preventDefault();
      const grupo = enlace.closest("details");
      if (grupo) grupo.open = true;
      enlace.focus({preventScroll: true});
      enlace.scrollIntoView({block: "center", behavior: "instant"});
    }
    return;
  }
  const buscar = e.target.closest("button[data-buscar-precio], button[data-debate-precio]");
  if (buscar) {
    const id = buscar.dataset.buscarPrecio || buscar.dataset.debatePrecio;
    return pedirRevision(buscar, id, !!buscar.dataset.debatePrecio);
  }
  const mini = e.target.closest("button[data-foto-src]");
  if (mini) {
    const galeria = mini.closest(".foto-galeria");
    const principal = galeria?.querySelector("[data-foto-main]");
    const imagen = principal?.querySelector("img");
    if (!galeria || !principal || !imagen) return;
    const src = mini.dataset.fotoSrc;
    imagen.src = src;
    principal.href = src;
    imagen.alt = mini.querySelector("img")?.alt || imagen.alt;
    const numero = Number(mini.dataset.fotoIndex) + 1;
    const contador = galeria.querySelector(".foto-contador");
    if (contador) contador.textContent = `Foto ${numero} de ${galeria.querySelectorAll("button[data-foto-src]").length}`;
    galeria.querySelectorAll("button[data-foto-src]").forEach(x => x.setAttribute("aria-current", x === mini ? "true" : "false"));
    mini.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
    return;
  }
  const b = e.target.closest("button"); if (!b || b.id === "reintentar") return;
  if (b.dataset.speechAccion) return editarSpeech(b.closest("li").dataset.id, b.dataset.speechAccion);
  if (b.dataset.guardar) return guardarPrecio(b.dataset.guardar, document.querySelector(`[data-precio="${b.dataset.guardar}"]`).value, b);
  if (b.dataset.usar) {  // solo copia el sugerido al campo: guardar sigue siendo decisión tuya
    const inp = document.querySelector(`[data-precio="${b.dataset.usar}"]`);
    inp.value = b.dataset.valor; marcarCambio(inp); inp.focus(); inp.select();
    actualizarVistaSpeech(inp.closest("li"));
    return;
  }
  if (b.dataset.vendida) return confirmarVendida(b.dataset.vendida);
  if (b.dataset.apUsar) {
    const inp = document.querySelector(`[data-ap="precio"][data-id="${b.dataset.apUsar}"]`);
    if (inp.readOnly) return;
    inp.value = b.dataset.valor; inp.focus(); inp.select();
    inp.dispatchEvent(new Event("input", { bubbles: true }));
    return;
  }
  if (b.dataset.aprobar) return aprobar(b.dataset.aprobar, b);
  if (b.dataset.acc) {
    ocupado(b, true);
    try {
      await accion(b.dataset.id, b.dataset.acc);
    } catch (err) { toast(err.message, "warning"); ocupado(b, false); }
  }
});

async function accion(id, acc) {
  const siguiente = document.querySelector(`li[data-id="${id}"]`)?.nextElementSibling?.dataset.id;
  const j = await api(`/api/inventario/${id}`, { accion: acc });
  const borrador = st.borradores[id];
  if (acc === "descartar" || acc === "desaprobar") delete st.borradores[id];
  const msg = { publicar: "Lista: sube a Marketplace en unos minutos.", republicar: "Lista: vuelve a subir a Marketplace en unos minutos.",
    desaprobar: "Volvió a «Por aprobar».", descartar: "Descartada. No se publica y Drive no la vuelve a traer.",
    ya_publicada: "Quedó marcada como publicada.", es_otra: j.prenda.estado === "en_cola" ? "Volvió a la cola de publicación." : "Volvió a «Por aprobar».",
    deshacer: j.prenda.estado === "publicado" ? "Listo, sigue en Marketplace." : "Listo, la recuperaste." }[acc];
  toast(msg, "check-circle", acc === "descartar" ? { texto: "Deshacer", fn: () => (borrador && (st.borradores[id] = borrador), accion(id, "deshacer")).catch(err => toast(err.message, "warning")) } : null);
  await cargar(true);
  if (acc === "descartar" || acc === "ya_publicada" || (acc === "es_otra" && j.prenda.estado === "en_cola")) enfocarTarjeta(siguiente);
}

/* Tras aprobar o descartar: foco a la tarjeta (no al campo, para no abrir el teclado del celular) y que se vea entera. */
function enfocarTarjeta(id) {
  const li = (id && document.querySelector(`li.aprobar[data-id="${id}"]`)) || document.querySelector("li.aprobar");
  if (li) { li.focus({ preventScroll: true }); li.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }
  else $("filtros").querySelector('[aria-pressed="true"]')?.focus();
}

async function aprobar(id, btn) {
  const p = st.prendas.find(x => x.id === id);
  if (!p || p.posible_duplicado || st.guardandoPrecio.has(id)) return;
  const b = st.borradores[id] ||= {};
  if (b.descuento !== undefined) return guardarCampoPrecio($(`ap-dc-${id}`), "descuento");
  if (b.costo !== undefined) return guardarCampoPrecio($(`ap-costo-${id}`), "costo");
  const dispositivo = dispositivoId();
  if (!dispositivo) { toast("Habilita el almacenamiento de este navegador para registrar la aprobación.", "warning"); return; }
  const firma = p.revision_precio?.firma;
  if (!firma) { toast("Busca anuncios vigentes antes de aprobar.", "warning"); return; }
  const val = k => document.querySelector(`[data-ap="${k}"][data-id="${id}"]`)?.value ?? "";
  const titulo = val("titulo").trim(), precio = val("precio").trim();
  if (!titulo) { toast("Escribe el título: qué prenda es, marca y talla.", "warning"); document.querySelector(`[data-ap="titulo"][data-id="${id}"]`).focus(); return; }
  if (!/^\d+$/.test(precio) || +precio < 1 || +precio > 99999) { toast("Escribe el precio en soles, sin decimales, entre 1 y 99 999.", "warning"); document.querySelector(`[data-ap="precio"][data-id="${id}"]`).focus(); return; }
  const li = btn.closest("li"), revisado = $(`ap-estimado-${id}`);
  if (revisado && !revisado.checked) {
    li.querySelector("[data-ap-revisar]").textContent = "Marca la casilla para aprobar este precio.";
    revisado.focus();
    return;
  }
  const costo = $(`ap-costo-${id}`).value, clave = `${precio}:${costo}`;
  if ((precioFueraRango(+precio, p.sugerido || {}) || (costo !== "" && +precio <= +costo)) && b.confirmacion !== clave) {
    b.confirmacion = clave;
    actualizarPrecioTarjeta(li, true);
    return;
  }
  const siguiente = btn.closest("li")?.nextElementSibling?.dataset.id;
  ocupado(btn, true);
  try {
    const speech = st.borradores[id]?.speech;
    const { prenda } = await api(`/api/inventario/${id}`, { accion: "aprobar", titulo, precio, descripcion: val("descripcion"), dispositivo_id: dispositivo, fuentes: firma,
      ...(speech ? { speech } : {}) });
    delete st.borradores[id];
    const hora = new Date().getHours(), fuera = hora < 8 || hora >= 21;
    toast(prenda.estado !== "en_cola" ? `Aprobación registrada (${prenda.aprobaciones}/${prenda.aprobaciones_requeridas}). Falta la aprobación del admin.`
      : `Aprobada a ${soles(precio)}. ` + (fuera ? "Sube sola a Marketplace mañana desde las 8:00 a. m."
      : window.PC_APAGADA ? "Subirá a Marketplace cuando tu PC esté prendida." : "Sube sola a Marketplace en unos minutos."), "check-circle",
      { texto: "Deshacer", fn: () => accion(id, "desaprobar").catch(err => toast(err.message, "warning")) });
    await cargar(true);
    enfocarTarjeta(siguiente);
  } catch (e) { toast(e.message, "warning"); ocupado(btn, false); }
}

function confirmarVendida(id) {
  const p = st.prendas.find(x => x.id === id); if (!p) return;
  const d = $("dlg-vendida");
  $("dv-titulo").textContent = p.ficha.titulo; $("dv-precio").textContent = soles(p.ficha.precio);
  $("dv-img").innerHTML = p.fotos[0] ? `<img src="${esc(p.fotos[0])}" alt="">` : "";
  $("dv-p").textContent = p.estado === "publicado" ? "Se quita de Marketplace en la próxima vuelta y pasa a «Vendidas»."
    : "Todavía no estaba en Marketplace: solo pasa a «Vendidas».";
  d.returnValue = ""; d.showModal();
  d.addEventListener("close", async () => {
    const volver = () => (document.querySelector(`[data-vendida="${id}"]`) || document.querySelector(`li[data-id="${id}"]`) || $("buscar")).focus();
    if (d.returnValue !== "si") { volver(); return; }
    try {
      const j = await api(`/api/inventario/${id}`, { accion: "vendida" });
      const enMp = j.prenda.estado === "por_quitar";
      toast(enMp ? "Vendida. Se quita de Marketplace en la próxima vuelta." : "Vendida. Pasó a «Vendidas».", "hand-coins",
        { texto: "Deshacer", fn: () => accion(id, "deshacer").catch(err => toast(err.message, "warning")) });
      await cargar(true);
      $("buscar").focus();
    } catch (err) { toast(err.message, "warning"); volver(); }
  }, { once: true });
}

function pintarMercado() {
  if (!PUBLICAR_PAGE) return;
  $("debates-precio").hidden = !st.prendas.some(p => POR_APROBAR(p) && p.revision_precio?.puede_opinar);
  $("debates-precio").disabled = !!st.publicador;
  const b = $("mercado"), n = st.sinMercado, buscando = st.publicador?.modo === "precios";
  b.hidden = !n && !buscando && !st.pidioPrecios;
  b.disabled = !!st.publicador || !!st.pidioPrecios;  // un solo Chrome a la vez: no se reactiva hasta que termine
  $("mercado-txt").textContent = buscando ? `Buscando precios… (${Number(st.publicador.hechas || 0)} de ${Number(st.publicador.total || 0)})`
    : st.pidioPrecios ? (REMOTO ? "En espera de tu PC…" : "Abriendo Marketplace…") : `Buscar precios (${n} ${n === 1 ? "prenda" : "prendas"} sin comparar)`;
}
function avisarPrecios(prendas) {
  const por = prendas.filter(POR_APROBAR), con = por.filter(p => p.sugerido?.fuente === "mercado").length;
  if (st.sinMercado) toast("No se pudo buscar todo. Revisa que Facebook siga con la sesión abierta (página Cargar prenda) y vuelve a intentar.", "warning");
  else toast(`Listo: ${con} con precio de Marketplace` + (por.length - con ? `, ${por.length - con} sin anuncios para comparar (queda el estimado).` : "."));
}
$("mercado").onclick = async () => {
  const b = $("mercado"); ocupado(b, true);
  try {
    await api("/api/precios-mercado", {});
    st.pidioPrecios = Date.now();
    toast(REMOTO ? "Listo, tu PC buscará los precios cuando esté prendida." : "Buscando en Marketplace Lima. Se abre Chrome un momento: no lo cierres.");
  } catch (e) { toast(e.message, "warning"); }
  finally { b.removeAttribute("aria-busy"); pintarMercado(); setTimeout(() => cargar(true), 1500); }
};

async function pedirRevision(btn, id, debate) {
  ocupado(btn, true);
  try {
    const ruta = debate ? (id ? `/api/inventario/${id}/debate-precio` : "/api/precios/debates") : "/api/precios-mercado";
    await api(ruta, id && !debate ? { ids: [id] } : {});
    toast(debate ? "Opinión solicitada. Las respuestas aparecerán en la ficha." : "Búsqueda solicitada. Los enlaces aparecerán en la ficha.");
  } catch (e) { toast(e.message, "warning"); }
  finally { ocupado(btn, false); setTimeout(() => cargar(true), 1500); }
}
$("debates-precio").onclick = e => pedirRevision(e.currentTarget, null, true);

$("aplicar").onclick = async () => {
  if (!confirm(`${$("pend-t").textContent}\n\nSe hace ahora en Facebook Marketplace. Se publican hasta 8 prendas por día.\n\n¿Lo hago?`)) return;
  const b = $("aplicar"); ocupado(b, true);
  try { await api("/api/aplicar", {}); toast(REMOTO ? "Listo, tu PC aplicará los cambios cuando esté prendida." : "Empezó, sin abrir ventanas. No apagues la computadora hasta que termine."); }
  catch (e) { toast(e.message, "warning"); }
  finally { ocupado(b, false); setTimeout(() => cargar(true), 1500); }
};
$("filtros").onclick = e => { const b = e.target.closest("button"); if (b) { st.filtro = b.dataset.f; st.tope = TANDA; pintar(); } };
$("lista").addEventListener("click", e => { const b = e.target.closest("[data-ver-mas]"); if (!b) return;
  const sigue = b.closest("li").dataset.id;
  st.tope += TANDA; pintar();
  document.querySelector(`li[data-id="${sigue}"]`)?.focus({ preventScroll: true });
});
$("buscar").oninput = e => {
  st.q = e.target.value; st.tope = TANDA;
  if (PUBLICAR_PAGE && st.q.trim()) st.revision = "todas";
  pintar();
};
$("ordenar").onchange = e => { st.ordenar = e.target.value; st.tope = TANDA; pintar(); };
$("revision-filtros").onclick = e => {
  const b = e.target.closest("button[data-revision]");
  if (!b) return;
  st.filtro = "aprobar";
  st.revision = b.dataset.revision; st.tope = TANDA;
  pintar();
};

if (PUBLICAR_PAGE) {
  document.title = "Publicar y confirmar · ModaTexStore";
  $("flujo-publicar").hidden = false;
  $("resumen-aprobacion").hidden = false;
  $("control-publicacion").hidden = false;
  $("t-inv").textContent = "Prendas listas para confirmar";
  $("t-inv").nextElementSibling.textContent = "Revisa la foto y la talla, confirma el precio y aprueba. Al aprobar, la prenda pasa a la fila para publicarse.";
  $("buscar").placeholder = "Buscar para confirmar";
  document.querySelectorAll(".nav a").forEach(a => a.removeAttribute("aria-current"));
  document.querySelector('.nav a[href="/publicar"]')?.setAttribute("aria-current", "page");
}

recuperar();
addEventListener("pagehide", recordar);
document.addEventListener("visibilitychange", () => { if (document.hidden) recordar(); });
$("lista").addEventListener("input", recordar);
cargar(true);
// Si la anterior sigue en camino no se pide otra: con el servidor lento, cada una descartaba a la anterior y la lista no salía nunca.
setInterval(() => {
  if (!cargando && !document.hidden && !st.guardandoPrecio.size && !$("dlg-vendida").open) cargar();
}, 8000);
