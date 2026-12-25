/** El ui-kit: los valores y las piezas de la interfaz, vivos. Son los mismos componentes
 *  que usan las páginas, no copias, así que no se puede quedar viejo. Sólo existe en
 *  desarrollo (`npm run dev`, en /ui-kit/): el build no lo incluye. Las reglas de uso
 *  están en docs/convenciones/diseno.md. */

import React from "react";
import ReactDOM from "react-dom/client";

import "../src/index.css";
import Kit from "./Kit";

ReactDOM.createRoot(document.getElementById("raiz")!).render(
  <React.StrictMode>
    <Kit />
  </React.StrictMode>,
);
