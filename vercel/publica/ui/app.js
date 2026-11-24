"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MAX_FOTOS = 10, MAX_MB = 15;
const st = { fotos: [], fotos_rol: [], tags: [], tocado: new Set(), editando: null, opciones: null, prendas: [], filtro: "todas", publicador: null };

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

/* ---------- tema ---------- */
function aplicarTema(t) {
  if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  const oscuro = t ? t === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  $("tema").querySelector("i").className = "ph ph-" + (oscuro ? "sun" : "moon");
}
try { aplicarTema(localStorage.getItem("am-tema")); } catch { aplicarTema(null); }
$("tema").onclick = () => {
  const oscuro = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  const nuevo = oscuro ? "light" : "dark"; aplicarTema(nuevo);
  try { localStorage.setItem("am-tema", nuevo); } catch {}
};

/* ---------- fotos ---------- */
// Rol de cada foto: la primera siempre es la portada; las demás pueden marcarse
// como etiqueta (marca), acabado (detalle) o panorámica (prenda completa).
const ROLES = [["", "Normal"], ["etiqueta", "Etiqueta"], ["acabado", "Detalle"], ["panoramica", "De lejos"]];
function alinearRoles() {
  st.fotos_rol = st.fotos.map((_, i) => i === 0 ? "portada" : (ROLES.some(([k]) => k === st.fotos_rol[i]) ? st.fotos_rol[i] : ""));
}
function agregarFotos(lista) {
  const validas = [...lista].filter(f => /^image\/(png|jpeg)$/.test(f.type));
  if (validas.length < lista.length) toast("Solo fotos JPG o PNG.", "warning");
  const ok = validas.filter(f => f.size <= MAX_MB * 1048576);
  if (ok.length < validas.length) toast(`Algunas fotos pasan de ${MAX_MB} MB y no se agregaron.`, "warning");
  const libres = MAX_FOTOS - st.fotos.length;
  if (ok.length > libres) toast(`Marketplace acepta ${MAX_FOTOS} fotos: se agregaron ${Math.max(0, libres)}.`, "warning");
  ok.slice(0, Math.max(0, libres)).forEach(f => st.fotos.push({ file: f, url: URL.createObjectURL(f) }));
  pintarFotos();
}
function pintarFotos() {
  const editando = st.editando;
  const fotos = editando ? editando.fotos.map(u => ({ url: u })) : st.fotos;
  if (!editando) alinearRoles();
  const selRol = i => `<select class="rol-sel" data-rol="${i}" aria-label="Qué muestra la foto ${i + 1}">${ROLES.map(([k, n]) => `<option value="${k}"${st.fotos_rol[i] === k ? " selected" : ""}>${n}</option>`).join("")}</select>`;
  $("fotos").innerHTML = fotos.map((f, i) => `<div class="foto"><img src="${esc(f.url)}" alt="Foto ${i + 1}">${i === 0 ? '<span class="portada">Portada</span>' : (editando ? "" : selRol(i))}${editando ? "" : `<button type="button" class="quitar" data-i="${i}" aria-label="Quitar foto ${i + 1}"><i class="ph ph-x" aria-hidden="true"></i></button>`}</div>`).join("");
  $("n-fotos").textContent = `${fotos.length} de ${MAX_FOTOS}`;
  $("drop").hidden = !!editando;
  $("describir").hidden = !!editando || !fotos.length; $("ia-ayuda").hidden = $("describir").hidden;
  $("mp-img").innerHTML = fotos[0] ? `<img src="${esc(fotos[0].url)}" alt="">` : '<i class="ph ph-image" aria-hidden="true"></i>';
}
$("fotos").addEventListener("click", e => {
  const b = e.target.closest("button[data-i]"); if (!b) return;
  const i = +b.dataset.i;
  const [f] = st.fotos.splice(i, 1); st.fotos_rol.splice(i, 1); URL.revokeObjectURL(f.url); pintarFotos();
  ($("fotos").querySelector("button") || $("drop")).focus();
});
$("fotos").addEventListener("change", e => {
  const s = e.target.closest("select[data-rol]"); if (s) st.fotos_rol[+s.dataset.rol] = s.value;
});
$("describir").onclick = async () => {
  if (!st.opciones?.ia) {
    toast(st.opciones?.ia_motor === "claude" ? "Primero pega tu clave de Claude en Ajustes." : "No encuentro Hermes en esta PC. Revisa Ajustes.", "sparkle");
    abrirAjustes(); setTimeout(() => $(st.opciones?.ia_motor === "claude" ? "aj-clave" : "aj-motor").focus(), 50); return;
  }
  const btn = $("describir"); ocupado(btn, true);
  btn.querySelector("span").textContent = st.opciones.ia_motor === "hermes" ? "Hermes está mirando las fotos (≈1 min)…" : "Mirando las fotos…";
  try {
    const fd = new FormData(); st.fotos.slice(0, 4).forEach(f => fd.append("fotos", f.file));
    const { texto } = await api("/api/describir", fd);
    const antes = $("desc").value.trim();
    $("desc").value = antes ? `${texto}. ${antes}` : texto;
    pedirFicha();
    $("desc").focus(); $("desc").setSelectionRange($("desc").value.length, $("desc").value.length);
    toast(/\d/.test(antes) ? "Listo. Revisa la descripción." : "Listo. Ahora escribe el precio al final (ej. «a 35 soles»).", "sparkle", true);
  } catch (e) { toast(e.message, "warning-circle", true); }
  finally { ocupado(btn, false); btn.querySelector("span").textContent = "Describir con IA"; }
};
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
    if (texto.length < 4) { $("detectado").innerHTML = '<span class="hint">Escribe la descripción y aquí verás la prenda, tallas, colores y precio.</span>'; return; }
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
  const d = f.datos, chips = [];
  const c = (k, v) => v && chips.push(`<span class="chip">${k} <b>${esc(v)}</b></span>`);
  c("Prenda", d.prenda !== "Prenda" ? d.prenda : ""); c("Para", d.genero); c("Tallas", d.tallas.join(", "));
  c("Colores", d.colores.join(", ")); c("Tela", d.tela); c("Precio", d.precio ? soles(d.precio) : "");
  c("Por mayor", d.precio_mayor ? soles(d.precio_mayor) + (d.minimo_mayor ? ` desde ${d.minimo_mayor}` : "") : "");
  c("Docena", d.precio_docena ? soles(d.precio_docena) : ""); c("Stock", d.stock); c("Detalles", d.detalles.join(", "));
  f.faltan.forEach(x => chips.push(`<span class="chip falta"><i class="ph ph-warning" aria-hidden="true"></i>Falta ${esc(x)}</span>`));
  $("detectado").innerHTML = chips.join("");
}
function ponerFicha(f, respetarTocados) {
  const set = (id, campo, v) => { if (!(respetarTocados && st.tocado.has(campo))) $(id).value = v ?? ""; };
  set("f-titulo", "titulo", f.titulo); set("f-precio", "precio", f.precio || "");
  set("f-estado", "estado", f.estado); set("f-categoria", "categoria", f.categoria);
  set("f-disp", "disponibilidad", f.disponibilidad); set("f-desc", "descripcion", f.descripcion);
  if (!(respetarTocados && st.tocado.has("etiquetas"))) { st.tags = [...(f.etiquetas || [])]; pintarTags(); }
  vista();
}
$("desc").addEventListener("input", () => pedirFicha());
$("rehacer").onclick = () => { if (!$("desc").value.trim()) { $("desc").focus(); return; } pedirFicha(true); };
document.querySelectorAll("[data-ej]").forEach(b => b.onclick = () => { $("desc").value = b.dataset.ej; st.tocado.clear(); pedirFicha(true); });
document.querySelectorAll("[data-campo]").forEach(el => el.addEventListener("input", () => { st.tocado.add(el.dataset.campo); vista(); }));

function vista() {
  $("mp-precio").textContent = soles($("f-precio").value);
  $("mp-titulo").textContent = $("f-titulo").value || "Título de la prenda";
  const ubic = st.opciones?.config?.ubicacion_marketplace || "Lima";
  $("mp-meta").textContent = `${$("f-estado").value || "Nuevo"} · ${ubic}`;
  $("c-titulo").textContent = `${$("f-titulo").value.length}/100`;
  $("c-desc").textContent = `${$("f-desc").value.length}/5000`;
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
function faltante(enfocar) {
  const f = fichaActual();
  const [msg, el] = !st.editando && !st.fotos.length ? ["Sube al menos una foto.", $("drop")]
    : !f.titulo ? ["Falta el título.", $("f-titulo")]
    : !(+f.precio > 0) ? ["Falta el precio.", $("f-precio")]
    : !f.descripcion ? ["Falta la descripción.", $("f-desc")] : ["", null];
  $("falta").textContent = msg; $("falta").hidden = !msg;
  if (enfocar && el) el.focus();
  return msg;
}
async function guardar(cola) {
  if (faltante(true)) return;
  const btn = cola ? $("a-cola") : $("a-borrador");
  ocupado(btn, true);
  try {
    if (st.editando) {
      await api(`/api/prendas/${st.editando.id}`, { accion: "ficha", ficha: fichaActual() });
      if (cola && st.editando.estado !== "en_cola") await api(`/api/prendas/${st.editando.id}`, { accion: "cola" });
      toast(cola ? "Cambios guardados y en la cola." : "Cambios guardados.");
    } else {
      const fd = new FormData();
      st.fotos.forEach(f => fd.append("fotos", f.file));
      fd.append("fotos_rol", JSON.stringify(st.fotos_rol));
      fd.append("descripcion", $("desc").value.trim());
      fd.append("ficha", JSON.stringify(fichaActual()));
      fd.append("cola", cola ? "1" : "0");
      await api("/api/prendas", fd);
      toast(cola ? "Prenda en la cola. Aún NO está en Facebook: pulsa «Publicar la cola» cuando quieras." : "Borrador guardado.");
    }
    limpiar(); await cargar();
    $("t3").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { toast(e.message, "warning-circle", true); }
  finally { ocupado(btn, false); }
}
function limpiar() {
  clearTimeout(timer); seq++;  // descarta una ficha que aún esté generándose
  st.fotos.forEach(f => URL.revokeObjectURL(f.url));
  st.fotos = []; st.tags = []; st.fotos_rol = []; st.tocado.clear(); st.editando = null;
  $("desc").value = ""; $("desc").disabled = false; $("rehacer").disabled = false;
  ponerFicha({ estado: "Nuevo", categoria: st.opciones?.config?.categoria_unisex, disponibilidad: "En stock" });
  pintarFotos(); pintarDetectado({ datos: { tallas: [], colores: [], detalles: [] }, faltan: [] });
  $("detectado").innerHTML = '<span class="hint">Escribe la descripción y aquí verás la prenda, tallas, colores y precio.</span>';
  $("a-cancelar").hidden = true; $("a-cola").querySelector("span").textContent = "Agregar a la cola";
  $("a-borrador").querySelector("span").textContent = "Guardar borrador";
  $("t2-sub").textContent = "Se arma sola. Puedes cambiar cualquier campo."; $("falta").hidden = true;
}
$("a-cola").onclick = () => guardar(true);
$("a-borrador").onclick = () => guardar(false);
$("a-cancelar").onclick = limpiar;

function editar(p) {
  limpiar();
  st.editando = p;
  $("desc").value = p.descripcion_original || ""; $("desc").disabled = true; $("rehacer").disabled = true;
  ["titulo", "precio", "estado", "categoria", "disponibilidad", "descripcion", "etiquetas"].forEach(c => st.tocado.add(c));
  ponerFicha(p.ficha); pintarFotos();
  $("detectado").innerHTML = '<span class="hint">Editando una prenda guardada: las fotos y la descripción original no cambian.</span>';
  $("a-cancelar").hidden = false; $("a-cola").querySelector("span").textContent = p.estado === "en_cola" ? "Guardar cambios" : "Guardar y poner en cola";
  $("a-borrador").querySelector("span").textContent = "Guardar sin publicar";
  $("t2-sub").textContent = "Editando: " + (p.ficha.titulo || "");
  $("t2").scrollIntoView({ behavior: "smooth", block: "start" }); $("f-titulo").focus({ preventScroll: true });
}

/* ---------- lista ---------- */
const FILTROS = [["todas", "Todas"], ["en_cola", "En cola"], ["borrador", "Borradores"], ["publicado", "Publicadas"], ["error", "Con error"]];
function pintarFiltros() {
  const cuenta = k => k === "todas" ? st.prendas.length : st.prendas.filter(p => p.estado === k || (k === "en_cola" && p.estado === "publicando")).length;
  $("filtros").innerHTML = FILTROS.map(([k, n]) => `<button type="button" data-f="${k}" aria-pressed="${st.filtro === k}">${n}<span>${cuenta(k)}</span></button>`).join("");
}
$("filtros").onclick = e => { const b = e.target.closest("[data-f]"); if (b) { st.filtro = b.dataset.f; pintarLista(); } };
function pintarLista() {
  pintarFiltros();
  const lista = st.prendas.filter(p => st.filtro === "todas" || p.estado === st.filtro || (st.filtro === "en_cola" && p.estado === "publicando"));
  if (!lista.length) {
    $("lista").innerHTML = `<li style="display:block"><div class="vacio"><i class="ph ph-t-shirt" aria-hidden="true"></i><b>${st.prendas.length ? "No hay prendas con este estado" : "Aún no hay prendas"}</b><span>${st.prendas.length ? "Prueba con otro filtro." : "Sube fotos, escribe la descripción y agrégala a la cola."}</span></div></li>`;
    return;
  }
  const corriendo = !!st.publicador;
  $("lista").innerHTML = lista.map(p => {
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
$("lista").onclick = async e => {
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
      if (!st.facebook) { pedirFacebook(); return; }
      if (!confirm(`¿Publicar «${p.ficha.titulo}» en Marketplace ahora?`)) return;
      await api("/api/publicar", { modo: "ids", ids: [p.id] });
      toast(REMOTO ? "Listo, se lo pasé a tu PC. Se publicará cuando esté prendida." : "Publicando en otra ventana. No la cierres.", "paper-plane-tilt", true); }
    cargar();
  } catch (err) { toast(err.message, "warning-circle", true); }
  finally { ocupado(b, false); }
};
$("publicar-cola").onclick = async () => {
  const n = st.prendas.filter(p => p.estado === "en_cola").length;
  if (!n) { toast("No hay prendas en la cola.", "info"); return; }
  if (!st.facebook) { pedirFacebook(); return; }
  const r = st.opciones?.config?.ritmo || {};
  if (!confirm(`Se publicarán ${n} prenda(s) en Marketplace, una cada ${r.pausa_min_minutos ?? 4}–${r.pausa_max_minutos ?? 9} min (máximo ${r.tope_diario ?? 8} por día). ¿Empezar?`)) return;
  ocupado($("publicar-cola"), true);
  try {
    await api("/api/publicar", { modo: "cola" });
    toast(REMOTO ? "Listo, se lo pasé a tu PC. Publicará la cola cuando esté prendida." : "Publicando en otra ventana. No la cierres.", "paper-plane-tilt", true); cargar(); }
  catch (e) { toast(e.message, "warning-circle", true); }
  finally { ocupado($("publicar-cola"), false); }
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
  $("publicar-cola").disabled = !!pub;
  const r = st.opciones?.config?.ritmo || {};
  $("ritmo-txt").textContent = `Hoy: ${hoy} de ${r.tope_diario ?? 8} publicadas · una cada ${r.pausa_min_minutos ?? 4}–${r.pausa_max_minutos ?? 9} min, de ${r.hora_desde ?? 8}:00 a ${r.hora_hasta ?? 21}:00.`;
}
let firma = "";
async function cargar() {
  try {
    const r = await api("/api/prendas");
    const nueva = JSON.stringify([r.prendas.map(p => [p.id, p.estado, p.detalle, p.ficha.titulo, p.ficha.precio]), r.publicador]);
    st.prendas = r.prendas;
    pintarPublicador(r.publicador, r.publicadas_hoy);
    st.facebook = !!r.facebook; $("aviso-facebook").hidden = st.facebook || (r.publicador && r.publicador.modo === "login");
    if (nueva !== firma) { firma = nueva; pintarLista(); }
    // /?editar=<id> (desde el Inventario): abre esa prenda en la ficha una sola vez
    const pedir = new URLSearchParams(location.search).get("editar");
    if (pedir && !st.editarAbierto) {
      st.editarAbierto = true;
      const p = st.prendas.find(x => x.id === pedir);
      if (p) editar(p); else toast("No encontré esa prenda: puede que ya se haya borrado.", "warning");
      history.replaceState(null, "", "/");
    }
  } catch (e) { firma = ""; $("lista").innerHTML = `<li style="display:block"><p class="error-txt">No se pudo leer las prendas: ${esc(e.message)}</p><button type="button" class="btn btn-sm" onclick="cargar()"><i class="ph ph-arrow-clockwise" aria-hidden="true"></i>Reintentar</button></li>`; }
}

/* ---------- ajustes ---------- */
function abrirAjustes() {
  const c = st.opciones.config, v = c.vendedor || {};
  $("aj-nombre").value = v.nombre || ""; $("aj-wa").value = v.whatsapp || ""; $("aj-zona").value = v.zona || "";
  $("aj-horario").value = v.horario || ""; $("aj-ubic").value = c.ubicacion_marketplace || "";
  $("aj-unisex").value = c.categoria_unisex || st.opciones.categorias[0]; $("aj-tope").value = c.ritmo?.tope_diario ?? 8;
  $("aj-incluir-wa").checked = c.incluir_whatsapp !== false; $("aj-delivery").checked = !!c.delivery; $("aj-pie").value = c.pie || "";
  $("aj-clave").value = ""; $("aj-motor").value = st.opciones.ia_motor || "hermes"; pintarClave();
  $("ajustes").showModal();
}
document.querySelectorAll("[data-ajustes]").forEach(b => b.onclick = abrirAjustes);
$("abrir-ajustes").onclick = abrirAjustes;
$("aj-cerrar").onclick = () => $("ajustes").close();
$("aj-form").addEventListener("submit", async e => {
  e.preventDefault();
  ocupado($("aj-guardar"), true);
  try {
    const r_ia = await api("/api/config", {
      vendedor: { nombre: $("aj-nombre").value, whatsapp: $("aj-wa").value, zona: $("aj-zona").value, horario: $("aj-horario").value },
      ubicacion_marketplace: $("aj-ubic").value, categoria_unisex: $("aj-unisex").value, tope_diario: $("aj-tope").value,
      incluir_whatsapp: $("aj-incluir-wa").checked, delivery: $("aj-delivery").checked, pie: $("aj-pie").value,
      clave_ia: $("aj-clave").value.trim(), ia_motor: $("aj-motor").value,
    });
    st.opciones.ia = !!r_ia.ia; st.opciones.ia_motor = r_ia.ia_motor; $("aj-clave").value = ""; pintarClave();
    st.opciones.config = r_ia.config; avisoVendedor(); $("ajustes").close(); toast("Ajustes guardados.");
    if ($("desc").value.trim() && !st.editando) { st.tocado.delete("descripcion"); pedirFicha(); }
    cargar();
  } catch (err) { toast(err.message, "warning-circle"); }
  finally { ocupado($("aj-guardar"), false); }
});
function pedirFacebook() {
  toast("Primero conecta tu Facebook (solo la primera vez).", "facebook-logo");
  $("aviso-facebook").hidden = false; $("aviso-facebook").scrollIntoView({ behavior: "smooth", block: "center" });
  $("conectar-fb").focus({ preventScroll: true });
}
$("conectar-fb").onclick = () => $("login").click();
$("login").onclick = async () => {
  if (REMOTO) { toast("Conectar Facebook se hace sentado frente a tu PC (abre Chrome allá).", "info", true); return; }
  ocupado($("login"), true);
  try { await api("/api/publicar", { modo: "login" }); toast("Se abrió el navegador. Inicia sesión en Facebook y luego cierra esa ventana.", "facebook-logo", true); $("ajustes").close(); cargar(); }
  catch (e) { toast(e.message, "warning-circle", true); }
  finally { ocupado($("login"), false); }
};
function pintarClave() {
  const claude = $("aj-motor").value === "claude";
  $("aj-clave-campo").hidden = !claude;
  if (claude) $("aj-clave-estado").textContent = st.opciones?.ia && st.opciones.ia_motor === "claude" ? "guardada ✓" : "si ya la guardaste, déjala vacía";
  $("aj-motor-ayuda").textContent = claude ? "Necesita tu clave de Anthropic (cuesta unos US$ 0.03–0.05 por prenda)."
    : (st.opciones?.hermes ? "Hermes usa su modelo gratis instalado en esta PC." : "⚠ No encuentro Hermes en esta PC.");
}
$("aj-motor").onchange = pintarClave;
function avisoVendedor() { const v = st.opciones.config.vendedor || {}; $("aviso-vendedor").hidden = !!(v.whatsapp && v.zona); }

/* ---------- inicio ---------- */
(async function () {
  try {
    st.opciones = await api("/api/opciones");
    const opt = l => l.map(x => `<option>${esc(x)}</option>`).join("");
    $("f-estado").innerHTML = opt(st.opciones.estados);
    $("f-categoria").innerHTML = opt(st.opciones.categorias);
    $("aj-unisex").innerHTML = opt(st.opciones.categorias);
    avisoVendedor(); limpiar();
  } catch (e) { toast("No se pudo conectar con el servidor: " + e.message, "warning-circle", true); }
  cargar();
  setInterval(() => { if (!document.hidden) cargar(); }, 5000);
})();
