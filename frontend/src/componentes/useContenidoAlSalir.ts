import { type ReactNode, useEffect, useRef, useState } from "react";

// Un poco más que la salida de `.dialogo` en index.css (150 ms).
const SALIDA_MS = 180;

/** Lo que se veía en un diálogo, mientras se desvanece: si se vaciara al cerrarlo, la caja
 *  se encogería a medio fundido. Después se suelta, para no dejar nada escondido en la
 *  página. No se usa con lo que no debe sobrevivir ni un instante (una contraseña). */
export function useContenidoAlSalir(abierto: boolean, contenido: ReactNode): ReactNode {
  const ultimo = useRef<ReactNode>(null);
  const [, repintar] = useState(0);
  if (abierto) ultimo.current = contenido;
  useEffect(() => {
    if (abierto || ultimo.current === null) return;
    const espera = window.setTimeout(() => {
      ultimo.current = null;
      repintar((veces) => veces + 1);
    }, SALIDA_MS);
    return () => window.clearTimeout(espera);
  }, [abierto]);
  return ultimo.current;
}
