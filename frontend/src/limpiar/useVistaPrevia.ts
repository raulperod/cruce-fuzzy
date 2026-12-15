import { useEffect, useRef, useState } from "react";

import { type Accion, type EstadoLimpiar, firmaPeticion, peticion } from "../estado/limpiar";
import { ErrorApi, apiLimpieza } from "../servicios/api";

/** Cuánto se espera tras el último cambio antes de pedir la vista previa. */
const ESPERA_PREVIA_MS = 500;

export interface VistaPrevia {
  /** Hay una vista previa pedida o a punto de pedirse. */
  calculando: boolean;
  /** Por qué falló la última; nula si no falló. */
  errorPrevia: string | null;
  /** Vuelve a pedirla tras una falla, sin esperar a otro cambio. */
  reintentar: () => void;
}

/** Pide la vista previa 500 ms después del último cambio, con una sola
 *  petición en vuelo. Si mientras tanto cambió algo, al volver la respuesta se
 *  pide la última; la respuesta vieja la descarta el reductor (`previa`), que
 *  compara con el estado de ese momento y no con el de quien la pidió.
 *
 *  Todo lo que leen las peticiones va por referencias: un cierre sobre el
 *  estado de cuando se programó la espera usaría una sesión o una petición ya
 *  viejas. Vive en el asistente y no en el paso: así la pista de la barra de
 *  acciones sabe si falló. */
export function useVistaPrevia(
  estado: EstadoLimpiar,
  despachar: (accion: Accion) => void,
): VistaPrevia {
  const [calculando, setCalculando] = useState(false);
  const [errorPrevia, setErrorPrevia] = useState<string | null>(null);
  const firma = firmaPeticion(estado);
  const columnas = peticion(estado);

  const actual = useRef({ firma, columnas, sesion: estado.sesion });
  actual.current = { firma, columnas, sesion: estado.sesion };
  const enVuelo = useRef(false);
  const otraPendiente = useRef(false);
  const montado = useRef(true);
  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  const pedir = useRef(async () => {
    if (enVuelo.current) {
      otraPendiente.current = true;
      return;
    }
    const { firma: pedida, columnas: cuerpo, sesion } = actual.current;
    if (!sesion || cuerpo.length === 0) return;
    enVuelo.current = true;
    setCalculando(true);
    try {
      const valor = await apiLimpieza.vistaPrevia(sesion, { columnas: cuerpo });
      if (!montado.current) return;
      despachar({ tipo: "previa", firma: pedida, valor });
      if (pedida === actual.current.firma) setErrorPrevia(null);
    } catch (error) {
      if (montado.current && pedida === actual.current.firma) {
        setErrorPrevia(
          error instanceof ErrorApi ? error.message : "No se pudo calcular la vista previa.",
        );
      }
    } finally {
      enVuelo.current = false;
      const repetir = otraPendiente.current && actual.current.firma !== pedida;
      otraPendiente.current = false;
      if (repetir && montado.current) {
        void pedir.current();
      } else if (montado.current) {
        setCalculando(false);
      }
    }
  });

  const hayQuePedir =
    Boolean(estado.sesion) && columnas.length > 0 && estado.previaDe !== firma;
  useEffect(() => {
    if (!hayQuePedir) return;
    setErrorPrevia(null);
    const espera = window.setTimeout(() => void pedir.current(), ESPERA_PREVIA_MS);
    return () => window.clearTimeout(espera);
  }, [firma, hayQuePedir]);

  return {
    // Tras un error no se vuelve a pedir hasta otro cambio o «Volver a
    // intentarlo»: no se dice «calculando» de algo que no se está calculando.
    calculando: calculando || (hayQuePedir && !errorPrevia),
    errorPrevia,
    reintentar: () => {
      setErrorPrevia(null);
      void pedir.current();
    },
  };
}
