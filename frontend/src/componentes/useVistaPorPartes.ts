import { useCallback, useEffect, useRef, useState } from "react";

/** Lo que devuelve una vista previa por páginas: sus filas y cuántas hay en total. */
export interface PaginaDeFilas {
  filas: unknown[];
  /** Si los trae, van alineados con `filas`. */
  detalles?: unknown[];
  total: number;
}

export const POR_PAGINA = 50;
/** Lo más que se enseña en pantalla; el archivo descargado las lleva todas. */
export const MAXIMO_EN_PANTALLA = 200;

/**
 * Una vista previa que se pide por partes.
 *
 * Al cambiar `clave` (otra tarea, otro filtro; `null`: todavía nada que pedir) se pide
 * la primera página, una sola vez. «Ver más» pide sólo las filas siguientes y las añade:
 * antes se volvía a pedir todo desde la primera fila con un límite mayor (llegar a 200
 * eran 500 filas de ida), y al cambiar de filtro tras «Ver más» salía además una
 * petición con el límite viejo que luego se tiraba. Mientras llega la primera página de
 * una clave nueva se sigue enseñando la anterior, como hasta ahora.
 *
 * `alLlegar` recibe esa primera página sólo si sigue siendo la vigente. `alDia` es falso
 * mientras está en camino, aunque se haya vuelto a la clave de lo que ya se ve: lo que se
 * decidiera entre tanto lo borraría la respuesta, pedida antes.
 */
export function useVistaPorPartes<T extends PaginaDeFilas>(
  clave: string | null,
  pedir: (desplazamiento: number, limite: number) => Promise<T>,
  alFallar: (error: unknown) => void,
  {
    primera = POR_PAGINA,
    maximo = MAXIMO_EN_PANTALLA,
    alLlegar,
  }: { primera?: number; maximo?: number; alLlegar?: (datos: T) => void } = {},
) {
  const [estado, setEstado] = useState<{ clave: string; datos: T } | null>(null);
  const [pidiendo, setPidiendo] = useState(false);
  const [cargando, setCargando] = useState(false);
  const pedirActual = useRef(pedir);
  const fallarActual = useRef(alFallar);
  const llegarActual = useRef(alLlegar);
  const claveVigente = useRef<string | null>(clave);
  useEffect(() => {
    pedirActual.current = pedir;
    fallarActual.current = alFallar;
    llegarActual.current = alLlegar;
  });

  useEffect(() => {
    claveVigente.current = clave;
    if (clave === null) return;
    let vigente = true;
    setCargando(true);
    pedirActual
      .current(0, primera)
      .then((datos) => {
        if (!vigente) return;
        setEstado({ clave, datos });
        llegarActual.current?.(datos);
      })
      .catch((error: unknown) => {
        if (vigente) fallarActual.current(error);
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [clave, primera]);

  const alDia = estado !== null && estado.clave === clave && !cargando;
  const yaHay = alDia ? estado.datos.filas.length : 0;
  const puedeVerMas =
    alDia && !pidiendo && yaHay < Math.min(estado.datos.total, maximo);

  const verMas = useCallback(() => {
    if (!puedeVerMas || clave === null) return;
    setPidiendo(true);
    pedirActual
      .current(yaHay, Math.min(POR_PAGINA, maximo - yaHay))
      .then((nuevas) => {
        if (claveVigente.current !== clave) return;
        setEstado((anterior) =>
          anterior && anterior.clave === clave
            ? {
                clave,
                datos: {
                  ...nuevas,
                  filas: [...anterior.datos.filas, ...nuevas.filas],
                  ...(nuevas.detalles && {
                    detalles: [...(anterior.datos.detalles ?? []), ...nuevas.detalles],
                  }),
                },
              }
            : anterior,
        );
      })
      .catch((error: unknown) => {
        if (claveVigente.current === clave) fallarActual.current(error);
      })
      .finally(() => setPidiendo(false));
  }, [puedeVerMas, clave, yaHay, maximo]);

  /** Cambia una fila en su sitio por la primera de `pagina`, sin volver a pedir la lista. */
  const reemplazar = useCallback((posicion: number, pagina: T) => {
    setEstado((anterior) => {
      if (!anterior || !pagina.filas.length) return anterior;
      const con = (lista: unknown[] | undefined, nuevo: unknown) =>
        lista?.map((valor, indice) => (indice === posicion ? nuevo : valor));
      const { datos } = anterior;
      return {
        ...anterior,
        datos: {
          ...datos,
          filas: con(datos.filas, pagina.filas[0]),
          ...(datos.detalles && { detalles: con(datos.detalles, pagina.detalles?.[0]) }),
        } as T,
      };
    });
  }, []);

  /** Cambia lo que ya se cargó, sin volver a pedir la lista. */
  const actualizar = useCallback((cambio: (datos: T) => T) => {
    setEstado((anterior) => anterior && { ...anterior, datos: cambio(anterior.datos) });
  }, []);

  return {
    datos: estado?.datos ?? null,
    alDia,
    verMas,
    puedeVerMas,
    pidiendo,
    reemplazar,
    actualizar,
  };
}
