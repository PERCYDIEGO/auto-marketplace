/* Perchero de la portada: resalta la prenda del centro, cuenta y mueve con flechas o mouse. Con el dedo desliza el navegador. */
(() => {
  const riel = document.querySelector(".riel"), mando = document.querySelector(".mando");
  if (!riel) return;
  const prendas = [...riel.children], [antes, despues] = mando.querySelectorAll("button"), [cuenta, voz] = mando.querySelectorAll("span");
  const suave = matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth";
  const centro = e => e.offsetLeft + e.offsetWidth / 2;
  let actual = 0, dicha = 0, destino = null, quieto, iman, inicio = null, movido = false;

  const pintar = () => {
    const medio = riel.scrollLeft + riel.clientWidth / 2;
    actual = prendas.reduce((m, e, i) => Math.abs(centro(e) - medio) < Math.abs(centro(prendas[m]) - medio) ? i : m, 0);
    prendas.forEach((e, i) => e.classList.toggle("act", i === actual));
    cuenta.textContent = `${actual + 1} de ${prendas.length}`;
    antes.setAttribute("aria-disabled", actual === 0);
    despues.setAttribute("aria-disabled", actual === prendas.length - 1);
  };
  const ir = (i, behavior = suave) => {
    destino = Math.max(0, Math.min(prendas.length - 1, i));
    riel.scrollTo({ left: centro(prendas[destino]) - riel.clientWidth / 2, behavior });
  };
  riel.addEventListener("scroll", () => {
    pintar();
    clearTimeout(quieto);
    quieto = setTimeout(() => {
      destino = null;
      if (actual === dicha) return;
      dicha = actual;
      voz.textContent = `${cuenta.textContent}: ${prendas[actual].innerText.replace(/\s+/g, " ")}`; // ya quieto: el lector no oye cada paso
    }, 150);
  }, { passive: true });
  // Desde el destino y no desde la actual: dos toques seguidos avanzan dos prendas.
  antes.addEventListener("click", () => ir((destino ?? actual) - 1));
  despues.addEventListener("click", () => ir((destino ?? actual) + 1));

  riel.addEventListener("pointerdown", e => {
    movido = false;
    if (e.pointerType !== "mouse" || e.button) return;
    inicio = { x: e.clientX, left: riel.scrollLeft };
  });
  addEventListener("pointermove", e => {
    if (!inicio) return;
    const paso = e.clientX - inicio.x;
    if (!movido && Math.abs(paso) < 6) return;
    movido = true;
    clearTimeout(iman);
    riel.classList.add("arrastra");
    riel.scrollLeft = inicio.left - paso;
  });
  const soltar = () => {
    if (!inicio) return;
    inicio = null;
    if (!movido) return;
    pintar();
    ir(actual);
    iman = setTimeout(() => riel.classList.remove("arrastra"), 600); // el imán del CSS cortaría el movimiento suave
  };
  addEventListener("pointerup", soltar);
  addEventListener("pointercancel", soltar);
  riel.addEventListener("dragstart", e => e.preventDefault());
  riel.addEventListener("click", e => { if (movido && e.detail) e.preventDefault(); }); // arrastrar no abre la prenda; Enter (detail 0) sí

  // Con Tab, la prenda enfocada pasa al centro; con mouse no, para no moverla antes del clic.
  riel.addEventListener("focusin", e => { if (e.target.matches(":focus-visible")) ir(prendas.indexOf(e.target)); });

  mando.hidden = prendas.length < 2;
  // En pantalla ancha empieza en la cuarta: con la primera al centro, la mitad izquierda quedaría vacía.
  if (innerWidth > 760) ir(Math.min(3, prendas.length >> 1), "instant");
  pintar();
  dicha = actual;
})();
