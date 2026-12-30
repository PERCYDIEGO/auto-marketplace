"use strict";

const $ = id => document.getElementById("vd-" + id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const normalizar = s => String(s ?? "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
const soles = p => "S/\u00a0" + Number(p.precio).toLocaleString("es-PE");
const titulo = p => p.titulo || "Prenda";
const tallas = p => (p.talla || "").split(",").map(t => t.trim()).filter(Boolean);
const hash = id => "#" + encodeURIComponent(id);
const faltan = p => Math.max(0, (p.aprobaciones || 0) - 1);
const ordenar = new Intl.Collator("es-PE", { numeric: true, sensitivity: "base" }).compare;
const st = { prendas: [], vendidas: [], cargado: false, firma: "", ficha: null, foto: 0, ventas: new Set() };
const cliente = $("clienta");

function idActual() {
  try { return decodeURIComponent(location.hash.slice(1)); } catch { return ""; }
}

function foto(p, indice = 0, diferida = false) {
  const src = p.fotos?.[indice];
  const valida = typeof src === "string" && src.startsWith("/foto/");
  return `<div class="vd-foto"><span class="vd-sin-foto"${valida ? " hidden" : ""}>Foto no disponible</span>
    ${valida ? `<img src="${esc(src)}" alt="${esc(titulo(p))}"${diferida ? ' loading="lazy"' : ""}>` : ""}</div>`;
}

document.addEventListener("error", e => {
  const marco = e.target.closest?.(".vd-foto");
  if (!marco || e.target.tagName !== "IMG") return;
  e.target.hidden = true;
  marco.querySelector(".vd-sin-foto").hidden = false;
}, true);

function rangoTalla(talla) {
  const t = normalizar(talla);
  const letras = ["xxs", "xs", "s", "m", "l", "xl", "xxl", "xxxl"];
  const indice = letras.indexOf(t);
  if (indice >= 0) return indice;
  const grande = /^(x{2,}|\d+x)l?$/.exec(t);
  if (grande) return 4 + (parseInt(t, 10) || grande[1].length);
  if (/^\d+$/.test(t)) return 100 + Number(t);
  return t === "unica" ? 300 : 250;
}

function opciones(id, valores, rotulo) {
  const campo = $(id);
  const valor = campo.value;
  const contenido = `<option value="">${rotulo}</option>` +
    [...new Set(valores.filter(Boolean))].map(t => `<option value="${esc(t)}">${esc(t)}</option>`).join("");
  if (campo.innerHTML === contenido) return;
  campo.innerHTML = contenido;
  if ([...campo.options].some(o => o.value === valor)) campo.value = valor;
}

function filtradas() {
  const q = normalizar($("buscar").value).trim().split(/\s+/).filter(Boolean);
  const tipo = $("tipo").value, talla = $("talla").value;
  return st.prendas.filter(p => (!tipo || p.tipo === tipo) && (!talla || tallas(p).includes(talla))
    && q.every(palabra => normalizar([p.titulo, p.codigo, p.talla].join(" ")).includes(palabra)));
}

function pintarLista() {
  const lista = filtradas();
  const cantidad = `${lista.length} ${lista.length === 1 ? "prenda" : "prendas"}`;
  if ($("cantidad").textContent !== cantidad) $("cantidad").textContent = cantidad;
  $("limpiar").hidden = !$("buscar").value && !$("tipo").value && !$("talla").value;
  $("pdf").hidden = !st.cargado || !lista.length;
  $("vacio").hidden = !st.cargado || !!lista.length;
  $("vacio").textContent = st.prendas.length
    ? "No encontramos prendas con esos filtros."
    : "Aún no hay prendas aprobadas. Cuando se apruebe una, aparece aquí.";
  const contenido = lista.map(p => `<a class="vd-tarjeta" href="${esc(hash(p.id))}" data-vd-id="${esc(p.id)}">
    ${foto(p, 0, true)}<div class="vd-tarjeta-datos"><strong>${esc(soles(p))}</strong><span class="vd-titulo">${esc(titulo(p))}</span>
    ${p.talla ? `<small>Talla ${esc(p.talla)}</small>` : ""}</div></a>`).join("");
  if (contenido === st.grid) return;
  const foco = document.activeElement?.dataset.vdId;
  st.grid = contenido;
  const fotos = new Map([...$("cuadricula").querySelectorAll("img")].filter(i => i.complete && i.naturalWidth).map(i => [i.getAttribute("src"), i]));
  $("cuadricula").innerHTML = contenido;
  // Las fotos ya vistas se reutilizan: al filtrar no vuelven a quedar en gris.
  for (const img of $("cuadricula").querySelectorAll("img")) { const lista = fotos.get(img.getAttribute("src")); if (lista) img.replaceWith(lista); }
  if (foco) enfocarLista(foco);
}

function hayFiltros() {
  return Boolean($("buscar").value.trim() || $("tipo").value || $("talla").value);
}

async function descargarCatalogo() {
  const boton = $("pdf");
  const lista = filtradas();
  if (boton.disabled || !st.cargado || !lista.length) return;
  const texto = boton.querySelector("span");
  const ruta = "/api/catalogo.pdf";
  const consulta = hayFiltros() ? "?" + new URLSearchParams({ ids: lista.map(p => p.id).join(",") }) : "";
  const error = "No se pudo generar el catálogo. Inténtalo de nuevo.";
  boton.disabled = true;
  boton.setAttribute("aria-busy", "true");
  texto.textContent = "Generando…";
  try {
    const resp = await fetch(ruta + consulta, { cache: "no-store" });
    if (!resp.ok) {
      const datos = await resp.json().catch(() => null);
      toast(datos?.error || error);
      return;
    }
    const archivo = await resp.blob();
    const nombre = /filename="?([a-z0-9-]+\.pdf)"?/i.exec(resp.headers.get("Content-Disposition") || "");
    const url = URL.createObjectURL(archivo);
    const enlace = document.createElement("a");
    enlace.href = url;
    enlace.download = nombre?.[1] || "catalogo.pdf";
    document.body.append(enlace);
    try {
      enlace.click();
    } finally {
      enlace.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    const omitidas = Number(resp.headers.get("X-Omitidas"));
    toast(omitidas > 1 ? `Catálogo listo. ${omitidas} prendas sin foto adecuada no se incluyeron.`
      : omitidas === 1 ? "Catálogo listo. 1 prenda sin foto adecuada no se incluyó." : "Catálogo listo");
  } catch {
    toast(error);
  } finally {
    texto.textContent = "Catálogo PDF";
    boton.removeAttribute("aria-busy");
    boton.disabled = false;
  }
}

function pintarCatalogo() {
  opciones("tipo", st.prendas.map(p => p.tipo).sort(ordenar), "Todos los tipos");
  opciones("talla", st.prendas.flatMap(tallas).sort((a, b) => rangoTalla(a) - rangoTalla(b) || ordenar(a, b)), "Todas las tallas");
  $("filtros").hidden = false;
  pintarLista();
  const vendidas = st.vendidas.map(p => `<li class="vd-vendida">${foto(p, 0, true)}<div><strong>${esc(titulo(p))}</strong><p>${esc(soles(p))}</p></div>
    <button class="btn" type="button" data-vd-deshacer="${esc(p.id)}">Deshacer</button></li>`).join("");
  if (st.firmaVendidas !== vendidas) {
    st.firmaVendidas = vendidas;
    $("vendidas-lista").innerHTML = vendidas;
    $("vendidas-titulo").textContent = `Vendidas hoy (${st.vendidas.length})`;
  }
  $("vendidas").hidden = !st.vendidas.length;
}

async function api(ruta, accion) {
  const resp = await fetch(ruta, accion
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ accion }) }
    : { cache: "no-store" });
  if (resp.status === 401) { location.replace("/entrar?vencio=1"); return new Promise(() => {}); }
  const datos = await resp.json();
  if (!resp.ok || !datos.ok) throw new Error(datos.error || "No se pudo completar la acción.");
  return datos;
}

function aviso(mensaje) {
  $("error").textContent = mensaje;
  $("aviso").hidden = !mensaje;
}

async function cargar() {
  if (st.cargando || st.ventas.size) { st.recargar = true; return; }
  st.cargando = true;
  const revision = st.revision;
  $("reintentar").disabled = true;
  try {
    const datos = await api("/api/catalogo");
    if (revision !== st.revision || st.ventas.size) return;
    const firma = JSON.stringify(datos);
    if (firma !== st.firma) {
      st.firma = firma;
      st.cargado = true;
      st.prendas = datos.prendas;
      st.whatsapp = datos.whatsapp;
      st.vendidas = datos.vendidas;
      $("inventario").hidden = datos.rol !== "admin";
      $("salir").hidden = !datos.remoto;
      pintarCatalogo();
      if (!cliente.open && !$("confirmar").open) sincronizar();
    }
    aviso("");
  } catch {
    if (!st.cargado) {
      $("cuadricula").innerHTML = "";
      $("cantidad").textContent = "";
      st.grid = "";
    }
    aviso("No se pudo actualizar el catálogo. Revisa tu conexión y vuelve a intentar.");
  } finally {
    st.cargando = false;
    $("cuadricula").setAttribute("aria-busy", "false");
    $("reintentar").disabled = false;
    if (st.recargar && !st.ventas.size) {
      st.recargar = false;
      cargar();
    }
  }
}

function prepararFoto(p) {
  const ruta = p.fotos?.[0];
  if (ruta === st.rutaFoto) return;
  st.rutaFoto = ruta;
  st.archivo = null;
  if (!navigator.canShare || !ruta?.startsWith("/foto/")) return;
  fetch(ruta).then(async r => {
    if (!r.ok) return;
    const blob = await r.blob();
    if (st.rutaFoto !== ruta || !blob.type.startsWith("image/")) return;
    st.archivo = new File([blob], ruta.split("/").pop(), { type: blob.type });
  }).catch(() => {});
}

function pintarFotoFicha() {
  const p = st.ficha, n = p.fotos?.length || 0;
  $("foto-ficha").innerHTML = foto(p, st.foto);
  $("foto-contador").textContent = n > 1 ? `Foto ${st.foto + 1} de ${n}` : "";
}

function sincronizar() {
  const id = idActual();
  if (!id) {
    st.ficha = null;
    $("ficha").hidden = true;
    $("lista").hidden = false;
    return;
  }
  if (!st.cargado) return;
  const p = st.prendas.find(prenda => prenda.id === id);
  if (!p) {
    history.replaceState(history.state, "", location.pathname);
    sincronizar();
    toast("Esta prenda ya no está disponible.");
    return;
  }
  const firma = JSON.stringify(p);
  const cambioPrenda = st.ficha?.id !== id;
  st.ficha = p;
  $("lista").hidden = true;
  $("ficha").hidden = false;
  prepararFoto(p);
  if (!cambioPrenda && firma === st.firmaFicha) return;
  st.firmaFicha = firma;
  st.foto = cambioPrenda ? 0 : Math.min(st.foto, Math.max(0, p.fotos.length - 1));
  const control = document.activeElement?.id;
  $("detalle").innerHTML = `<div class="vd-galeria"><div id="vd-foto-ficha"></div>
    <div class="vd-carrusel"${p.fotos.length > 1 ? "" : " hidden"}><button class="btn" type="button" id="vd-foto-anterior" aria-label="Foto anterior">‹</button>
      <span id="vd-foto-contador" aria-live="polite"></span><button class="btn" type="button" id="vd-foto-siguiente" aria-label="Foto siguiente">›</button></div></div>
    <div class="vd-informacion"><p class="vd-precio">${esc(soles(p))}</p>
      ${faltan(p) ? `<p class="vd-faltan" role="status">Falta la aprobación del admin para poder publicar.</p>` : ""}
      <p class="vd-meta">${esc([p.talla && "Talla " + p.talla, p.condicion].filter(Boolean).join(" · "))}</p>
      <h2 id="vd-titulo-ficha" tabindex="-1">${esc(titulo(p))}</h2>
      <p class="hint">Consulta antes de rebajar</p>
      <div class="vd-speech"><div><h3>Qué decirle</h3><button class="btn" type="button" id="vd-copiar">Copiar</button></div><p>${esc(p.speech).replace(/S\/ (?=\d)/g, "S/\u00a0")}</p></div>
      <button class="btn vd-marcar" type="button" id="vd-marcar">Se vendió</button>
    </div>`;
  pintarFotoFicha();
  if ($("detalle").contains(document.getElementById(control))) document.getElementById(control).focus({ preventScroll: true });
}

function enfocarLista(id) {
  ([...$("cuadricula").querySelectorAll("a")].find(a => a.dataset.vdId === id) || $("buscar")).focus({ preventScroll: true });
}

function volver() {
  if (history.state?.vdDesdeLista) history.back();
  else {
    const id = idActual();
    history.replaceState(null, "", location.pathname);
    sincronizar();
    window.scrollTo(0, 0);
    enfocarLista(id);
  }
}

history.scrollRestoration = "manual";
window.addEventListener("popstate", () => {
  if ($("confirmar").open) $("confirmar").close("cancelar");
  if (cliente.open) {
    const prenda = st.clientaPrendas[st.clientaIndice];
    cliente.close();
    if (prenda && idActual()) history.replaceState(history.state, "", hash(prenda.id));
    sincronizar();
    if (idActual()) {
      window.scrollTo(0, st.fichaScroll);
      $("mostrar").focus({ preventScroll: true });
      return;
    }
  }
  sincronizar();
  if (!idActual()) {
    window.scrollTo(0, history.state?.vdScroll || 0);
    enfocarLista(history.state?.vdFoco);
  }
});

$("cuadricula").addEventListener("click", e => {
  const tarjeta = e.target.closest("[data-vd-id]");
  if (!tarjeta || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
  e.preventDefault();
  history.replaceState({ vdScroll: window.scrollY, vdFoco: tarjeta.dataset.vdId }, "");
  history.pushState({ vdDesdeLista: true }, "", tarjeta.hash);
  sincronizar();
  window.scrollTo(0, 0);
  $("titulo-ficha")?.focus({ preventScroll: true });
});

function toast(mensaje, id) {
  const t = document.createElement("div");
  t.className = "toast vd-toast";
  t.innerHTML = `<span>${esc(mensaje)}</span>${id ? `<button class="btn" type="button" data-vd-deshacer="${esc(id)}">Deshacer</button>` : ""}`;
  $("toasts").append(t);
  setTimeout(() => t.remove(), id ? 12000 : 5500);
}

async function vender(id, accion, boton) {
  if (st.ventas.has(id)) return;
  st.ventas.add(id);
  st.revision = (st.revision || 0) + 1;
  if (boton) boton.disabled = true;
  try {
    const { prenda } = await api("/api/catalogo/" + encodeURIComponent(id), accion);
    st.firma = "";
    st.prendas = st.prendas.filter(p => p.id !== id);
    st.vendidas = st.vendidas.filter(p => p.id !== id);
    if (accion === "vendida") {
      st.vendidas.unshift(prenda);
      if (idActual() === id) volver();
      toast("Marcada como vendida.", id);
    } else {
      st.prendas.unshift(prenda);
      boton?.closest(".vd-toast")?.remove();
      toast("Venta deshecha.");
    }
    pintarCatalogo();
  } catch (e) {
    toast(e instanceof SyntaxError || e instanceof TypeError ? "No se pudo completar la acción. Revisa tu conexión." : e.message);
  } finally {
    st.ventas.delete(id);
    if (boton) boton.disabled = false;
    st.recargar = false;
    await cargar();
  }
}

async function copiar() {
  const speech = st.ficha.speech;
  try {
    if (!navigator.clipboard) throw new Error();
    await navigator.clipboard.writeText(speech);
  } catch {
    const campo = document.createElement("textarea");
    campo.className = "vd-copia";
    campo.value = speech;
    document.body.append(campo);
    campo.select();
    let copiado = false;
    try { copiado = document.execCommand("copy"); } catch {}
    campo.remove();
    $("copiar")?.focus({ preventScroll: true });
    if (!copiado) { toast("No se pudo copiar el texto."); return; }
  }
  toast("Copiado");
}

function abrirWhatsApp(speech) {
  window.open("https://wa.me/?text=" + encodeURIComponent(speech), "_blank", "noopener,noreferrer");
  toast("Se abre WhatsApp con el texto. La foto se agrega a mano.");
}

$("whatsapp").onclick = async () => {
  const speech = [st.ficha.speech, ["ModaTexStore", st.whatsapp && "WhatsApp " + st.whatsapp].filter(Boolean).join(" · ")].join("\n\n"), archivo = st.archivo;
  const datos = archivo && { files: [archivo] };
  if (!datos || !navigator.canShare?.(datos)) { abrirWhatsApp(speech); return; }
  try { await navigator.share({ ...datos, text: speech }); }
  catch (e) { if (e.name !== "AbortError") toast("No se pudo compartir la foto. Inténtalo de nuevo."); }
};

function pintarClienta() {
  const p = st.clientaPrendas[st.clientaIndice];
  $("clienta-foto").innerHTML = foto(p, p.id === st.ficha.id ? st.foto : 0);
  $("clienta-datos").innerHTML = `<strong>${esc(soles(p))}</strong>${p.talla ? `<p>Talla ${esc(p.talla)}</p>` : ""}`;
  $("anterior").setAttribute("aria-disabled", String(st.clientaIndice === 0));
  $("siguiente").setAttribute("aria-disabled", String(st.clientaIndice === st.clientaPrendas.length - 1));
}

function moverClienta(paso) {
  const indice = st.clientaIndice + paso;
  if (!cliente.open || indice < 0 || indice >= st.clientaPrendas.length) return;
  st.clientaIndice = indice;
  history.replaceState(history.state, "", hash(st.clientaPrendas[indice].id));
  pintarClienta();
}

async function mantenerPantalla() {
  if (!cliente.open || document.hidden || st.wake || st.pidiendoWake) return;
  st.pidiendoWake = true;
  try {
    const bloqueo = await navigator.wakeLock?.request("screen");
    if (bloqueo && !cliente.open) await bloqueo.release();
    else if (bloqueo) {
      st.wake = bloqueo;
      bloqueo.addEventListener("release", () => { if (st.wake === bloqueo) st.wake = null; });
    }
  } catch { /* El navegador puede rechazar el bloqueo de pantalla. */ }
  finally { st.pidiendoWake = false; }
}

$("mostrar").onclick = () => {
  const prendas = filtradas();
  const indice = prendas.findIndex(p => p.id === st.ficha.id);
  st.clientaPrendas = indice >= 0 ? prendas : [st.ficha];
  st.clientaIndice = Math.max(0, indice);
  st.fichaScroll = window.scrollY;
  history.pushState({ vdClienta: true }, "", location.href);
  pintarClienta();
  cliente.showModal();
  mantenerPantalla();
};
cliente.addEventListener("close", () => {
  st.wake?.release().catch(() => {});
});
cliente.addEventListener("cancel", e => { e.preventDefault(); history.back(); });
$("cerrar").onclick = () => history.back();
$("anterior").onclick = () => moverClienta(-1);
$("siguiente").onclick = () => moverClienta(1);
cliente.addEventListener("keydown", e => {
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    moverClienta(e.key === "ArrowLeft" ? -1 : 1);
  }
});
$("clienta-foto").addEventListener("touchstart", e => {
  st.toque = e.touches.length === 1 ? e.touches[0] : null;
}, { passive: true });
$("clienta-foto").addEventListener("touchend", e => {
  const toque = st.toque;
  st.toque = null;
  if (!toque || e.touches.length) return;
  const fin = e.changedTouches[0], dx = fin.clientX - toque.clientX;
  if (Math.abs(dx) > 45 && Math.abs(dx) > Math.abs(fin.clientY - toque.clientY)) moverClienta(dx < 0 ? 1 : -1);
}, { passive: true });

$("detalle").addEventListener("click", e => {
  const id = e.target.closest("button")?.id;
  if (id === "vd-copiar") copiar();
  if (id === "vd-foto-anterior" || id === "vd-foto-siguiente") {
    const n = st.ficha.fotos.length;
    st.foto = (st.foto + n + (id === "vd-foto-anterior" ? -1 : 1)) % n;
    pintarFotoFicha();
  }
  if (id === "vd-marcar" && !st.ventas.has(st.ficha.id)) {
    const p = st.ficha;
    $("confirmar-prenda").innerHTML = `${foto(p)}<div><strong>${esc(titulo(p))}</strong><p>${esc(soles(p))}</p></div>`;
    $("confirmar-texto").textContent = p.publicada ? "Se quita de Marketplace y sale de la lista." : "Sale de la lista.";
    $("confirmar").returnValue = "";
    $("confirmar").showModal();
    $("confirmar").addEventListener("close", () => {
      $("marcar")?.focus({ preventScroll: true });
      if ($("confirmar").returnValue === "vendida") vender(p.id, "vendida", $("marcar"));
    }, { once: true });
  }
});

document.addEventListener("click", e => {
  const b = e.target.closest("[data-vd-deshacer]");
  if (b) vender(b.dataset.vdDeshacer, "deshacer", b);
});
$("buscar").addEventListener("input", pintarLista);
for (const id of ["tipo", "talla"]) $(id).addEventListener("change", pintarLista);
$("limpiar").onclick = () => {
  for (const id of ["buscar", "tipo", "talla"]) $(id).value = "";
  pintarLista();
  $("buscar").focus();
};
$("volver").onclick = volver;
$("pdf").onclick = descargarCatalogo;
$("reintentar").onclick = cargar;
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) { cargar(); mantenerPantalla(); }
});
window.addEventListener("pageshow", e => { if (e.persisted) cargar(); });
setInterval(() => { if (!document.hidden) cargar(); }, 60000);
$("cuadricula").innerHTML = '<div class="vd-esqueleto" aria-hidden="true"></div>'.repeat(6);
$("cantidad").textContent = "Cargando prendas…";
cargar();

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/service-worker.js?v=20261222catalogo1").catch(() => {}));
}
