"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const soles = n => "S/ " + Number(n || 0).toLocaleString("es-PE");
const PUBLICAR_PAGE = location.pathname === "/publicar";
const st = { prendas: [], firma: "", filtro: PUBLICAR_PAGE ? "aprobar" : "activas", q: "", publicador: null, valores: {}, enVuelo: new Set(), error: false, resumenDicho: "" };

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
  const op = cuerpo === undefined ? { cache: "no-store" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) };
  const r = await fetch(url, op);
  if (r.status === 401 && REMOTO) { location.href = "/entrar?vencio=1"; throw new Error("Tu sesión terminó."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(j.error || "No se pudo completar. Revisa que el programa siga abierto.");
  return j;
}
function ocupado(btn, si) { if (!btn) return; btn.disabled = si; si ? btn.setAttribute("aria-busy", "true") : btn.removeAttribute("aria-busy"); }


/* ---------- grupos ---------- */
const CERRADA = ["vendido", "por_quitar", "descartado"];
const ACTIVA = p => !CERRADA.includes(p.estado);
const POR_APROBAR = p => p.estado === "borrador" || p.estado === "error";
const EN_TURNO = p => p.estado === "en_cola" || p.estado === "publicando";
const FILTROS = [
  ["aprobar", "Por aprobar", POR_APROBAR],
  ["turno", "Por subir", EN_TURNO],
  ["publicado", "Publicadas", p => p.estado === "publicado"],
  ["vendidas", "Vendidas", p => p.estado === "vendido" || p.estado === "por_quitar"],
  ["descartadas", "Descartadas", p => p.estado === "descartado"],
];
const ESTADO_TXT = { borrador: "Por aprobar", en_cola: "Aprobada · sube sola a Marketplace", publicando: "Publicando ahora…",
  publicado: "Publicada", error: "Por aprobar · hubo un problema", por_quitar: "Vendida · se quita de Marketplace", vendido: "Vendida",
  descartado: "Descartada" };
const ESTADO_ICONO = { publicado: "check-circle", publicando: "circle-notch", borrador: "circle-dashed", en_cola: "clock",
  error: "warning-circle", por_quitar: "hand-coins", vendido: "hand-coins", descartado: "x-circle" };
const cuando = s => s ? new Date(s).toLocaleString("es-PE", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "";
const pendiente = p => p.estado === "por_quitar" || (p.estado === "publicado" && p.precio_pendiente);
st.borradores = {};  // lo que van escribiendo en las tarjetas «Por aprobar» (sobrevive al repintar)

function resumen() {
  const pub = st.prendas.filter(p => p.estado === "publicado");
  const aprobar = st.prendas.filter(POR_APROBAR);
  const vend = st.prendas.filter(p => p.estado === "vendido" || p.estado === "por_quitar");
  const suma = l => l.reduce((a, p) => a + Number(p.ficha.precio || 0), 0);
  $("r-pub").textContent = pub.length; $("r-pub-valor").textContent = pub.length ? soles(suma(pub)) + " en total" : "";
  $("r-cola").textContent = aprobar.length;
  const enCola = st.prendas.filter(p => p.estado === "en_cola").length;
  $("r-cola-txt").textContent = aprobar.length ? "Revísalas y apruébalas abajo" : (enCola ? `${enCola} aprobada${enCola > 1 ? "s" : ""} en turno` : "Nada pendiente");
  $("r-vend").textContent = vend.length; $("r-vend-valor").textContent = vend.length ? soles(suma(vend)) + " vendido" : "";

  const pend = st.prendas.filter(pendiente);
  const precios = pend.filter(p => p.estado === "publicado").length, quitar = pend.length - precios;
  $("pendientes").hidden = !pend.length && !enCola;
  const partes = [];
  if (quitar) partes.push(`${quitar} vendida${quitar > 1 ? "s" : ""} por quitar`);
  if (precios) partes.push(`${precios} precio${precios > 1 ? "s" : ""} por cambiar`);
  if (enCola) partes.push(`${enCola} aprobada${enCola > 1 ? "s" : ""} por publicar`);
  $("pend-t").textContent = partes.length ? partes.join(" · ") : "Marketplace al día";
  const trabajando = !!st.publicador;
  $("pend-p").textContent = trabajando ? "Lo está haciendo ahora. No cierres la ventana de Chrome que se abrió."
    : "Se hace solo en los próximos 15 minutos, si la computadora está prendida. ¿No quieres esperar?";
  $("aplicar").disabled = trabajando;

  const dicho = `${st.prendas.filter(ACTIVA).length} disponibles` + (partes.length ? " · " + partes.join(" · ") : "");
  if (dicho !== st.resumenDicho) { st.resumenDicho = dicho; $("inv-estado").textContent = dicho; }

  // Aviso de fotos nuevas en Drive que aún no se han importado.
  const pendDrive = st.drivePend || [];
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
  }
  for (const [k, , fn] of FILTROS) {
    const b = $("filtros").querySelector(`[data-f="${k}"]`), n = st.prendas.filter(fn).length;
    b.setAttribute("aria-pressed", String(st.filtro === k));
    b.querySelector("span").textContent = n;
    b.hidden = PUBLICAR_PAGE ? k !== "aprobar" : (k === "descartadas" && !n && st.filtro !== k);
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
  const id = esc(p.id), r = p.revision_precio || {}, enlaces = r.enlaces || [], debate = r.debate || {};
  const capturasGuardadas = enlaces.filter(e => e.captura).length;
  const montos = enlaces.map(e => Number(e.precio));
  const opiniones = debate.opiniones || [];
  const ver = e => {
    const n = Number(e.id);
    const motivo = e.motivo === "Comparable por tipo de prenda y marca"
      ? "Referencia por tipo de prenda. Marca, talla y modelo sin confirmar."
      : e.motivo;
    return `<li><div class="ref-line"><a class="ref-anuncio" id="fuente-${id}-${n}" href="${esc(e.url)}" target="_blank" rel="noopener"><b class="ref-p">${soles(e.precio)}</b><span><small>Anuncio ${n} · ${esc(e.fuente)} <span aria-hidden="true">↗</span><span class="sr">, se abre en otra pestaña</span></small>${esc(e.titulo || "Ver anuncio")}</span></a>${e.captura ? `<a class="ref-captura" href="${esc(e.captura)}" target="_blank" rel="noopener">Ver captura<span class="sr"> del anuncio ${n}, se abre en otra pestaña</span></a>` : ""}</div><small class="ref-motivo">${esc(motivo)}</small></li>`;
  };
  const lista = items => `<ul class="refs">${items.map(ver).join("")}</ul>`;
  const argumentos = opiniones.map(o => `<li><div class="debate-voto"><b>${esc(o.ia)}</b><strong>${soles(o.precio)}</strong></div><p>${esc(o.argumento)}</p><div class="debate-citas">${(o.fuentes || []).map(n => `<a href="#fuente-${id}-${Number(n)}" data-rev-fuente="fuente-${id}-${Number(n)}">Anuncio ${Number(n)}</a>`).join("")}</div></li>`).join("");
  const errores = (debate.errores || []).map(e => `<p class="hint">${esc(e)}</p>`).join("");
  const buscando = st.publicador?.actual === p.id || st.publicador?.modo === "debate";
  return `<section class="ap-desc evidencia-precio" aria-labelledby="fuentes-t-${id}">
      <div class="evidencia-cab"><h3 id="fuentes-t-${id}">Fuentes del precio</h3>${r.fecha ? `<time class="hint" datetime="${esc(r.fecha)}">Consulta del ${esc(new Date(r.fecha).toLocaleDateString("es-PE"))}</time>` : ""}</div>
      ${enlaces.length ? `<div class="evidencia-resumen"><b>Modelo exacto sin verificar</b><span>${enlaces.length} anuncios de prendas similares · ${soles(Math.min(...montos))} a ${soles(Math.max(...montos))}</span><small>${capturasGuardadas ? `${capturasGuardadas} de ${enlaces.length} anuncios con captura` : "Sin capturas guardadas. Abre los anuncios para revisar cada referencia."}</small></div>
      <details data-det="fuentes-${id}"><summary>Ver los ${enlaces.length} anuncios</summary>${lista(enlaces)}</details>` : ""}
      ${r.estimado ? `<div class="aviso aviso-warn"><i class="ph ph-warning" aria-hidden="true"></i><div><strong>Precio estimado, sin anuncios suficientes</strong><p>Revisa la foto y el precio antes de aprobar. Hacen falta dos celulares.</p></div></div>`
        : r.firma ? "" : `<p class="hint">Faltan comparables vigentes. La aprobación se habilita cuando haya fuentes suficientes.</p>`}
      ${argumentos || errores ? `<div class="debate-resumen">
        <div class="evidencia-cab"><b>Revisión con IA</b><small class="hint">${opiniones.length} de 3 respuestas</small></div>
        <div class="debate-votos">${opiniones.map(o => `<span>${esc(o.ia)} <b>${soles(o.precio)}</b></span>`).join("")}</div>
        <p>${debate.recomendado ? `<b>${soles(debate.recomendado)}</b> de referencia antes del descuento` : "Sin acuerdo. Se mantiene el cálculo de mercado."}</p>
        <details class="debate-argumentos" data-det="debate-${id}"><summary>Leer argumentos y citas</summary><ul>${argumentos}</ul>${errores}</details>
      </div>` : ""}
      <div class="ops"><button type="button" class="btn btn-sm" data-buscar-precio="${id}"${!r.busqueda || buscando ? " disabled" : ""}>${enlaces.length ? "Actualizar comparables" : "Buscar comparables"}</button>
      ${tieneFuentes(p) ? `<button type="button" class="btn btn-sm" data-debate-precio="${id}"${buscando ? " disabled" : ""}>${buscando ? "Debate en curso…" : opiniones.length ? "Repetir debate" : "Debatir con 3 IA"}</button>` : ""}
      ${r.busqueda ? `<a class="btn btn-sm btn-ghost" href="${esc(r.busqueda)}" target="_blank" rel="noopener">Abrir búsqueda <span aria-hidden="true">↗</span><span class="sr"> en Marketplace, en otra pestaña</span></a>` : ""}</div>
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
  const f = p.ficha, sug = p.sugerido || {}, id = esc(p.id), b = st.borradores[p.id] || {};
  const aprobadas = Number(p.aprobaciones) || 0, requeridas = Number(p.aprobaciones_requeridas) || 2;
  const pasoAprobacion = aprobadas >= requeridas
    ? "Lista para publicar"
    : aprobadas ? "Falta otro celular distinto" : "Primera aprobación";
  const textoBoton = aprobadas ? "Aprobar desde otro celular" : "Aprobar desde este celular";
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
  const distinto = sug.precio && Number(sug.precio) !== Number(precio);
  const ref = Number(sug.referencia) || 0, dcto = Number(sug.descuento ?? 0);
  const estimado = sug.fuente !== "mercado" && sug.fuente !== "tienda";
  const confiable = ref ? `<div class="ap-confiable"><span>${estimado ? "Precio estimado" : "Precio recomendado"} <b>${soles(ref)}</b></span>
      <span class="hint">${estimado ? "Sin anuncios comparados" : `${esc(etiquetaSug(sug))} · ${rangoSug(sug)}`}</span>${confianzaHtml(sug)}</div>` : "";
  // Bajar mucho el precio con un toque: el botón dice «Bajar a» y cuánto menos es que el tuyo.
  const menos = Number(precio) - Number(sug.precio), bajaFuerte = Number(precio) > 0 && menos > Number(precio) * 0.25;
  const usar = distinto ? `<button type="button" class="btn btn-ghost btn-xs" data-ap-usar="${id}" data-valor="${Number(sug.precio)}">${bajaFuerte ? "Bajar a" : "Usar"} ${soles(sug.precio)}</button>` : "";
  const dif = distinto && Number(precio) > 0 ? ` <small class="dif">(${soles(Math.abs(menos))} ${menos > 0 ? "menos" : "más"} que el tuyo)</small>` : "";
  const sugTxt = sug.precio ? (distinto ? `<span>Con ${dcto} % de descuento serían <b>${soles(sug.precio)}</b>${dif}</span>${usar}`
    : `<span class="ok-txt"><i class="ph ph-check" aria-hidden="true"></i>${soles(ref)} − ${dcto} %</span>`) : "";
  const visibles = st.aprobacionesVisibles || [];
  const pos = visibles.findIndex(x => x.id === p.id) + 1, total = visibles.length;
  const problema = p.estado === "error" && p.detalle ? `<div class="det">${esc(p.detalle)}</div>` : "";
  return `<li data-id="${id}" tabindex="-1" class="aprobar">
    ${foto}
    <div class="ap-campos">
      <div class="m">${p.codigo_prenda ? `<b>${esc(p.codigo_prenda)}</b>` : ""}<span class="estado e-${esc(p.estado)}"><i class="ph-fill ph-${ESTADO_ICONO[p.estado]}" aria-hidden="true"></i>${esc(ESTADO_TXT[p.estado])}</span>
        ${p.origen === "drive" ? `<span class="chip"><i class="ph ph-google-drive-logo" aria-hidden="true"></i>Foto ${esc(p.clave_drive.replace("prenda_", ""))} de Drive</span>` : ""}
        ${total > 1 ? `<span class="cuenta">${pos} de ${total}</span>` : ""}</div>
      ${problema}
      ${fuentesPrecio(p)}
      <div class="ops ap-ops-principal">
        <button type="button" class="btn btn-primary" data-aprobar="${id}"${p.revision_precio?.firma ? "" : " disabled"}><i class="ph ph-check" aria-hidden="true"></i>${p.revision_precio?.firma ? textoBoton : "Pendiente de fuentes"}</button>
        <button type="button" class="btn btn-ghost" data-acc="descartar" data-id="${id}"><i class="ph ph-x" aria-hidden="true"></i>Descartar</button>
      </div>
      <div class="aprobacion-paso" role="status"><i class="ph ph-shield-check" aria-hidden="true"></i><b>${aprobadas}/${requeridas} aprobaciones</b> · ${pasoAprobacion}<small>La segunda debe hacerse desde otro celular.</small></div>
      <div class="field">
        <label class="label" for="ap-t-${id}">Título <small>lo primero que ve el comprador</small></label>
        <input class="input" id="ap-t-${id}" maxlength="100" data-ap="titulo" data-id="${id}" value="${esc(titulo)}" placeholder="ej. Vestido Zara verde neón · talla S"${p.texto_foto ? ` aria-describedby="ap-h-${id}"` : ""}>
        ${p.texto_foto ? `<p class="hint" id="ap-h-${id}">Dice en la foto: «${esc(p.texto_foto.slice(0, 140))}${p.texto_foto.length > 140 ? "…" : ""}»</p>` : ""}
      </div>
      <div class="field">
        ${confiable}
        <div class="ap-calc">
          ${ref ? `<div class="ap-dcto"><label class="label" for="ap-dc-${id}">Descuento</label>
            <div class="input-pos"><input class="input" id="ap-dc-${id}" type="number" min="0" max="90" step="1" inputmode="numeric" data-ap-desc="${id}" value="${dcto}" aria-describedby="ap-ch-${id}"><span aria-hidden="true">%</span></div></div>
          <i class="ph ph-arrow-right ap-flecha" aria-hidden="true"></i>` : ""}
          <div class="ap-final"><label class="label" for="ap-p-${id}">Precio final <small>se publica</small></label>
            <div class="input-pre"><span aria-hidden="true">S/</span><input class="input" id="ap-p-${id}" type="number" min="1" max="99999" step="1" inputmode="numeric" data-ap="precio" data-id="${id}" value="${esc(precio)}"></div></div>
          <div class="sug">${sugTxt}</div>
        </div>
        ${ref ? `<p class="hint" id="ap-ch-${id}">Precio final = referencia − descuento. Cambia el descuento y se recalcula.</p>` : ""}
        <p class="aviso-precio" id="ap-w-${id}" role="alert" hidden></p>
        ${sug.razon ? `<p class="hint">${esc(sug.razon)}</p>` : ""}
      </div>
      <details class="ap-desc" data-desc="${id}">
        <summary><i class="ph ph-text-align-left" aria-hidden="true"></i>Descripción <small>(se publica así · toca para revisar)</small></summary>
        <label class="sr" for="ap-d-${id}">Descripción</label>
        <textarea class="textarea" id="ap-d-${id}" rows="8" maxlength="5000" data-ap="descripcion" data-id="${id}">${esc(desc)}</textarea>
      </details>
      ${editorSpeech(p, precio, true)}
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
      <span>${etiquetaSug(sug)} <b>${soles(sug.precio)}</b> · ${rangoSug(sug)}</span>${confianzaHtml(sug)}
      ${Number(sug.precio) !== Number(f.precio) ? `<button type="button" class="btn btn-ghost btn-xs" data-usar="${id}" data-valor="${Number(sug.precio)}">Usar ${soles(sug.precio)}</button>` : ""}
      ${porQue(sug, id)}
    </div>` : `<div class="sug"><span>${esc(sug.razon || "")}</span></div>`}`;

  let ops = "";
  if (p.estado === "en_cola") ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="desaprobar" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>Volver a revisar</button>`;
  if (p.estado === "publicado") ops += `<a class="btn btn-sm btn-ghost" href="/?editar=${encodeURIComponent(p.id)}"><i class="ph ph-pencil-simple" aria-hidden="true"></i>Editar ficha</a>`;
  if (p.estado === "descartado") ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="deshacer" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>Recuperar</button>`;
  if (p.estado === "por_quitar") ops += `<button type="button" class="btn btn-sm" data-acc="deshacer" data-id="${id}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>No se vendió</button>`;
  if (p.estado === "vendido") ops += `<button type="button" class="btn btn-sm btn-ghost" data-acc="republicar" data-id="${id}"><i class="ph ph-arrow-clockwise" aria-hidden="true"></i>Publicar de nuevo</button>`;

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
  if (li && $("lista").contains(a)) {
    const k = attrs.find(x => a.dataset?.[x] !== undefined);
    if (a.dataset?.fotoIndex !== undefined) sel = `li[data-id="${li.dataset.id}"] [data-foto-index="${a.dataset.fotoIndex}"]`;
    else if (a.dataset?.ap) sel = `[data-ap="${a.dataset.ap}"][data-id="${li.dataset.id}"]`;
    else if (k === "acc") sel = `[data-acc="${a.dataset.acc}"][data-id="${li.dataset.id}"]`;
    else if (k === "apUsar") sel = `[data-ap-usar="${li.dataset.id}"]`;
    else if (k) sel = `[data-${k}="${a.dataset[k]}"]`;
    else if (a.closest("[data-speech-editor]")) {
      const control = a.dataset.speechCampo ? `[data-speech-campo="${a.dataset.speechCampo}"]` : a.dataset.speechAccion ? "[data-speech-accion]" : "summary";
      sel = `[data-speech-editor="${li.dataset.id}"] ${control}`;
    }
    else if (a.tagName === "SUMMARY") sel = a.closest("details[data-desc]") ? `[data-desc="${li.dataset.id}"] summary` : `[data-det="${li.dataset.id}"] summary`;
    else if (a.tagName === "A") sel = `li[data-id="${li.dataset.id}"] .m a`;
    else sel = `li[data-id="${li.dataset.id}"]`;
  }
  const abiertos = [...document.querySelectorAll("details[data-det][open]")].map(d => d.dataset.det);
  const descs = [...document.querySelectorAll("details[data-desc][open]")].map(d => d.dataset.desc);
  const speeches = [...document.querySelectorAll("details[data-speech-editor][open]")].map(d => d.dataset.speechEditor);
  return { sel, li: li?.dataset.id, abiertos, descs, speeches };
}
function restaurarFoco(m) {
  for (const id of m.abiertos) { const d = document.querySelector(`details[data-det="${id}"]`); if (d) d.open = true; }
  for (const id of m.descs) { const d = document.querySelector(`details[data-desc="${id}"]`); if (d) d.open = true; }
  for (const id of m.speeches) { const d = document.querySelector(`details[data-speech-editor="${id}"]`); if (d) d.open = true; }
  if (!m.sel) return;
  const el = document.querySelector(m.sel) || (m.li && document.querySelector(`li[data-id="${m.li}"]`));
  el?.focus({ preventScroll: true });
}

const tieneFuentes = p => Boolean(p.revision_precio?.firma && !p.revision_precio.estimado);
const claseRevision = p => p.revision_precio?.estimado ? "estimadas" : tieneFuentes(p) ? "con" : "sin";

function pintarRevision() {
  if (!PUBLICAR_PAGE) return;
  const grupo = $("revision-filtros");
  const pendientes = st.prendas.filter(POR_APROBAR);
  const con = pendientes.filter(tieneFuentes).length;
  const estimadas = pendientes.filter(p => claseRevision(p) === "estimadas").length;
  const sin = pendientes.length - con - estimadas;
  const admiteEstimadas = pendientes.some(p => Object.hasOwn(p.revision_precio || {}, "estimado"));
  const texto = `${con} con fuentes${admiteEstimadas ? ` · ${estimadas} estimadas` : ""} · ${sin} pendientes de fuentes`;
  const resumenPrecio = $("revision-resumen");
  if (resumenPrecio.textContent !== texto) resumenPrecio.textContent = texto;
  grupo.hidden = false;
  if (!grupo.querySelector('[data-revision="estimadas"]')) {
    const sinFuentes = grupo.querySelector('[data-revision="sin"]');
    const boton = sinFuentes.cloneNode();
    boton.dataset.revision = "estimadas";
    sinFuentes.before(boton);
  }
  const botones = {con: [`Con fuentes (${con})`, con], estimadas: [`Estimadas (${estimadas})`, estimadas], sin: [`Pendientes de fuentes (${sin})`, sin], todas: [`Todas (${pendientes.length})`, pendientes.length]};
  for (const b of grupo.querySelectorAll("[data-revision]")) {
    const [rotulo, cantidad] = botones[b.dataset.revision];
    const activo = st.filtro === "aprobar" && st.revision === b.dataset.revision;
    b.hidden = b.dataset.revision === "estimadas" && !admiteEstimadas;
    if (b.textContent !== rotulo) b.textContent = rotulo;
    b.disabled = !cantidad && !activo;
    b.setAttribute("aria-pressed", String(activo));
    b.classList.toggle("btn-primary", activo);
  }
}

function pintar() {
  resumen(); pintarFiltros();
  pintarRevision();
  if (st.error) return;
  const fn = FILTROS.find(x => x[0] === st.filtro)[2];
  const q = st.q.trim().toLowerCase();
  const lista = st.prendas.filter(fn).filter(p => !PUBLICAR_PAGE || st.filtro !== "aprobar" || st.revision === "todas"
    || claseRevision(p) === st.revision).filter(p => !q || [p.ficha.titulo, p.clave_drive, p.codigo_prenda]
    .some(valor => String(valor || "").toLowerCase().includes(q)));
  st.aprobacionesVisibles = lista.filter(POR_APROBAR);
  const m = memoriaFoco();
  if (!lista.length) {
    const msg = q ? ["magnifying-glass", "No hay prendas con ese nombre", "Prueba con otra palabra."]
      : PUBLICAR_PAGE && st.filtro === "aprobar" && st.revision === "con" && st.prendas.some(POR_APROBAR)
        ? ["magnifying-glass", "Todavía no hay fichas con fuentes vigentes", "Revisa las fichas pendientes o busca más comparables."]
      : PUBLICAR_PAGE && st.filtro === "aprobar" && st.revision !== "todas" && st.prendas.some(POR_APROBAR)
        ? ["check-circle", "No hay fichas en este filtro", "Abre Todas para revisar las demás fichas."]
      : st.filtro === "vendidas" ? ["hand-coins", "Aún no hay vendidas", "Cuando vendas una, márcala con «Vendida» y se quita de Marketplace."]
      : st.filtro === "aprobar" ? ["check-circle", PUBLICAR_PAGE ? "Todo confirmado" : (st.prendas.some(EN_TURNO) ? "Listo, revisaste todas" : "Nada por aprobar"),
          PUBLICAR_PAGE ? "No hay borradores esperando confirmación." : (st.prendas.some(EN_TURNO) ? "Las aprobadas suben solas a Marketplace. Míralas en «Por subir»." : "Cuando subas fotos nuevas a Drive (Prenda_número_precio) aparecen aquí para que las revises.")]
      : ["package", "No hay prendas aquí", "Sube fotos a tu carpeta de Drive con el nombre Prenda_número_precio (ej. Prenda_12_90)."];
    $("lista").innerHTML = `<li class="vacio"><i class="ph ph-${msg[0]}" aria-hidden="true"></i><b>${msg[1]}</b><span>${msg[2]}</span></li>`;
    return;
  }
  $("lista").innerHTML = lista.map(fila).join("");
  for (const [id, val] of Object.entries(st.valores)) {
    const inp = document.querySelector(`[data-precio="${id}"]`);
    if (inp) { inp.value = val; marcarCambio(inp); }
  }
  restaurarFoco(m);
}

async function cargar(manual = false) {
  try {
    const j = await api("/api/inventario");
    st.publicador = j.publicador;
    const e = $("estado-pub"); e.classList.toggle("activo", !!j.publicador);
    const apagada = !j.publicador && window.PC_APAGADA; if (apagada) e.classList.add("activo");
    $("estado-txt").textContent = apagada ? "PC apagada" : !j.publicador ? "En espera" : j.publicador.modo === "precios" ? "Buscando precios…" : j.publicador.modo === "debate" ? `Debatiendo precios (${j.publicador.hechas || 0}/${j.publicador.total || 0})` : "Publicando ahora…";
    st.descuento = j.descuento ?? 10; st.sinMercado = j.sin_mercado || 0;
    st.drivePend = j.drive_pendientes || [];
    if (st.publicador?.modo === "precios") st.vioPrecios = true;
    if (st.vioPrecios && !st.publicador) { st.vioPrecios = false; st.pidioPrecios = 0; avisarPrecios(j.prendas); }
    if (st.pidioPrecios && Date.now() - st.pidioPrecios > 60000) st.pidioPrecios = 0;  // nunca arrancó
    const firma = JSON.stringify(j.prendas) + !!j.publicador;
    const volvio = st.error; st.error = false;
    st.prendas = j.prendas;
    pintarMercado();
    if (firma === st.firma && !volvio && !manual) return; // nada cambió: no se repinta
    st.firma = firma;
    for (const id of Object.keys(st.borradores)) if (!st.prendas.some(x => x.id === id && (POR_APROBAR(x) || admiteSpeech(x)))) delete st.borradores[id];
    if (!st.filtroElegido) {
      st.filtroElegido = true;
      const fichaEnlazada = new URLSearchParams(location.search).has("foco");
      st.revision = PUBLICAR_PAGE && !fichaEnlazada
        ? (["con", "estimadas", "sin"].find(k => st.prendas.some(p => POR_APROBAR(p) && claseRevision(p) === k)) || "todas") : "todas";
       st.filtro = PUBLICAR_PAGE ? "aprobar" : (st.prendas.some(POR_APROBAR) ? "aprobar" : st.prendas.some(EN_TURNO) ? "turno" : "publicado");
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
    if (!st.error) {
      st.error = true;
      $("lista").innerHTML = `<li class="vacio"><i class="ph ph-plug" aria-hidden="true"></i><b>No pudimos abrir tu inventario</b>
        <span>Revisa que el programa Auto Marketplace siga abierto en la computadora.</span>
        <button type="button" class="btn btn-sm" id="reintentar"><i class="ph ph-arrow-clockwise" aria-hidden="true"></i>Reintentar</button></li>`;
      $("reintentar").onclick = () => cargar(true);
    }
  }
}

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
  if (ap === "precio" || e.target.dataset.precio) actualizarVistaSpeech(e.target.closest("li"));
  if (e.target.dataset.speechCampo) {
    const li = e.target.closest("li");
    const b = st.borradores[li.dataset.id] ||= {};
    b.speech = actualizarVistaSpeech(li);
    const guardar = li.querySelector('[data-speech-accion="guardar"]');
    if (guardar && !b.speechOcupado) guardar.disabled = false;
  }
});
// Descuento de la prenda: al confirmarlo (salir del campo o Enter) se recalcula el precio final y se guarda.
async function guardarDescuento(inp) {
  const id = inp.dataset.apDesc, v = inp.value.trim();
  if (inp.dataset.enviado === v) return;
  if (!/^\d+$/.test(v) || +v > 90) { toast("Escribe el descuento en %, de 0 a 90.", "warning"); inp.focus(); return; }
  inp.dataset.enviado = v; inp.readOnly = true;
  try {
    await api(`/api/inventario/${id}`, { accion: "descuento", descuento: +v });
    if (st.borradores[id]) delete st.borradores[id].precio;  // el precio final pasa a ser el recalculado
    await cargar(true);
    document.querySelector(`[data-ap="precio"][data-id="${id}"]`)?.focus();
  } catch (err) { toast(err.message, "warning"); delete inp.dataset.enviado; }
  finally { inp.readOnly = false; }
}
$("lista").addEventListener("change", e => { if (e.target.dataset.apDesc) guardarDescuento(e.target); });
$("lista").addEventListener("keydown", e => {
  if (e.target.dataset.apDesc && e.key === "Enter") { e.preventDefault(); guardarDescuento(e.target); return; }
  const id = e.target.dataset.precio; if (!id) return;
  if (e.key === "Enter") { e.preventDefault(); if (!e.repeat) guardarPrecio(id, e.target.value, document.querySelector(`[data-guardar="${id}"]`)); }
  if (e.key === "Escape") { e.target.value = e.target.dataset.actual; marcarCambio(e.target); }
});

/* ---------- acciones ---------- */
$("lista").addEventListener("click", async e => {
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
    inp.value = b.dataset.valor; (st.borradores[b.dataset.apUsar] ||= {}).precio = inp.value; inp.focus(); inp.select();
    actualizarVistaSpeech(inp.closest("li"));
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
  if (acc === "descartar" || acc === "desaprobar") delete st.borradores[id];
  const msg = { publicar: "Lista: sube a Marketplace en unos minutos.", republicar: "Lista: vuelve a subir a Marketplace en unos minutos.",
    desaprobar: "Volvió a «Por aprobar».", descartar: "Descartada. No se publica y Drive no la vuelve a traer.",
    deshacer: j.prenda.estado === "publicado" ? "Listo, sigue en Marketplace." : "Listo, la recuperaste." }[acc];
  toast(msg, "check-circle", acc === "descartar" ? { texto: "Deshacer", fn: () => accion(id, "deshacer").catch(err => toast(err.message, "warning")) } : null);
  await cargar(true);
  if (acc === "descartar") enfocarTarjeta(siguiente);
}

/* Tras aprobar o descartar: foco a la tarjeta (no al campo, para no abrir el teclado del celular) y que se vea entera. */
function enfocarTarjeta(id) {
  const li = (id && document.querySelector(`li.aprobar[data-id="${id}"]`)) || document.querySelector("li.aprobar");
  if (li) { li.focus({ preventScroll: true }); li.scrollIntoView({ block: "start", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }
  else $("filtros").querySelector('[aria-pressed="true"]')?.focus();
}

async function aprobar(id, btn) {
  const dispositivo = dispositivoId();
  if (!dispositivo) { toast("Habilita el almacenamiento de este navegador para registrar la aprobación.", "warning"); return; }
  const firma = st.prendas.find(x => x.id === id)?.revision_precio?.firma;
  if (!firma) { toast("Busca comparables vigentes antes de aprobar.", "warning"); return; }
  const val = k => document.querySelector(`[data-ap="${k}"][data-id="${id}"]`)?.value ?? "";
  const titulo = val("titulo").trim(), precio = val("precio").trim();
  if (!titulo) { toast("Escribe el título: qué prenda es, marca y talla.", "warning"); document.querySelector(`[data-ap="titulo"][data-id="${id}"]`).focus(); return; }
  if (!/^\d+$/.test(precio) || +precio < 1 || +precio > 99999) { toast("Escribe el precio en soles, sin decimales, entre 1 y 99 999.", "warning"); document.querySelector(`[data-ap="precio"][data-id="${id}"]`).focus(); return; }
  const sug = st.prendas.find(x => x.id === id)?.sugerido || {}, w = $(`ap-w-${id}`);
  const raro = sug.precio && (+precio < sug.min * 0.5 || +precio > sug.max * 2);
  if (raro && w.dataset.visto !== precio) {  // 8 en vez de 80, 1000 en vez de 100: se pide un segundo toque
    w.dataset.visto = precio; w.hidden = false;
    w.textContent = `¿Seguro? ${soles(precio)} es mucho ${+precio < sug.min ? "menos" : "más"} de ${sug.fuente === "mercado" ? "lo que piden en Marketplace" : "lo que suele valer"} (S/ ${sug.min} a ${sug.max}). Toca «Aprobar» otra vez para dejarlo así.`;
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
    toast(prenda.estado !== "en_cola" ? `Aprobación registrada (${prenda.aprobaciones}/${prenda.aprobaciones_requeridas}). Continúa desde otro celular.`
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
  $("debates-precio").hidden = !st.prendas.some(p => POR_APROBAR(p) && tieneFuentes(p));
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
    toast(debate ? "Debate solicitado. Las opiniones aparecerán junto a las fuentes." : "Búsqueda solicitada. Los enlaces aparecerán en la ficha.");
  } catch (e) { toast(e.message, "warning"); }
  finally { ocupado(btn, false); setTimeout(() => cargar(true), 1500); }
}
$("debates-precio").onclick = e => pedirRevision(e.currentTarget, null, true);

$("aplicar").onclick = async () => {
  const b = $("aplicar"); ocupado(b, true);
  try { await api("/api/aplicar", {}); toast(REMOTO ? "Listo, tu PC aplicará los cambios cuando esté prendida." : "Empezó. Se abre Chrome: no lo cierres hasta que termine."); }
  catch (e) { toast(e.message, "warning"); }
  finally { ocupado(b, false); setTimeout(() => cargar(true), 1500); }
};
$("filtros").onclick = e => { const b = e.target.closest("button"); if (b) { st.filtro = b.dataset.f; pintar(); } };
$("buscar").oninput = e => {
  st.q = e.target.value;
  if (PUBLICAR_PAGE && st.q.trim()) st.revision = "todas";
  pintar();
};
$("revision-filtros").onclick = e => {
  const b = e.target.closest("button[data-revision]");
  if (!b) return;
  st.filtro = "aprobar";
  st.revision = b.dataset.revision;
  pintar();
};

if (PUBLICAR_PAGE) {
  document.title = "Publicar y confirmar · Auto Marketplace";
  $("flujo-publicar").hidden = false;
  $("t-inv").textContent = "Prendas listas para confirmar";
  $("t-inv").nextElementSibling.textContent = "Revisa la ficha de IA, consulta el precio con sus fuentes y registra las dos aprobaciones antes de publicar.";
  $("buscar").placeholder = "Buscar para confirmar";
  document.querySelectorAll(".nav a").forEach(a => a.removeAttribute("aria-current"));
  document.querySelector('.nav a[href="/publicar"]')?.setAttribute("aria-current", "page");
}

cargar(true);
setInterval(() => {
  const escribiendo = document.activeElement?.matches?.("li.aprobar input, li.aprobar textarea, [data-speech-campo]");
  if (!document.hidden && !Object.keys(st.valores).length && !escribiendo && !$("dlg-vendida").open) cargar();
}, 8000);
