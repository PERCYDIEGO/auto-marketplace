"use strict";

(() => {
  const clave = "am-tema";
  const temas = new Map([
    ["light", ["☀", "Claro"]], ["dark", ["☾", "Oscuro"]],
    ["pink", ["♥", "Rosa"]], ["ocean", ["≈", "Océano"]], ["sage", ["❧", "Salvia"]],
  ]);
  const preferencia = matchMedia("(prefers-color-scheme: dark)");
  const inicial = () => preferencia.matches ? "dark" : "light";
  let guardado;
  try { guardado = localStorage.getItem(clave); } catch {}

  function aplicar(valor) {
    const tema = temas.has(valor) ? valor : inicial();
    document.documentElement.dataset.theme = tema;
    const selector = document.getElementById("tema");
    if (!selector) return;
    const [icono, nombre] = temas.get(tema);
    const disparador = selector.querySelector("button");
    disparador.firstElementChild.textContent = icono;
    disparador.title = "Cambiar tema · " + nombre;
    disparador.setAttribute("aria-label", "Cambiar tema. Tema actual: " + nombre);
    for (const opcion of selector.querySelectorAll("[data-tema]")) {
      opcion.setAttribute("aria-pressed", String(opcion.dataset.tema === tema));
    }
  }

  aplicar(guardado);
  // Al salir, la pantalla de acceso borra lo que quedó en este equipo (borradores y fotos).
  document.addEventListener("submit", e => { if (e.target.getAttribute("action") === "/salir") try { localStorage.setItem("am-salio", "1"); } catch {} });
  document.addEventListener("DOMContentLoaded", () => {
    const selector = document.getElementById("tema");
    if (!selector) return;
    const disparador = selector.querySelector("button");
    const panel = selector.querySelector(".temas-panel");
    for (const [tema, [icono, nombre]] of temas) {
      const boton = document.createElement("button");
      boton.type = "button";
      boton.dataset.tema = tema;
      boton.title = nombre;
      boton.setAttribute("aria-label", nombre);
      const dibujo = document.createElement("span");
      dibujo.setAttribute("aria-hidden", "true");
      dibujo.textContent = icono;
      boton.append(dibujo);
      panel.append(boton);
    }
    aplicar(document.documentElement.dataset.theme);
    function abrirPanel(abierto) {
      panel.hidden = !abierto;
      disparador.setAttribute("aria-expanded", String(abierto));
      if (abierto) panel.querySelector('[aria-pressed="true"]').focus();
    }
    disparador.addEventListener("click", () => abrirPanel(panel.hidden));
    panel.addEventListener("click", evento => {
      const opcion = evento.target.closest("[data-tema]");
      if (!opcion) return;
      aplicar(opcion.dataset.tema);
      try { localStorage.setItem(clave, opcion.dataset.tema); } catch {}
      abrirPanel(false);
      disparador.focus();
    });
    selector.addEventListener("keydown", evento => {
      if (evento.key !== "Escape" || panel.hidden) return;
      evento.preventDefault();
      abrirPanel(false);
      disparador.focus();
    });
    selector.addEventListener("focusout", evento => {
      if (!selector.contains(evento.relatedTarget)) abrirPanel(false);
    });
    document.addEventListener("click", evento => {
      if (!selector.contains(evento.target)) abrirPanel(false);
    });
  });
  window.addEventListener("storage", evento => {
    if (evento.key === clave || evento.key === null) aplicar(evento.newValue);
  });
})();
