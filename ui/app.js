"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MAX_FOTOS = 1, MAX_MB = 15;
const st = { fotos: [], fotos_rol: [], tags: [], tocado: new Set(), editando: null, opciones: null, prendas: [], filtro: "todas", publicador: null, captura_id: null, subiendo: false, subida_pendiente: Promise.resolve() };
let configuracionInicial = Promise.resolve();

/* ---------- utilidades ---------- */
function toast(msg, icon = "check-circle", fijo = false) {
  const t = document.createElement("div"); t.className = "toast";
  t.innerHTML = `<i class="ph ph-${icon}" aria-hidden="true"></i><span></span>`;
  t.children[1].textContent = msg;
  if (fijo) { const b = document.createElement("button"); b.type = "button"; b.setAttribute("aria-label", "Cerrar aviso"); b.innerHTML = '<i class="ph ph-x"></i>'; b.onclick = () => t.remove(); t.append(b); }
  else setTimeout(() => t.remove(), 5500);
  $("toasts").append(t);
}
/* En internet (Vercel) cada envío admite ~4 MB: las fotos se achican aquí antes de subir (en la PC no hace falta). */
const REMOTO = !["127.0.0.1", "localhost"].includes(location.hostname);
const MAX_ENVIO = 3.8 * 1024 * 1024;
async function achicarFoto(file, lado = 1600, calidad = 0.85) {
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const k = Math.min(1, lado / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas"); c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    const ctx = c.getContext("2d"); ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height); ctx.drawImage(bmp, 0, 0, c.width, c.height);
    bmp.close?.();  // libera memoria en el celular
    const blob = await new Promise(ok => c.toBlob(ok, "image/jpeg", calidad));
    return blob ? new File([blob], (file.name || "foto").replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" }) : file;
  } catch { return file; }
}
async function achicarForm(fd) {
  for (const [lado, calidad] of [[1600, 0.85], [1280, 0.75], [1024, 0.7]]) {  // si pesa mucho, se aprieta más
    const nuevo = new FormData(); let total = 0;
    for (const [k, v] of fd.entries()) {
      const x = v instanceof File && v.type.startsWith("image/") ? await achicarFoto(v, lado, calidad) : v;
      total += x instanceof Blob ? x.size : String(x).length; nuevo.append(k, x);
    }
    if (total <= MAX_ENVIO) return nuevo;
  }
  throw new Error("Las fotos pesan mucho para subirlas juntas. Sube menos fotos (por ejemplo 5) o usa fotos JPG.");
}
async function api(url, cuerpo, metodo) {
  if (REMOTO && cuerpo instanceof FormData) cuerpo = await achicarForm(cuerpo);
  const op = cuerpo === undefined ? { method: metodo || "GET", cache: "no-store" }
    : cuerpo instanceof FormData ? { method: "POST", body: cuerpo }
    : { method: metodo || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) };
  if (op.method === "GET" && typeof AbortSignal.timeout === "function") op.signal = AbortSignal.timeout(10000);
  const r = await fetch(url, op);
  if (r.status === 401 && REMOTO) { location.href = "/entrar?vencio=1"; throw new Error("Tu sesión terminó."); }
  if (r.status === 413) throw new Error("Las fotos pesan mucho para subirlas juntas. Sube menos fotos a la vez.");
  const j = await r.json().catch(() => ({}));
  if (!r.ok || j.ok === false) throw new Error(j.error || "Error " + r.status);
  return j;
}
const soles = n => n ? "S/ " + Number(n).toLocaleString("es-PE") : "S/ —";
const fecha = s => s ? new Date(s).toLocaleString("es-PE", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) : "";
function ocupado(btn, si) { btn.disabled = si; si ? btn.setAttribute("aria-busy", "true") : btn.removeAttribute("aria-busy"); }


/* ---------- fotos ---------- */
// Rol de cada foto: la primera siempre es la portada; las demás pueden marcarse
// como etiqueta (marca), acabado (detalle) o panorámica (prenda completa).
const ROLES = [["", "Normal"], ["etiqueta", "Etiqueta"], ["acabado", "Detalle"], ["panoramica", "De lejos"]];
function alinearRoles() {
  st.fotos_rol = st.fotos.map((_, i) => i === 0 ? "portada" : (ROLES.some(([k]) => k === st.fotos_rol[i]) ? st.fotos_rol[i] : ""));
}
async function subirFotosAlInstante(nuevas) {
  if (!nuevas.length) return;
  st.subida_pendiente = st.subida_pendiente.then(async () => {
    st.subiendo = true;
    try {
      const fd = new FormData(); nuevas.forEach(f => fd.append("fotos", f.file));
      const url = st.captura_id ? "/api/capturas/" + st.captura_id + "/fotos" : "/api/capturas";
      const j = await api(url, fd);
      st.captura_id = j.id;
      toast("Foto" + (nuevas.length > 1 ? "s" : "") + " cargada" + (nuevas.length > 1 ? "s" : "") + " en la nube.", "cloud-arrow-up");
    } catch (e) {
      toast("La foto quedó en el celular, pero no se pudo cargar: " + e.message, "warning-circle", true);
    } finally { st.subiendo = false; }
  });
  return st.subida_pendiente;
}
function agregarFotos(lista) {
  if (st.quitanda) return;
  const validas = [...lista].filter(f => /^image\/(png|jpeg)$/.test(f.type));
  if (validas.length < lista.length) toast("Solo fotos JPG o PNG.", "warning");
  const ok = validas.filter(f => f.size <= MAX_MB * 1048576);
  if (ok.length < validas.length) toast(`Algunas fotos pasan de ${MAX_MB} MB y no se agregaron.`, "warning");
  const libres = MAX_FOTOS - st.fotos.length;
  if (ok.length > libres) toast("Carga una sola imagen final editada con Gemini por prenda.", "warning");
  const nuevas = ok.slice(0, Math.max(0, libres)).map(f => ({ file: f, url: URL.createObjectURL(f) }));
  nuevas.forEach(f => st.fotos.push(f));
  pintarFotos();
  const foto = nuevas[0];
  subirFotosAlInstante(nuevas).then(async () => {
    await configuracionInicial;
    if (foto && !st.editando && st.fotos[0] === foto) describirFotosConIA(true);
  });
}
function pintarFotos() {
  const editando = st.editando;
  const fotos = editando ? editando.fotos.map(u => ({ url: u })) : st.fotos;
  if (!editando) alinearRoles();
  const selRol = i => `<select class="rol-sel" data-rol="${i}" aria-label="Qué muestra la foto ${i + 1}">${ROLES.map(([k, n]) => `<option value="${k}"${st.fotos_rol[i] === k ? " selected" : ""}>${n}</option>`).join("")}</select>`;
  $("fotos").innerHTML = fotos.map((f, i) => `<div class="foto"><img src="${esc(f.url)}" alt="Foto ${i + 1}">${i === 0 ? '<span class="portada">Portada</span>' : (editando ? "" : selRol(i))}${editando ? "" : `<button type="button" class="quitar" data-i="${i}" aria-label="Quitar foto ${i + 1}"><i class="ph ph-x" aria-hidden="true"></i></button>`}</div>`).join("");
  $("n-fotos").textContent = fotos.length ? "imagen lista" : "sin imagen";
  $("drop").hidden = !!editando;
  $("rehacer").disabled = !!editando || !fotos.length || !!st.leyendo;
  $("ia-ayuda").hidden = !!editando || !fotos.length;
  $("mp-img").innerHTML = fotos[0] ? `<img src="${esc(fotos[0].url)}" alt="">` : '<i class="ph ph-image" aria-hidden="true"></i>';
}
$("fotos").addEventListener("click", async e => {
  const b = e.target.closest("button[data-i]"); if (!b) return;
  if (st.quitanda) return;
  st.quitanda = true;
  ocupado(b, true);
  try {
    await st.subida_pendiente;
    if (st.captura_id) await api(`/api/inventario/${st.captura_id}`, { accion: "descartar" });
    limpiar();
    $("drop").focus();
  } catch (e) {
    toast("No se pudo quitar el borrador: " + e.message, "warning-circle", true);
    ocupado(b, false);
  } finally { st.quitanda = false; }
});
$("fotos").addEventListener("change", e => {
  const s = e.target.closest("select[data-rol]"); if (s) st.fotos_rol[+s.dataset.rol] = s.value;
});

async function describirFotosConIA(automatico = false) {
  const foto = st.fotos[0];
  if (!foto || st.leyendo || st.quitanda) return;
  await configuracionInicial;
  if (st.fotos[0] !== foto || st.leyendo || st.quitanda) return;
  if (!st.opciones?.ia) {
    if (automatico) {
      toast("Imagen cargada. El lector de IA no está disponible en este momento.", "sparkle", true);
      return;
    }
    toast("La lectura por IA no está disponible en este momento. Puedes conservar la imagen como borrador.", "sparkle", true);
    return;
  }
  const btn = $("rehacer"), etiqueta = btn.querySelector("span");
  st.leyendo = foto;
  ocupado(btn, true);
  etiqueta.textContent = "Leyendo imagen…";
  try {
    const fd = new FormData(); fd.append("fotos", foto.file);
    const { texto } = await api("/api/describir", fd);
    if (st.fotos[0] !== foto || st.quitanda) return;
    $("desc").value = texto;
    const { ficha } = await api("/api/generar", { descripcion: $("desc").value.trim() });
    if (st.fotos[0] !== foto || st.quitanda) return;
    ponerFicha(ficha, false);
    pintarDetectado(ficha);
    if (automatico && st.captura_id) {
      await api(`/api/capturas/${st.captura_id}/ficha`, { ficha });
    }
    toast(automatico ? "Imagen leída. El borrador fue creado; el precio se validará con el mercado." :
      "Imagen leída. La ficha fue generada automáticamente.", "sparkle", true);
  } catch (e) { toast(e.message, "warning-circle", true); }
  finally {
    if (st.leyendo === foto) {
      st.leyendo = false;
      ocupado(btn, false);
      etiqueta.textContent = "Volver a leer";
      pintarFotos();
    }
  }
}
const drop = $("drop");
drop.onclick = () => $("archivos").click();
drop.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("archivos").click(); } };
drop.ondragover = e => { e.preventDefault(); drop.classList.add("sobre"); };
drop.ondragleave = () => drop.classList.remove("sobre");
drop.ondrop = e => { e.preventDefault(); drop.classList.remove("sobre"); agregarFotos(e.dataTransfer.files); };
$("archivos").onchange = e => { agregarFotos(e.target.files); e.target.value = ""; };

/* ---------- generar ficha ---------- */
let timer, seq = 0;
function pedirFicha(todo = false) {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    const texto = $("desc").value.trim();
    if (texto.length < 4) { $("detectado").innerHTML = '<span class="hint">Carga una imagen final de Gemini y aquí aparecerán los datos que entendió la IA.</span>'; return; }
    const n = ++seq;
    try {
      const { ficha } = await api("/api/generar", { descripcion: texto });
      if (n !== seq) return;
      if (todo) st.tocado.clear();
      ponerFicha(ficha, true);
      pintarDetectado(ficha);
    } catch (e) { if (n === seq) toast(e.message, "warning-circle"); }
  }, todo ? 0 : 450);
}
function pintarDetectado(f) {
  const d = f.datos || {}, chips = [];
  const c = (k, v) => v && chips.push(`<span class="chip">${k} <b>${esc(v)}</b></span>`);
  c("Prenda", d.prenda !== "Prenda" ? d.prenda : ""); c("Para", d.genero); c("Tallas", (d.tallas || []).join(", "));
  c("Colores", (d.colores || []).join(", ")); c("Tela", d.tela); c("Precio", d.precio ? soles(d.precio) : "");
  c("Por mayor", d.precio_mayor ? soles(d.precio_mayor) + (d.minimo_mayor ? ` desde ${d.minimo_mayor}` : "") : "");
  c("Docena", d.precio_docena ? soles(d.precio_docena) : ""); c("Stock", d.stock); c("Detalles", (d.detalles || []).join(", "));
  (f.faltan || []).forEach(x => chips.push(`<span class="chip falta"><i class="ph ph-warning" aria-hidden="true"></i>Falta ${esc(x)}</span>`));
  $("detectado").innerHTML = chips.length ? chips.join("") : '<span class="hint">La IA no pudo identificar datos todavía. Vuelve a leer la imagen.</span>';
}
function ponerFicha(f, respetarTocados) {
  const set = (id, campo, v) => { if (!(respetarTocados && st.tocado.has(campo))) $(id).value = v ?? ""; };
  set("f-titulo", "titulo", f.titulo); set("f-precio", "precio", f.precio || "");
  set("f-estado", "estado", f.estado); set("f-categoria", "categoria", f.categoria);
  set("f-disp", "disponibilidad", f.disponibilidad); set("f-desc", "descripcion", f.descripcion);
  if (!(respetarTocados && st.tocado.has("etiquetas"))) { st.tags = [...(f.etiquetas || [])]; pintarTags(); }
  const d = f.datos || {}, lista = v => Array.isArray(v) ? v.filter(Boolean).join(", ") : (v || "");
  const desdeDescripcion = String(f.descripcion || "").match(/\bmarca\s+([\w&.-]+)/i)?.[1] || "";
  const poner = (id, valor, vacio = "No identificado") => { $(id).textContent = valor || vacio; };
  poner("ia-titulo", f.titulo, "Pendiente de leer");
  poner("ia-precio", f.precio ? soles(f.precio) : "Pendiente de validar con el mercado", "Pendiente de validar con el mercado");
  poner("ia-estado", f.estado, "Pendiente de leer"); poner("ia-categoria", f.categoria, "Pendiente de leer");
  poner("ia-disponibilidad", f.disponibilidad, "Pendiente de leer");
  poner("ia-marca", d.marca || d.brand || desdeDescripcion, "No identificada");
  poner("ia-talla", lista(d.tallas)); poner("ia-color", lista(d.colores)); poner("ia-detalles", lista(d.detalles));
  poner("ia-descripcion", f.descripcion, "Pendiente de generar");
  const hayFicha = !!(f.titulo || f.descripcion || f.precio || d.prenda);
  $("ficha-ia-vacia").hidden = hayFicha; $("ficha-ia-datos").hidden = !hayFicha;
  vista();
}
$("desc").addEventListener("input", () => pedirFicha());
$("rehacer").onclick = () => { if (!st.fotos.length) { $("drop").focus(); toast("Carga primero la imagen final de Gemini.", "image"); return; } describirFotosConIA(true); };
document.querySelectorAll("[data-ej]").forEach(b => b.onclick = () => { $("desc").value = b.dataset.ej; st.tocado.clear(); pedirFicha(true); });
document.querySelectorAll("[data-campo]").forEach(el => el.addEventListener("input", () => { st.tocado.add(el.dataset.campo); vista(); }));

function vista() {
  $("mp-precio").textContent = soles($("f-precio").value);
  $("mp-titulo").textContent = $("f-titulo").value || "Título de la prenda";
  const ubic = st.opciones?.config?.ubicacion_marketplace || "Lima";
  $("mp-meta").textContent = `${$("f-estado").value || "Nuevo"} · ${ubic}`;
  if (!$("falta").hidden) faltante();
}

/* ---------- etiquetas ---------- */
function pintarTags() {
  const input = $("f-tag");
  $("etiquetas").querySelectorAll(".tag").forEach(t => t.remove());
  st.tags.forEach((t, i) => {
    const s = document.createElement("span"); s.className = "tag";
    s.innerHTML = `${esc(t)}<button type="button" data-t="${i}" aria-label="Quitar etiqueta ${esc(t)}"><i class="ph ph-x" aria-hidden="true"></i></button>`;
    $("etiquetas").insertBefore(s, input);
  });
}
$("f-tag").addEventListener("keydown", e => {
  const v = e.target.value.trim().replace(/,$/, "");
  if ((e.key === "Enter" || e.key === ",") && v) {
    e.preventDefault();
    if (st.tags.length >= 20) { toast("Máximo 20 etiquetas.", "info"); return; }
    if (!st.tags.includes(v.toLowerCase())) st.tags.push(v.toLowerCase());
    e.target.value = ""; st.tocado.add("etiquetas"); pintarTags();
  } else if (e.key === "Backspace" && !e.target.value && st.tags.length) { st.tags.pop(); st.tocado.add("etiquetas"); pintarTags(); }
});
$("etiquetas").addEventListener("click", e => {
  const b = e.target.closest("button[data-t]");
  if (b) { st.tags.splice(+b.dataset.t, 1); st.tocado.add("etiquetas"); pintarTags(); $("f-tag").focus(); }
  else if (e.target === $("etiquetas")) $("f-tag").focus();
});

/* ---------- guardar ---------- */
function fichaActual() {
  const pendiente = $("f-tag").value.trim();
  if (pendiente && !st.tags.includes(pendiente.toLowerCase())) { st.tags.push(pendiente.toLowerCase()); $("f-tag").value = ""; pintarTags(); }
  return { titulo: $("f-titulo").value.trim(), precio: $("f-precio").value, estado: $("f-estado").value,
    categoria: $("f-categoria").value, disponibilidad: $("f-disp").value, descripcion: $("f-desc").value.trim(), etiquetas: st.tags };
}
function faltante(enfocar, cola = false) {
  const f = fichaActual();
  const [msg, el] = !st.editando && !st.fotos.length ? ["Sube al menos una foto.", $("drop")]
    : !f.titulo ? ["La IA todavía no creó la ficha. Carga o vuelve a leer la imagen.", $("drop")]
    : !f.descripcion ? ["La IA todavía no generó la descripción.", $("drop")] : ["", null];
  $("falta").textContent = msg; $("falta").hidden = !msg;
  if (enfocar && el) el.focus();
  return msg;
}
async function guardar(cola) {
  if (st.quitanda) return;
  if (faltante(true, cola)) return;
  const btn = cola ? $("a-cola") : $("a-borrador");
  ocupado(btn, true);
  try {
    await st.subida_pendiente;
    let guardada = null;
    if (st.editando) {
      guardada = (await api(`/api/prendas/${st.editando.id}`, { accion: "ficha", ficha: fichaActual(), fotos_rol: st.fotos_rol })).prenda;
      toast(cola ? "Cambios guardados. Necesita 2 aprobaciones desde celulares distintos." : "Cambios guardados.");
    } else if (st.captura_id) {
      guardada = (await api("/api/prendas/" + st.captura_id, { accion: "ficha", ficha: fichaActual(), fotos_rol: st.fotos_rol })).prenda;
      toast(cola ? "Fotos cargadas y borrador guardado. Apruébalo desde 2 celulares distintos." : "Fotos cargadas y borrador guardado.");
    } else {
      const fd = new FormData();
      st.fotos.forEach(f => fd.append("fotos", f.file));
      fd.append("fotos_rol", JSON.stringify(st.fotos_rol));
      fd.append("descripcion", $("desc").value.trim());
      fd.append("ficha", JSON.stringify(fichaActual()));
      // Sin precio manual siempre se guarda como borrador; el precio se
      // valida en Inventario con anuncios comparables antes de aprobar.
      fd.append("cola", cola && Number(fichaActual().precio) > 0 ? "1" : "0");
      guardada = (await api("/api/prendas", fd)).prenda;
      toast(cola ? "Borrador guardado. Necesita 2 aprobaciones desde celulares distintos antes de publicar." : "Borrador guardado.");
    }
    limpiar();
    if (guardada?.id) {
      location.href = "/publicar?foco=" + encodeURIComponent(guardada.id);
      return;
    }
    await cargar();
  } catch (e) { toast(e.message, "warning-circle", true); }
  finally { ocupado(btn, false); }
}
function limpiar() {
  clearTimeout(timer); seq++;  // descarta una ficha que aún esté generándose
  st.fotos.forEach(f => URL.revokeObjectURL(f.url));
  st.fotos = []; st.tags = []; st.fotos_rol = []; st.tocado.clear(); st.editando = null; st.captura_id = null; st.subiendo = false; st.subida_pendiente = Promise.resolve();
  st.leyendo = false;
  $("rehacer").removeAttribute("aria-busy");
  $("rehacer").querySelector("span").textContent = "Volver a leer";
  $("desc").value = ""; $("desc").disabled = false; $("rehacer").disabled = false;
  ponerFicha({ estado: "Nuevo", categoria: st.opciones?.config?.categoria_unisex, disponibilidad: "En stock" });
  pintarFotos(); pintarDetectado({ datos: { tallas: [], colores: [], detalles: [] }, faltan: [] });
  $("detectado").innerHTML = '<span class="hint">Carga una imagen final de Gemini y aquí aparecerán los datos que entendió la IA.</span>';
  $("a-cancelar").hidden = true; $("a-cola").querySelector("span").textContent = "Guardar borrador para aprobar";
  $("a-borrador").querySelector("span").textContent = "Guardar borrador";
  $("t2-sub").textContent = "Se completa automáticamente a partir de la imagen."; $("falta").hidden = true;
}
$("a-cola").onclick = () => guardar(true);
$("a-borrador").onclick = () => guardar(false);
$("a-cancelar").onclick = limpiar;

if ("serviceWorker" in navigator) window.addEventListener("load", () => navigator.serviceWorker.register("/service-worker.js?v=20261222catalogo1").catch(() => {}));

function editar(p) {
  limpiar();
  st.editando = p;
  $("desc").value = p.descripcion_original || ""; $("desc").disabled = true; $("rehacer").disabled = true;
  ["titulo", "precio", "estado", "categoria", "disponibilidad", "descripcion", "etiquetas"].forEach(c => st.tocado.add(c));
  ponerFicha(p.ficha); pintarFotos();
  $("detectado").innerHTML = '<span class="hint">Ficha generada por IA. Las fotos y la descripción original no cambian.</span>';
  $("a-cancelar").hidden = false; $("a-cola").querySelector("span").textContent = "Guardar borrador para aprobar";
  $("a-borrador").querySelector("span").textContent = "Guardar sin publicar";
  $("t2-sub").textContent = "Editando: " + (p.ficha.titulo || "");
  $("t2").scrollIntoView({ behavior: "smooth", block: "start" });
}

/* ---------- lista ---------- */
const FILTROS = [["todas", "Todas"], ["en_cola", "En cola"], ["borrador", "Borradores"], ["publicado", "Publicadas"], ["error", "Con error"]];
function pintarFiltros() {
  const filtros = $("filtros");
  if (!filtros) return;
  const cuenta = k => k === "todas" ? st.prendas.length : st.prendas.filter(p => p.estado === k || (k === "en_cola" && p.estado === "publicando")).length;
  filtros.innerHTML = FILTROS.map(([k, n]) => `<button type="button" data-f="${k}" aria-pressed="${st.filtro === k}">${n}<span>${cuenta(k)}</span></button>`).join("");
}
const filtrosAntiguos = $("filtros");
if (filtrosAntiguos) filtrosAntiguos.onclick = e => { const b = e.target.closest("[data-f]"); if (b) { st.filtro = b.dataset.f; pintarLista(); } };
const listaAntigua = $("lista");
function pintarLista() {
  if (!listaAntigua) return;
  pintarFiltros();
  const lista = st.prendas.filter(p => st.filtro === "todas" || p.estado === st.filtro || (st.filtro === "en_cola" && p.estado === "publicando"));
  if (!lista.length) {
    listaAntigua.innerHTML = `<li style="display:block"><div class="vacio"><i class="ph ph-t-shirt" aria-hidden="true"></i><b>${st.prendas.length ? "No hay prendas con este estado" : "Aún no hay prendas"}</b><span>${st.prendas.length ? "Prueba con otro filtro." : "Sube fotos, escribe la descripción y agrégala a la cola."}</span></div></li>`;
    return;
  }
  const corriendo = !!st.publicador;
  listaAntigua.innerHTML = lista.map(p => {
    const i = st.prendas.indexOf(p), f = p.ficha;
    const ops = [];
    if (p.estado !== "publicando") {
      ops.push(`<button type="button" class="btn btn-sm" data-op="revisar" data-i="${i}" ${corriendo ? "disabled" : ""} title="Llena el formulario de Facebook sin publicar, para que lo revises"><i class="ph ph-eye" aria-hidden="true"></i>Ver cómo queda</button>`);
      if (p.estado !== "publicado") ops.push(`<button type="button" class="btn btn-sm btn-acc" data-op="publicar" data-i="${i}" ${corriendo ? "disabled" : ""}><i class="ph ph-paper-plane-tilt" aria-hidden="true"></i>Publicar</button>`);
      else ops.push(`<button type="button" class="btn btn-sm" data-op="republicar" data-i="${i}"><i class="ph ph-arrow-counter-clockwise" aria-hidden="true"></i>Volver a la cola</button>`);
      ops.push(`<button type="button" class="btn btn-sm btn-icon" data-op="editar" data-i="${i}" aria-label="Editar ${esc(f.titulo)}"><i class="ph ph-pencil-simple" aria-hidden="true"></i></button>`);
      ops.push(`<button type="button" class="btn btn-sm btn-icon btn-danger" data-op="borrar" data-i="${i}" aria-label="Borrar ${esc(f.titulo)}"><i class="ph ph-trash" aria-hidden="true"></i></button>`);
    }
    const det = p.detalle ? `<div class="det${p.estado === "error" ? "" : " neutro"}">${esc(p.detalle)}</div>` : "";
    return `<li>${p.fotos[0] ? `<img class="mini" src="${esc(p.fotos[0])}" alt="">` : '<span class="mini"></span>'}
      <div style="min-width:0"><div class="t" title="${esc(f.titulo)}">${esc(f.titulo)}</div>
      <div class="m"><b>${soles(f.precio)}</b><span class="badge b-${esc(p.estado)}">${esc(p.estado_texto)}</span><span>${p.fotos.length} foto(s)</span><span>${esc(p.publicado ? "Publicada " + fecha(p.publicado) : fecha(p.creado))}</span></div>${det}</div>
      <div class="ops">${ops.join("")}</div></li>`;
  }).join("");
}
if (listaAntigua) listaAntigua.onclick = async e => {
  const b = e.target.closest("[data-op]"); if (!b) return;
  const p = st.prendas[+b.dataset.i], op = b.dataset.op;
  if (op === "editar") return editar(p);
  if (op === "borrar") {
    if (!confirm(`¿Borrar «${p.ficha.titulo}»? Se mueve a prendas/_borradas y se puede recuperar a mano.`)) return;
    try { await api(`/api/prendas/${p.id}`, undefined, "DELETE"); toast("Prenda borrada."); if (st.editando?.id === p.id) limpiar(); cargar(); } catch (err) { toast(err.message, "warning-circle"); }
    return;
  }
  ocupado(b, true);
  try {
    if (op === "republicar") { await api(`/api/prendas/${p.id}`, { accion: "republicar" }); toast("De vuelta en la cola."); }
    else if (op === "revisar") {
      if (REMOTO) { toast("«Revisar» abre Chrome en tu PC: hazlo sentado frente a ella.", "info", true); return; }
      await api("/api/publicar", { modo: "revisar", ids: [p.id] }); toast("Se abrió el navegador: llena la ficha y NO publica. Revísala y cierra la ventana al terminar.", "eye", true); }
    else if (op === "publicar") {
      const marketplace = $("marketplace-select").value;
      if (marketplace === "facebook" && !st.facebook) { pedirFacebook(); return; }
      if (marketplace === "mercadolibre" && !st.mercado_libre) { toast("Configura MercadoLibre en Ajustes primero.", "storefront", true); return; }
      const mpNombre = marketplace === "facebook" ? "Facebook Marketplace" : "MercadoLibre";
      if (!confirm(`¿Publicar «${p.ficha.titulo}» en ${mpNombre} ahora?`)) return;
      await api("/api/publicar", { marketplace, modo: "ids", ids: [p.id] });
      toast(REMOTO ? `Listo, se lo pasé a tu PC. Se publicará en ${mpNombre} cuando esté prendida.` : `Publicando en ${mpNombre} en otra ventana. No la cierres.`, "paper-plane-tilt", true); }
    cargar();
  } catch (err) { toast(err.message, "warning-circle", true); }
  finally { ocupado(b, false); }
};
const publicarColaAntiguo = $("publicar-cola");
if (publicarColaAntiguo) publicarColaAntiguo.onclick = async () => {
  const marketplace = $("marketplace-select").value;
  const n = st.prendas.filter(p => p.estado === "en_cola").length;
  if (!n) { toast("No hay prendas en la cola.", "info"); return; }
  if (marketplace === "facebook" && !st.facebook) { pedirFacebook(); return; }
  if (marketplace === "mercadolibre" && !st.mercado_libre) { toast("Configura MercadoLibre en Ajustes primero.", "storefront", true); return; }
  const r = st.opciones?.config?.ritmo || {};
  const mpNombre = marketplace === "facebook" ? "Facebook Marketplace" : "MercadoLibre";
  if (!confirm(`Se publicarán ${n} prenda(s) en ${mpNombre}, una cada ${r.pausa_min_minutos ?? 4}–${r.pausa_max_minutos ?? 9} min (máximo ${r.tope_diario ?? 8} por día). ¿Empezar?`)) return;
  ocupado(publicarColaAntiguo, true);
  try {
    await api("/api/publicar", { marketplace, modo: "cola" });
    toast(REMOTO ? `Listo, se lo pasé a tu PC. Publicará la cola en ${mpNombre} cuando esté prendida.` : `Publicando en ${mpNombre} en otra ventana. No la cierres.`, "paper-plane-tilt", true); cargar(); }
  catch (e) { toast(e.message, "warning-circle", true); }
  finally { ocupado(publicarColaAntiguo, false); }
};

function pintarPublicador(pub, hoy) {
  st.publicador = pub;
  const el = $("estado-pub");
  el.classList.toggle("activo", !!pub);
  let txt = "No está publicando";
  if (pub) {
    if (pub.modo === "login") txt = "Iniciando sesión en Facebook";
    else if (pub.modo === "revisar") txt = "Probando en el navegador";
    else if (pub.siguiente) txt = `Pausa · sigue a las ${new Date(pub.siguiente).toLocaleTimeString("es-PE", { hour: "numeric", minute: "2-digit" })} (${pub.hechas}/${pub.total})`;
    else txt = `Publicando ${Math.min((pub.hechas || 0) + 1, pub.total || 1)} de ${pub.total || 1}`;
  }
  if (!pub && window.PC_APAGADA) { txt = "PC apagada"; el.classList.add("activo"); }
  $("estado-txt").textContent = txt;
  const publicarCola = $("publicar-cola");
  if (publicarCola) publicarCola.disabled = !!pub;
  const r = st.opciones?.config?.ritmo || {};
  const ritmo = $("ritmo-txt");
  if (ritmo) ritmo.textContent = `Hoy: ${hoy} de ${r.tope_diario ?? 8} publicadas · una cada ${r.pausa_min_minutos ?? 4}–${r.pausa_max_minutos ?? 9} min, de ${r.hora_desde ?? 8}:00 a ${r.hora_hasta ?? 21}:00.`;
}
let firma = "";
async function cargar() {
  if (!listaAntigua && !new URLSearchParams(location.search).has("editar")) return;
  try {
    const r = await api("/api/inventario");
    const nueva = JSON.stringify([r.prendas.map(p => [p.id, p.estado, p.detalle, p.ficha.titulo, p.ficha.precio]), r.publicador]);
    st.prendas = r.prendas;
    pintarPublicador(r.publicador, r.publicadas_hoy);
    st.facebook = !!r.facebook; $("aviso-facebook").hidden = st.facebook || (r.publicador && r.publicador.modo === "login");
    st.mercado_libre = !!r.mercado_libre;
    if (nueva !== firma) { firma = nueva; pintarLista(); }
    // /cargar?editar=<id> (desde el Inventario): abre esa prenda en la ficha una sola vez
    const pedir = new URLSearchParams(location.search).get("editar");
    if (pedir && !st.editarAbierto) {
      st.editarAbierto = true;
      const p = st.prendas.find(x => x.id === pedir);
      if (p) editar(p); else toast("No encontré esa prenda: puede que ya se haya borrado.", "warning");
      history.replaceState(null, "", "/cargar");
    }
  } catch (e) {
    firma = "";
    if (listaAntigua) listaAntigua.innerHTML = `<li><p class="error-txt">No se pudo leer las prendas: ${esc(e.message)}</p><button type="button" class="btn btn-sm" onclick="cargar()">Reintentar</button></li>`;
    else toast("No se pudo abrir la prenda: " + e.message, "warning-circle", true);
  }
}

/* ---------- ajustes ---------- */
const DATOS_VENDEDOR = ["whatsapp", "zona", "tiktok"];
function pintarVendedor() {
  for (const k of DATOS_VENDEDOR) $("aj-" + k).value = st.opciones?.config?.vendedor?.[k] || "";
}
async function abrirAjustes() {
  if (!$("ajustes").open) {
    pintarVendedor();
    $("ajustes").showModal();
  }
  if (st.cargandoMonitor) return;
  st.cargandoMonitor = true;
  st.errorMonitor = "";
  pintarConexion();
  try {
    await configuracionInicial;
    st.opciones = await api("/api/opciones");
    pintarVendedor();
  } catch (e) {
    st.errorMonitor = "No se pudo consultar el Monitor. Puedes seguir cargando prendas.";
  } finally {
    st.cargandoMonitor = false;
    pintarMonitor();
  }
}
let cuentaMonitorEditada = false;
function pintarConexion() {
  const id = $("aj-monitor-cuenta").value;
  const estado = st.opciones?.monitor_estado;
  const monitor = st.opciones?.config?.monitor;
  const cuentas = st.opciones?.monitor_cuentas || [];
  const cuenta = cuentas.find(c => String(c.id) === id);
  let mensaje = "Esta cuenta no tiene una sesión disponible.";
  if (st.cargandoMonitor) mensaje = "Consultando cuentas del Monitor…";
  else if (st.errorMonitor) mensaje = st.errorMonitor;
  else if (!id) mensaje = estado?.automatica && monitor?.activo && !monitor.cuenta
    ? estado.texto
    : "Se elegirá una cuenta que funcione y tenga permiso de publicar.";
  else if (estado?.cuenta === id) mensaje = estado.texto;
  else if (cuenta) mensaje = "Sesión reportada como activa. Se volverá a validar antes de publicar.";
  $("aj-monitor-estado").textContent = mensaje;
  $("aj-monitor-cuenta").disabled = !!st.cargandoMonitor || !!st.errorMonitor;
  for (const k of DATOS_VENDEDOR) $("aj-" + k).disabled = !!st.cargandoMonitor || !!st.errorMonitor;
  $("aj-guardar").disabled = !!st.cargandoMonitor || !!st.errorMonitor || !st.opciones;
}
function pintarMonitor() {
  const cuentas = st.opciones?.monitor_cuentas || [];
  const sel = $("aj-monitor-cuenta");
  const configurada = st.opciones?.config?.monitor?.cuenta || "";
  sel.replaceChildren(new Option("Automática (la que funcione)", ""));
  for (const cuenta of cuentas) sel.add(new Option(cuenta.nombre || cuenta.id, cuenta.id));
  if (configurada && !cuentas.some(c => String(c.id) === configurada)) {
    const nombre = st.opciones?.monitor_estado?.nombre || configurada;
    sel.add(new Option(`${nombre} (no disponible)`, configurada));
  }
  sel.value = configurada;
  cuentaMonitorEditada = false;
  pintarConexion();
}
document.querySelectorAll("[data-ajustes]").forEach(b => b.onclick = abrirAjustes);
$("abrir-ajustes").onclick = abrirAjustes;
$("aj-cerrar").onclick = () => $("ajustes").close();
$("aj-monitor-cuenta").addEventListener("change", () => {
  cuentaMonitorEditada = true;
  pintarConexion();
});
$("aj-form").addEventListener("submit", async e => {
  e.preventDefault();
  if (st.cargandoMonitor || st.errorMonitor || !st.opciones) return;
  const activarAutomatica = !$("aj-monitor-cuenta").value && !st.opciones.config?.monitor?.activo;
  const vendedor = st.opciones.config?.vendedor || {};
  const datos = Object.fromEntries(DATOS_VENDEDOR.map(k => [k, $("aj-" + k).value.trim()]));
  const cambioVendedor = DATOS_VENDEDOR.some(k => datos[k] !== (vendedor[k] || ""));
  if (!cuentaMonitorEditada && !activarAutomatica && !cambioVendedor) {
    $("ajustes").close();
    return;
  }
  $("aj-error").textContent = "";
  ocupado($("aj-guardar"), true);
  try {
    const cambios = {};
    if (cuentaMonitorEditada || activarAutomatica) {
      cambios.monitor_activo = true;
      cambios.monitor_cuenta = $("aj-monitor-cuenta").value;
    }
    if (cambioVendedor) cambios.vendedor = { ...vendedor, ...datos };
    const r_ia = await api("/api/config", cambios);
    st.opciones.config = r_ia.config; $("ajustes").close(); toast("Ajustes guardados."); avisoVendedor();
    cargar();
  } catch (err) { $("aj-error").textContent = err.message; }
  finally { ocupado($("aj-guardar"), false); }
});
function pedirFacebook() {
  toast("Primero conecta tu Facebook (solo la primera vez).", "facebook-logo");
  $("aviso-facebook").hidden = false; $("aviso-facebook").scrollIntoView({ behavior: "smooth", block: "center" });
  $("conectar-fb").focus({ preventScroll: true });
}
$('conectar-fb').onclick = abrirAjustes;
if (REMOTO) {
  $("abrir-monitor").hidden = true;
  $("monitor-en-pc").hidden = false;
}
function avisoVendedor() { const v = st.opciones?.config?.vendedor || {}; $("aviso-vendedor").hidden = !!(v.whatsapp && v.zona); }

/* ---------- inicio ---------- */
limpiar();
configuracionInicial = api("/api/opciones?inicio=1").then(opciones => {
  st.opciones ||= opciones;
  if (!$("f-categoria").value) $("f-categoria").value = opciones.config?.categoria_unisex || "";
  if (!opciones.config?.monitor?.activo) $("aviso-facebook").hidden = false;
  avisoVendedor();
  vista();
}).catch(e => toast("No se pudieron leer las opciones iniciales: " + e.message, "warning-circle", true));
cargar();
if (listaAntigua) setInterval(() => { if (!document.hidden) cargar(); }, 5000);
