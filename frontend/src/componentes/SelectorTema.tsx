import { Monitor, Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

import ControlSegmentado from "./ControlSegmentado";

export type PreferenciaTema = "sistema" | "claro" | "oscuro";

const CLAVE = "tema";
const CONSULTA_OSCURO = "(prefers-color-scheme: dark)";

function leerPreferencia(): PreferenciaTema {
  try {
    const guardada = localStorage.getItem(CLAVE);
    if (guardada === "claro" || guardada === "oscuro") return guardada;
  } catch {
    // Almacenamiento bloqueado (ventana privada, políticas): se sigue al sistema.
  }
  return "sistema";
}

function guardarPreferencia(preferencia: PreferenciaTema) {
  try {
    if (preferencia === "sistema") localStorage.removeItem(CLAVE);
    else localStorage.setItem(CLAVE, preferencia);
  } catch {
    // Sin almacenamiento la elección dura hasta recargar; no es un error.
  }
}

/** Aplica el tema al documento. En modo automático sigue al sistema también
 *  mientras la página está abierta, por ejemplo al anochecer. */
function useTema(preferencia: PreferenciaTema) {
  useEffect(() => {
    const consulta = window.matchMedia(CONSULTA_OSCURO);
    const aplicar = () => {
      const oscuro = preferencia === "oscuro" || (preferencia === "sistema" && consulta.matches);
      document.documentElement.dataset.tema = oscuro ? "oscuro" : "claro";
    };
    aplicar();
    if (preferencia !== "sistema") return;
    consulta.addEventListener("change", aplicar);
    return () => consulta.removeEventListener("change", aplicar);
  }, [preferencia]);
}

/** Automático, claro u oscuro, como en Ajustes del sistema. La elección se
 *  recuerda en este navegador. */
export default function SelectorTema() {
  const [preferencia, setPreferencia] = useState<PreferenciaTema>(leerPreferencia);
  useTema(preferencia);

  // Si se cambia en otra pestaña, ésta la sigue: dos pestañas con temas
  // distintos parecen dos aplicaciones.
  useEffect(() => {
    const alCambiar = (evento: StorageEvent) => {
      if (evento.key === CLAVE || evento.key === null) setPreferencia(leerPreferencia());
    };
    window.addEventListener("storage", alCambiar);
    return () => window.removeEventListener("storage", alCambiar);
  }, []);

  // Sin «shrink-0», en pantallas estrechas la cabecera lo aplasta hasta ocultar los iconos.
  return (
    <div className="shrink-0">
      <ControlSegmentado
        etiqueta="Apariencia"
        valor={preferencia}
        onCambio={(valor) => {
          setPreferencia(valor);
          guardarPreferencia(valor);
        }}
        opciones={[
          { valor: "sistema", etiqueta: "Automático, como el sistema", icono: <Monitor size={14} /> },
          { valor: "claro", etiqueta: "Claro", icono: <Sun size={14} /> },
          { valor: "oscuro", etiqueta: "Oscuro", icono: <Moon size={14} /> },
        ]}
      />
    </div>
  );
}
