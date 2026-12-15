// Antes de pintar, para que no destelle el tema equivocado. Misma lógica que
// src/componentes/SelectorTema.tsx. Va en un archivo y no dentro de index.html: la
// política de contenido (CSP, backend/main.py) no deja ejecutar scripts en línea.
(function () {
  var preferencia = "sistema";
  try {
    preferencia = localStorage.getItem("tema") || "sistema";
  } catch (e) {}
  var oscuro =
    preferencia === "oscuro" ||
    (preferencia !== "claro" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.tema = oscuro ? "oscuro" : "claro";
})();
