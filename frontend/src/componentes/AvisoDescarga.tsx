import { useEffect, useRef, useState } from "react";

import { EVENTO_AVISO_DESCARGA } from "../servicios/api";
import Alerta from "./Alerta";
import Boton from "./Boton";

/** Lo que el archivo recién descargado no lleva del original. Se queda a la vista hasta
 *  cerrarlo o hasta la siguiente descarga: el navegador ya se llevó el archivo. */
export default function AvisoDescarga() {
  const [aviso, setAviso] = useState<string | null>(null);
  useEffect(() => {
    const alAvisar = (evento: Event) => setAviso((evento as CustomEvent<string | null>).detail);
    window.addEventListener(EVENTO_AVISO_DESCARGA, alAvisar);
    return () => window.removeEventListener(EVENTO_AVISO_DESCARGA, alAvisar);
  }, []);
  // El botón de descargar suele estar abajo: sin esto, el aviso saldría fuera de la vista.
  const caja = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!aviso) return;
    const quieto = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    caja.current?.scrollIntoView({ block: "nearest", behavior: quieto ? "auto" : "smooth" });
  }, [aviso]);
  if (!aviso) return null;
  return (
    <div ref={caja} className="desplegar mb-6 scroll-mt-24">
      <Alerta tono="aviso" titulo="Revise el archivo descargado">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>{aviso}</span>
          <Boton type="button" tono="sutil" onClick={() => setAviso(null)}>
            Entendido
          </Boton>
        </div>
      </Alerta>
    </div>
  );
}
