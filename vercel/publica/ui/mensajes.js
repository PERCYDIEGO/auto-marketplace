"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const soles = n => "S/ " + Number(n || 0).toLocaleString("es-PE");
const st = { convs: [], sel: null, borradores: {}, firma: "", publicador: null, estado: {}, cada: 10,
  revisando: 0, vioRevision: false, enviando: false, error: "" };

/* Recargar o volver a ingresar no borra lo que estabas escribiendo. */
const MEMORIA = "am-mensajes";
function recordar() {
  try { sessionStorage.setItem(MEMORIA, JSON.stringify({ sel: st.sel, borradores: st.borradores })); } catch { /* sin almacenamiento: sigue igual */ }
}
function escribir(k, texto) { if (texto) st.borradores[k] = texto; else delete st.borradores[k]; recordar(); }

/* ---------- utilidades (mismas que el inventario) ---------- */
function toast(msg, icon = "check-circle") {
  const t = document.createElement("div"); t.className = "toast";
  t.innerHTML = `<i class="ph ph-${icon}" aria-hidden="true"></i><span></span>`;
  t.children[1].textContent = msg;
  setTimeout(() => t.remove(), 6500);
  $("toasts").append(t);
}
const REMOTO = !["127.0.0.1", "localhost"].includes(location.hostname);
async function api(url, cuerpo) {
  const op = cuerpo === undefined ? { cache: "no-store", signal: AbortSignal.timeout?.(60000) }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) };
  const r = await fetch(url, op).catch(() => {
    throw Object.assign(new Error("Sin conexión. Tu respuesta sigue aquí: vuelve a intentar cuando tengas internet."), { red: true });
  });
  if (r.status === 401 && REMOTO) { location.href = "/entrar?vencio=1"; throw new Error("Tu sesión terminó."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(j.error || "No se pudo completar. Revisa tu conexión y vuelve a intentar.");
  return j;
}
// «Hoy, 8:04 p. m.» · «29 nov, 3:12 p. m.» · «11 dic 2023, 9:05 a. m.»
const fechaHora = iso => {
  const soloDia = iso.length === 10, f = new Date(soloDia ? iso + "T00:00" : iso), hoy = new Date(), ayer = new Date(); ayer.setDate(ayer.getDate() - 1);
  const dia = f.toDateString() === hoy.toDateString() ? "Hoy" : f.toDateString() === ayer.toDateString() ? "Ayer"
    : f.toLocaleDateString("es-PE", { day: "numeric", month: "short", ...(f.getFullYear() !== hoy.getFullYear() && { year: "numeric" }) });
  return soloDia ? dia : `${dia}, ${f.toLocaleTimeString("es-PE", { hour: "numeric", minute: "2-digit", hour12: true })}`;
};
const haceCuanto = s => {
  if (!s) return "";
  const min = Math.round((Date.now() - new Date(s).getTime()) / 60000);
  return min < 1 ? "hace un momento" : min < 60 ? `hace ${min} min` : new Date(s).toLocaleString("es-PE", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
};
const conv = k => st.convs.find(c => c.clave === k);
const esMovil = () => matchMedia("(max-width: 760px)").matches;
const corto = (s, n) => s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s;

/* ---------- lista ---------- */
function etiquetaFila(c) {
  if (c.envios.some(x => x.estado === "error")) return `<span class="tag t-error"><i class="ph-fill ph-warning-circle" aria-hidden="true"></i>No se envió</span>`;
  if (c.envios.some(x => x.estado === "sin_confirmar")) return `<span class="tag t-error"><i class="ph ph-question" aria-hidden="true"></i>Revisar envío</span>`;
  if (c.envios.length) return `<span class="tag t-enviando"><i class="ph ph-clock" aria-hidden="true"></i>${c.envios.some(x => x.estado === "enviando") ? "Enviando" : "Por enviar"}</span>`;
  if (c.por_responder) return `<span class="tag t-resp">Por responder</span>`;
  return "";
}
function pintarLista() {
  const ul = $("convs");
  const foco = ul.contains(document.activeElement) ? document.activeElement.closest("[data-k]")?.dataset.k : null;
  if (!st.convs.length) {
    ul.innerHTML = `<li class="vacio"><i class="ph ph-tray" aria-hidden="true"></i><b>Todavía no hay mensajes</b><span>Cuando un comprador te escriba por Marketplace, aparece aquí.</span></li>`;
    return;
  }
  ul.innerHTML = st.convs.map(c => {
    const ult = c.mensajes[c.mensajes.length - 1];
    const vista = ult ? (ult.yo ? "Tú: " : "") + (archivoDe(ult.texto) || ult.texto) : c.vista;
    const tag = etiquetaFila(c);
    return `<li><button type="button" class="conv${c.sin_leer ? " nueva" : ""}" data-k="${esc(c.clave)}"${c.clave === st.sel ? ' aria-current="true"' : ""}>
      ${c.foto ? `<img src="${esc(c.foto)}" alt="" loading="lazy">` : `<span class="sin-foto"><i class="ph ph-t-shirt" aria-hidden="true"></i></span>`}
      <span class="conv-txt">
        <span class="conv-arriba"><b>${esc(c.comprador)}</b><small>${esc(c.fecha ? fechaHora(c.fecha) : ult?.cuando || c.hora)}</small></span>
        <span class="conv-arriba"><span class="conv-prenda">${esc(c.titulo)}</span>${tag}</span>
        <span class="conv-vista">${c.sin_leer ? '<span class="sr">Mensaje nuevo: </span>' : ""}${esc(vista)}</span>
      </span></button></li>`;
  }).join("");
  if (foco) (ul.querySelector(`[data-k="${CSS.escape(foco)}"]`) || ul.querySelector("[data-k]"))?.focus({preventScroll:true});
}

/* ---------- conversación ---------- */
/* Facebook describe un archivo con esta frase: se muestra como archivo y, si es tu catálogo, se descarga. */
const archivoDe = t => /^Un archivo adjunto, con el nombre (.+)$/.exec(t || "")?.[1] || "";
function archivoHtml(nombre) {
  const mio = nombre === "catalogo-modatexstore.pdf";
  const dentro = `<i class="ph-fill ph-file${/\.pdf$/i.test(nombre) ? "-pdf" : ""}" aria-hidden="true"></i><span>${esc(nombre)}<small>${mio ? "Descargar el catálogo de hoy" : "Ábrelo desde Facebook"}</small></span>`;
  return mio ? `<a class="auto-pdf" href="/api/catalogo.pdf">${dentro}</a>` : `<div class="auto-pdf">${dentro}</div>`;
}
const burbuja = m => `<li class="burb ${m.yo ? "yo" : "ellos"}"><span class="sr">${m.yo ? "Tú" : esc(m.de)}:</span>${archivoDe(m.texto) ? archivoHtml(archivoDe(m.texto)) : `<p>${esc(m.texto)}</p>`}<small>${esc(m.fecha ? fechaHora(m.fecha) : (m.cuando || "").replace(/\s?([ap])m$/i, " $1. m."))}</small></li>`;
const ESTADO_ENVIO = {
  pendiente: ["clock", "Por enviar"],
  enviando: ["circle-notch", "Enviando…"],
  error: ["warning-circle", "No se envió"],
  sin_confirmar: ["question", "Sin confirmar"],
};
function enviosHtml(c) {
  return c.envios.map(x => {
    const [ic, txt] = ESTADO_ENVIO[x.estado] || ESTADO_ENVIO.pendiente;
    let botones = "";
    if (x.estado === "pendiente") botones = `<button type="button" class="btn btn-ghost btn-xs" data-editar="${esc(x.id)}">Editar</button><button type="button" class="btn btn-ghost btn-xs" data-cancelar="${esc(x.id)}">Cancelar</button>`;
    if (x.estado === "error") botones = `<button type="button" class="btn btn-ghost btn-xs" data-reusar="${esc(x.id)}">Escribirla de nuevo</button><button type="button" class="btn btn-ghost btn-xs" data-descartar="${esc(x.id)}">Quitar aviso</button>`;
    if (x.estado === "sin_confirmar") botones = `<button type="button" class="btn btn-ghost btn-xs" data-descartar="${esc(x.id)}">Ya lo revisé</button>`;
    return `<li class="burb yo envio e-${esc(x.estado)}"><p>${esc(x.texto)}</p>
      <small><i class="ph ph-${ic}" aria-hidden="true"></i>${txt}</small>
      ${x.detalle ? `<span class="envio-det">${esc(x.detalle)}</span>` : ""}
      ${botones ? `<span class="envio-ops">${botones}</span>` : ""}</li>`;
  }).join("");
}
const ayuda = () => window.PC_APAGADA ? "Espera a que se prenda la PC. Si pasan 12 horas, no se envía."
  : "Sale en unos minutos desde la PC. Cuando salga, la verás como un mensaje más del chat.";
const vacioHilo = () => `<li class="hint">Aún no leí esta conversación: aparece en la próxima revisión (cada ${st.cada} min).</li>`;

function pintarHilo(nueva = false) {
  const c = conv(st.sel), panel = $("panel-hilo");
  $("chat").classList.toggle("viendo", !!c);
  if (!c) {
    panel.dataset.k = "";
    panel.innerHTML = `<div class="vacio"><i class="ph ph-chats-circle" aria-hidden="true"></i><b>Elige una conversación</b><span>Aquí ves lo que te escribió el comprador y le respondes.</span></div>`;
    return;
  }
  if (!nueva && panel.dataset.k === c.clave && panel.querySelector(".burbujas")) {
    // Misma conversación: se AGREGAN solo los mensajes nuevos (el lector de pantalla no relee todo)
    // y no se toca el cuadro donde estás escribiendo.
    const log = panel.querySelector(".burbujas"), caja = panel.querySelector(".hilo-scroll");
    const abajo = caja.scrollHeight - caja.scrollTop - caja.clientHeight < 40;
    // El servidor manda los últimos 200: al llegar uno nuevo se va el primero y la cantidad no cambia.
    const antes = panel.burbujas, ahora = c.mensajes.map(burbuja);
    let fuera = 0;
    while (fuera < antes.length && !antes.slice(fuera).every((h, i) => h === ahora[i])) fuera++;
    if (fuera < antes.length) {
      for (let i = 0; i < fuera; i++) log.firstElementChild.remove();
      log.insertAdjacentHTML("beforeend", ahora.slice(antes.length - fuera).join(""));
    } else if (antes.length || ahora.length) log.innerHTML = ahora.join("") || vacioHilo();
    panel.burbujas = ahora;
    const env = panel.querySelector(".envios"), nuevoEnv = enviosHtml(c);
    if (env.dataset.f !== nuevoEnv) { env.innerHTML = nuevoEnv; env.dataset.f = nuevoEnv; }
    const rap = panel.querySelector(".rapidas"), nuevoRap = rapidasHtml(c);
    if (rap.dataset.f !== nuevoRap) { rap.innerHTML = nuevoRap; rap.dataset.f = nuevoRap; }
    if (abajo) caja.scrollTop = caja.scrollHeight;
    return;
  }
  const p = c.prenda;
  const info = p ? `${soles(p.precio)}${p.estado === "vendido" || p.estado === "por_quitar" ? " · vendida" : ""}` : "";
  panel.dataset.k = c.clave;
  const rap = rapidasHtml(c), env = enviosHtml(c);
  panel.burbujas = c.mensajes.map(burbuja);
  panel.innerHTML = `
    <div class="hilo-cab">
      <button type="button" class="btn btn-ghost btn-icon volver" id="volver" aria-label="Volver a la lista"><i class="ph ph-arrow-left" aria-hidden="true"></i></button>
      ${c.foto ? `<img src="${esc(c.foto)}" alt="">` : ""}
      <div class="hilo-tit"><h2 id="hilo-t">${esc(c.comprador)}</h2><p>${esc(c.titulo)}${info ? ` · <b>${info}</b>` : ""}</p></div>
      ${p && p.url ? `<a class="btn btn-sm btn-ghost" href="${esc(p.url)}" target="_blank" rel="noopener" title="Ver publicación" aria-label="Ver publicación (se abre en otra pestaña)"><i class="ph ph-arrow-square-out" aria-hidden="true"></i><span class="txt-largo">Ver publicación</span><span class="sr"> (se abre en otra pestaña)</span></a>` : ""}
    </div>
    <div class="hilo-scroll">
      <div role="log" aria-labelledby="hilo-t" tabindex="0"><ol class="burbujas">${panel.burbujas.join("") || vacioHilo()}</ol></div>
      <ul class="envios" aria-live="polite" aria-label="Tus respuestas por enviar">${env}</ul>
    </div>
    <form class="redactar" id="redactar">
      <div class="rapidas" role="group" aria-label="Respuestas rápidas">${rap}</div>
      <label class="sr" for="texto">Tu respuesta a ${esc(c.comprador)}</label>
      <div class="redactar-fila">
        <textarea class="textarea" id="texto" rows="1" maxlength="1000" placeholder="Escribe tu respuesta…" aria-describedby="redactar-ayuda">${esc(st.borradores[c.clave] || "")}</textarea>
        <button type="submit" class="btn btn-primary" id="enviar"><i class="ph ph-paper-plane-tilt" aria-hidden="true"></i><span>Enviar</span></button>
      </div>
      <p class="hint" id="redactar-ayuda"><span id="ayuda-txt">${ayuda()}</span><span class="solo-teclado"> Ctrl + Enter también envía.</span></p>
    </form>`;
  panel.querySelector(".envios").dataset.f = env;
  panel.querySelector(".rapidas").dataset.f = rap;
  const caja = panel.querySelector(".hilo-scroll"); caja.scrollTop = caja.scrollHeight;
}
function rapidasHtml(c) {
  const sug = c.sugerida ? `<button type="button" class="chip-btn sugerida" data-texto="${esc(c.sugerida)}" aria-label="Usar respuesta sugerida: ${esc(c.sugerida)}"><i class="ph ph-lightbulb" aria-hidden="true"></i>«${esc(corto(c.sugerida, 28))}»</button>` : "";
  return sug + c.rapidas.map(r => `<button type="button" class="chip-btn" data-texto="${esc(r.texto)}">${esc(r.t)}</button>`).join("");
}

function abrir(k, enfocar = true) {
  st.sel = k; recordar();
  const c = conv(k);
  pintarLista(); pintarHilo(true);
  if (c && c.sin_leer) { c.sin_leer = false; api("/api/mensajes/vista", { clave: k }).catch(() => {}); pintarLista(); }
  if (enfocar) (esMovil() ? $("volver") : $("texto"))?.focus();
}

/* ---------- datos ---------- */
function pintarEstado() {
  const e = st.estado, pub = st.publicador, revisando = pub?.modo === "mensajes";
  $("estado-pub").classList.toggle("activo", !!pub);
  const apagada = !pub && !revisando && window.PC_APAGADA; if (apagada) $("estado-pub").classList.add("activo");
  $("estado-txt").textContent = apagada ? "PC apagada" : revisando ? "Revisando mensajes…" : pub ? "Publicando…" : "En espera";
  $("revisado").textContent = revisando ? "Revisando tus mensajes…"
    : pub ? "El navegador está ocupado publicando: reviso los mensajes al terminar."
    : e.revisado ? `Revisado ${haceCuanto(e.revisado)} · se revisa solo cada ${st.cada} min` : "Aún no se revisó la bandeja.";
  $("revisar").disabled = !!pub || !!st.revisando;
  const corte = st.error;
  $("msj-error-tit").textContent = corte || "No pude revisar tus mensajes";
  $("msj-error-txt").textContent = corte ? "Ves lo último que se cargó. Se vuelve a intentar solo." : e.error || "";
  $("msj-error").hidden = !corte && !e.error;
  if ($("ayuda-txt")) $("ayuda-txt").textContent = ayuda();
  const a = st.auto;
  if (!a) return;
  $("auto-barra").hidden = false; $("auto-activa").checked = a.activa;
  $("auto-estado").innerHTML = !a.activa ? "<b>Apagada</b> · nadie recibe respuesta automática"
    : e.error ? "<b>En pausa</b> · no se pudieron revisar los mensajes"
    : window.PC_APAGADA ? "<b>En pausa</b> · sale cuando se prenda la PC" : `<b>Encendida</b>${a.catalogo ? " · con catálogo PDF" : ""}`;
}
let ultimaCarga = 0, cargando = 0;
async function cargar(nueva = false) {
  const carga = ++ultimaCarga;
  cargando++;
  try {
    const j = await api("/api/mensajes");
    if (carga !== ultimaCarga) return; // llegó tarde: hay una más nueva
    if (!st.guardandoAuto) st.auto = j.auto;
    st.publicador = j.publicador; st.estado = j.estado || {}; st.cada = j.cada_minutos || 10; st.error = "";
    // «Revisar ahora» se reactiva cuando termina la revisión (o al minuto si nunca arrancó).
    if (st.publicador?.modo === "mensajes") st.vioRevision = true;
    if (st.revisando && ((st.vioRevision && !st.publicador) || Date.now() - st.revisando > 60000)) { st.revisando = 0; st.vioRevision = false; }
    pintarEstado();
    const firma = JSON.stringify(j.conversaciones);
    if (firma === st.firma && !nueva) return;
    st.firma = firma; st.convs = j.conversaciones;
    if (!st.sel && !esMovil() && st.convs.length) st.sel = st.convs[0].clave;
    if (st.sel && !conv(st.sel)) st.sel = null;
    pintarLista(); pintarHilo(nueva);
    const n = j.sin_leer || 0;
    document.title = (n ? `(${n}) ` : "") + "Mensajes · ModaTexStore";
    document.querySelectorAll("[data-nav-num]").forEach(b => { b.hidden = !n; b.textContent = n; b.setAttribute("aria-label", `${n} sin leer`); });
  } catch (e) {
    const corte = e.red ? "Sin conexión" : "No se pudo actualizar";
    if (carga === ultimaCarga && st.error !== corte) { st.error = corte; pintarEstado(); }
  } finally { cargando--; }
}

/* ---------- eventos ---------- */
/* Se suma a lo que ya escribiste; nunca lo reemplaza. */
function ponerTexto(t) {
  const ta = $("texto"), actual = ta.value.trim();
  ta.value = !actual ? t : actual.includes(t) ? ta.value : `${actual} ${t}`;
  escribir(st.sel, ta.value); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
}
$("convs").onclick = e => { const b = e.target.closest("[data-k]"); if (b) abrir(b.dataset.k); };
// El catálogo se baja sin salir del chat; si falla, se avisa aquí.
$("panel-hilo").addEventListener("click", async e => {
  const a = e.target.closest("a.auto-pdf");
  if (!a) return;
  e.preventDefault();
  if (a.getAttribute("aria-busy")) return;
  a.setAttribute("aria-busy", "true");
  toast("Preparando el catálogo…", "clock");
  const error = "No se pudo descargar el catálogo. Inténtalo de nuevo.";
  try {
    const r = await fetch("/api/catalogo.pdf", { cache: "no-store" });
    if (!r.ok) throw new Error((await r.json().catch(() => null))?.error || error);
    const url = URL.createObjectURL(await r.blob());
    const baja = Object.assign(document.createElement("a"), { href: url, download: "catalogo-modatexstore.pdf" });
    document.body.append(baja); baja.click(); baja.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60000);
    toast("Catálogo descargado.");
  } catch (err) { toast(err instanceof TypeError ? error : err.message, "warning"); }
  finally { a.removeAttribute("aria-busy"); }
});
$("panel-hilo").addEventListener("click", async e => {
  const t = e.target.closest("button"); if (!t) return;
  if (t.id === "volver") { const k = st.sel; st.sel = null; recordar(); pintarLista(); pintarHilo(); document.querySelector(`[data-k="${CSS.escape(k)}"]`)?.focus(); return; }
  if (t.dataset.texto !== undefined) {
    ponerTexto(t.dataset.texto);
    return;
  }
  if (t.dataset.cancelar || t.dataset.descartar) {
    t.disabled = true;
    try {
      if (t.dataset.cancelar) { await api("/api/mensajes/cancelar", { id: t.dataset.cancelar }); toast("Cancelada: no se envía."); }
      else await api("/api/mensajes/descartar", { id: t.dataset.descartar });
    } catch (err) { toast(err.message, "warning"); }
    await cargar(); $("texto")?.focus(); return;
  }
  if (t.dataset.editar) {
    // Se retira de la cola antes de editar: si la PC ya la tomó, el servidor avisa y no sale dos veces.
    const k = st.sel, x = conv(k)?.envios.find(v => v.id === t.dataset.editar); if (!x) return;
    t.disabled = true;
    try {
      await api("/api/mensajes/cancelar", { id: x.id });
      if (st.sel === k) ponerTexto(x.texto); else escribir(k, [st.borradores[k], x.texto].filter(Boolean).join(" "));
      toast("Edítala y toca Enviar: la anterior ya no sale.");
    } catch (err) { toast(err.message, "warning"); }
    await cargar(); return;
  }
  if (t.dataset.reusar) {
    const x = conv(st.sel)?.envios.find(v => v.id === t.dataset.reusar);
    if (x) ponerTexto(x.texto);
  }
});
$("panel-hilo").addEventListener("input", e => { if (e.target.id === "texto") escribir(st.sel, e.target.value); });
$("panel-hilo").addEventListener("keydown", e => {
  if (e.target.id === "texto" && e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $("redactar").requestSubmit(); }
});
$("panel-hilo").addEventListener("submit", async e => {
  e.preventDefault();
  if (st.enviando) return;  // doble toque o Ctrl+Enter repetido: una sola respuesta
  const ta = $("texto"), texto = ta.value.trim(), k = st.sel, b = $("enviar");
  if (!texto) { toast("Escribe la respuesta o toca una respuesta rápida.", "warning"); ta.focus(); return; }
  st.enviando = true; b.disabled = true; b.setAttribute("aria-busy", "true");
  try {
    const j = await api("/api/mensajes/enviar", { clave: k, texto });
    const ta2 = $("texto");
    if ((st.borradores[k] || "").trim() === texto) escribir(k, "");
    if (st.sel === k && ta2?.value.trim() === texto) ta2.value = "";
    toast(window.PC_APAGADA ? "Lista. Se enviará cuando tu PC esté prendida." : j.ocupado ? "Lista. Sale en cuanto el navegador termine de publicar." : "Lista. Sale en unos minutos.");
    await cargar();
    if (st.sel === k) $("texto")?.focus();
  } catch (err) { toast(err.message, "warning"); }
  finally { st.enviando = false; const b2 = $("enviar"); if (b2) { b2.disabled = false; b2.removeAttribute("aria-busy"); } }
});
$("revisar").onclick = async () => {
  st.revisando = Date.now(); st.vioRevision = false; pintarEstado();
  try { await api("/api/mensajes/revisar", {}); toast(window.PC_APAGADA ? "Tu PC revisará los mensajes cuando esté prendida." : "Revisando tus mensajes (tarda unos 20 segundos)."); }
  catch (err) { st.revisando = 0; toast(err.message, "warning"); }
  pintarEstado(); setTimeout(cargar, 1500);
};

/* ---------- respuesta automática ---------- */
const dlgAuto = $("dlg-auto"), textoAuto = $("auto-texto");
const autoCambio = () => textoAuto.value !== st.auto.texto || $("auto-catalogo").checked !== st.auto.catalogo;
function vistaAuto() {
  const c = conv(st.sel) || st.convs[0], nombre = c?.comprador.split(" ")[0] || "Ana", prenda = c?.nombre_prenda || "Vestido para mujer marca Zara";
  $("auto-ejemplo").textContent = `(ejemplo: ${nombre})`;
  $("auto-vista").textContent = textoAuto.value.trim().replaceAll("{nombre}", nombre).replaceAll("{prenda}", prenda) || "Escribe el mensaje.";
  $("auto-pdf").hidden = !$("auto-catalogo").checked;
  $("auto-cuenta").textContent = `${textoAuto.value.length}/${textoAuto.maxLength}`;
}
async function guardarAuto(cambios) {
  st.guardandoAuto = true;  // que la actualización de cada 8 s no pise lo que se está guardando
  try { st.auto = (await api("/api/mensajes/auto", { ...st.auto, ...cambios })).auto; ultimaCarga++; }  // una consulta que salió antes trae el valor viejo
  finally { st.guardandoAuto = false; pintarEstado(); }
}
$("auto-activa").onchange = async e => {
  const c = e.target, activa = c.checked; c.disabled = true;
  try {
    await guardarAuto({ activa });
    toast(activa ? "Encendida. Responde a los mensajes que lleguen desde ahora." : "Apagada. Si había alguna por salir, se canceló.");
  } catch (err) { toast(err.message, "warning"); }
  c.disabled = false; c.focus();
};
$("auto-editar").onclick = () => {
  textoAuto.value = st.auto.texto; $("auto-catalogo").checked = st.auto.catalogo;
  vistaAuto(); dlgAuto.showModal();
};
const cerrarAuto = () => { if (!autoCambio() || confirm("Tienes cambios sin guardar. ¿Descartarlos?")) dlgAuto.close(); };
dlgAuto.addEventListener("cancel", e => { e.preventDefault(); cerrarAuto(); });
dlgAuto.addEventListener("click", e => { if (e.target.closest("[data-cerrar]")) cerrarAuto(); });
$("auto-form").addEventListener("input", vistaAuto);
$("auto-form").addEventListener("submit", async e => {
  e.preventDefault();
  if (!textoAuto.value.trim()) { toast("Escribe el mensaje automático.", "warning"); textoAuto.focus(); return; }
  const b = $("auto-guardar"); b.disabled = true;
  try {
    await guardarAuto({ texto: textoAuto.value, catalogo: $("auto-catalogo").checked });
    dlgAuto.close(); toast(st.auto.activa ? "Mensaje guardado." : "Mensaje guardado. La respuesta automática sigue apagada.");
  } catch (err) { toast(err.message, "warning"); }
  b.disabled = false;
});

addEventListener("online", () => cargar());
try {
  const m = JSON.parse(sessionStorage.getItem(MEMORIA) || "null");
  if (m) { st.sel = m.sel; st.borradores = m.borradores || {}; }
} catch { /* memoria dañada: se empieza de cero */ }
cargar(true);
setInterval(() => { if (!cargando && !document.hidden) cargar(); }, 8000);
