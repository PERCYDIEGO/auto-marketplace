"use strict";

// Franja «Instala ModaTexStore» bajo la cabecera: mismo comportamiento que la de ChambaTex.
(() => {
  const CLAVE = "am-instalar-visto", YA = "am-instalada", ESPERA = 3000, SEMANA = 7 * 864e5;
  const pedida = new URLSearchParams(location.search).get("instalar") === "1";
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent) || (/macintosh/i.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  const instalada = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  let evento = null, cerrada = false, aplazada = false, yaTiene = false;
  const anotar = () => { try { localStorage.setItem(YA, "1"); } catch {} };
  if (instalada()) anotar();
  try { yaTiene = !!localStorage.getItem(YA); aplazada = Date.now() - Number(localStorage.getItem(CLAVE)) < SEMANA; } catch {}

  const franja = document.createElement("aside");
  franja.className = "instalar";
  franja.setAttribute("aria-label", "Instala ModaTexStore");
  franja.hidden = true;
  franja.innerHTML = `<img src="/ui/icon-192.png" alt="" width="40" height="40">
    <div class="instalar-txt"><p><b>Instala ModaTexStore</b> <span class="instalar-pc">Es gratis y la abres con un toque, desde su ícono.</span><span class="instalar-cel">Ábrela con un toque</span></p>
    <p role="status"></p></div>
    <button type="button" class="btn btn-primary">Instalar</button>
    <button type="button" class="btn btn-ghost instalar-x" aria-label="Cerrar"><span aria-hidden="true">×</span></button>`;
  const [texto, pasos] = franja.querySelectorAll("p"), [instalar, cerrar] = franja.querySelectorAll("button");
  const cabecera = document.querySelector("body > header");
  if (cabecera) cabecera.after(franja); else document.body.prepend(franja);

  // sinAviso: hay navegadores que no avisan que se puede instalar; igual se ofrece, con los pasos del menú.
  const mostrar = (sinAviso = false) => {
    if (cerrada || instalada() || (!pedida && (aplazada || (!evento && !ios && !(sinAviso && !yaTiene))))) return;
    franja.hidden = false;
  };
  const ocultar = () => { cerrada = true; franja.hidden = true; };
  const aplazar = () => {
    ocultar();
    try { localStorage.setItem(CLAVE, String(Date.now())); } catch {}
  };
  const mostrarPasos = () => {
    texto.hidden = instalar.hidden = true;
    pasos.textContent = ios
      ? "Toca Compartir (el cuadro con la flecha hacia arriba) y elige «Agregar a inicio»."
      : "Abre el menú de tu navegador (⋮) y elige «Instalar aplicación» o «Agregar a pantalla principal».";
    cerrar.focus();
  };

  addEventListener("beforeinstallprompt", e => { e.preventDefault(); evento = e; mostrar(); });
  addEventListener("appinstalled", () => { anotar(); ocultar(); });
  cerrar.onclick = aplazar;
  instalar.onclick = async () => {
    if (!evento) return mostrarPasos();
    const e = evento;
    evento = null; // el navegador solo deja usarlo una vez
    try {
      await e.prompt();
      if ((await e.userChoice).outcome === "dismissed") aplazar(); else ocultar();
    } catch { mostrarPasos(); }
  };
  mostrar();
  setTimeout(() => mostrar(true), ESPERA);
})();
