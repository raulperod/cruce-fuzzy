import type { ReactNode } from "react";

import type { DetalleFilaPrevia } from "../tipos/api";
import Etiqueta from "./Etiqueta";
import Parecidos from "./Parecidos";

interface Props {
  columnas: string[];
  filas: (string | null)[][];
  resaltarEstado?: boolean;
  /** Umbral del cruce: con él se distingue una fila cruzada por poco (dudosa). */
  umbral?: number;
  /** Lo que ayuda a juzgar cada fila del cruce, alineado con `filas`. */
  detalles?: DetalleFilaPrevia[];
  /** Las columnas que tenían que coincidir exactas en el cruce, para decir el motivo. */
  columnasExactas?: { a: string; b: string };
  /** Cómo se llama cada dato comparado en el cruce, para decir su parecido. */
  nombresDatos?: string[];
  /** Con ella, cada fila del cruce lleva «Revisar», para decidir su pareja a mano. */
  onRevisar?: (posicion: number) => void;
  vacio?: string;
  /** Resultado de «Encontrar duplicados»: las cuatro primeras columnas son las
   *  añadidas (grupo, parecido, revisar, fila) y las filas se sombrean un
   *  grupo sí y otro no, como en el archivo descargado. */
  agrupar?: boolean;
  /** Una columna que no es del archivo, delante de las demás. */
  delante?: { titulo: string; celda: (posicion: number) => ReactNode };
  /** Cambios de «Comparar dos versiones» (CLAVE, COLUMNA, TIPO, ANTES,
   *  DESPUES, FILA_ORIGINAL, FILA_NUEVA): antes y después van en una sola
   *  celda, «antes → después», y el tipo como etiqueta. */
  cambios?: boolean;
}

// El archivo lleva los valores tal cual (CRUZADO, SIN_CRUCE); en pantalla se
// leen como texto normal, con el valor del archivo al pasar el puntero. Una fila
// cruzada por menos de 10 puntos sobre el umbral se marca «Dudosa»: es la que
// hay que revisar, y con la misma etiqueta verde que las seguras no se veía.
const ESTADOS: Record<string, { texto: string; tono: "exito" | "alerta" | "neutro" }> = {
  CRUZADO: { texto: "Cruzado", tono: "exito" },
  DUDOSO: { texto: "Dudosa", tono: "alerta" },
  SIN_CRUCE: { texto: "Sin cruce", tono: "neutro" },
};

// Mismo margen que el filtro «Dudosas» del servidor.
const MARGEN_DUDOSO = 10;

// Nombres de las columnas que añade el cruce, tal como se leen en pantalla. El
// archivo descargado conserva los originales (se ven al pasar el puntero).
const CABECERAS: Record<string, string> = {
  ESTADO: "Estado",
  PUNTUACION: "Parecido",
  VALOR_COMPARADO_B: "Comparado con (B)",
};

// Las que añade «Encontrar duplicados», por posición: si el archivo ya tenía
// una columna «GRUPO», la añadida se llama «GRUPO_DUP», pero va igual delante.
const CABECERAS_GRUPO = ["Grupo", "Parecido", "Revisar", "Fila"];

const CABECERAS_CAMBIOS: Record<string, string> = {
  CLAVE: "Clave",
  COLUMNA: "Columna",
  TIPO: "Tipo",
  ANTES: "Antes → después",
  FILA_ORIGINAL: "Fila original",
  FILA_NUEVA: "Fila nueva",
};

const TIPOS_CAMBIO: Record<string, { texto: string; tono: "exito" | "alerta" | "acento" }> = {
  relleno: { texto: "Rellenada", tono: "exito" },
  borrado: { texto: "Borrada", tono: "alerta" },
  modificado: { texto: "Modificada", tono: "acento" },
};

/** Lo decidido a mano, por su valor en el archivo. */
export const REVISIONES: Record<string, { texto: string; tono: "exito" | "acento" | "neutro" }> = {
  CONFIRMADA: { texto: "Confirmada", tono: "exito" },
  "CAMBIADA A MANO": { texto: "Cambiada a mano", tono: "acento" },
  "QUITADA A MANO": { texto: "Quitada a mano", tono: "neutro" },
};

/** Un grupo sí y otro no: verdadero en las filas del primero, el tercero… */
function sombreadas(filas: (string | null)[][]): boolean[] {
  let sombra = false;
  let anterior: string | null | undefined;
  return filas.map((fila) => {
    if (fila[0] !== anterior) sombra = !sombra;
    anterior = fila[0];
    return sombra && fila[0] !== null;
  });
}

/** Por qué la columna exacta dejó sin cruce a una fila; nulo si no fue por ella. */
function textoMotivo(
  detalle: DetalleFilaPrevia | undefined,
  exactas: { a: string; b: string } | undefined,
): string | null {
  if (!detalle?.motivo || !exactas) return null;
  switch (detalle.motivo) {
    case "sin_dato_a":
      return `sin dato en ${exactas.a}`;
    case "sin_dato_b":
      return `la de B no tiene dato en ${exactas.b}`;
    case "exacto_distinto":
      return `${exactas.a} no coincide: ${detalle.exacto_a} y ${detalle.exacto_b}`;
  }
}

/** Tabla de sólo lectura. El desbordamiento horizontal se queda dentro. */
export default function TablaVistaPrevia({
  columnas,
  filas,
  resaltarEstado = false,
  umbral,
  detalles,
  columnasExactas,
  nombresDatos = [],
  onRevisar,
  vacio = "No hay filas que mostrar.",
  agrupar = false,
  delante,
  cambios = false,
}: Props) {
  if (!columnas.length || !filas.length) {
    return <p className="pie py-6 text-center">{vacio}</p>;
  }

  const columnaEstado = resaltarEstado ? columnas.indexOf("ESTADO") : -1;
  const columnaComparado = resaltarEstado ? columnas.indexOf("VALOR_COMPARADO_B") : -1;
  const columnaPuntuacion = resaltarEstado ? columnas.indexOf("PUNTUACION") : -1;
  // En pantalla, lo que dice si el cruce salió bien va primero: con muchas
  // columnas, al final quedaba fuera de la vista. El archivo conserva su orden.
  const delanteras = [columnaEstado, columnaPuntuacion, columnaComparado].filter((i) => i >= 0);
  const columnaDespues = cambios ? columnas.indexOf("DESPUES") : -1;
  const columnaAntes = cambios ? columnas.indexOf("ANTES") : -1;
  const columnaTipo = cambios ? columnas.indexOf("TIPO") : -1;
  const orden = [
    ...delanteras,
    ...columnas
      .map((_, indice) => indice)
      .filter((indice) => !delanteras.includes(indice) && indice !== columnaDespues),
  ];
  const sombra = agrupar ? sombreadas(filas) : [];
  const cabecera = (indice: number) =>
    (cambios && CABECERAS_CAMBIOS[columnas[indice]]) ||
    (agrupar && CABECERAS_GRUPO[indice]) ||
    (resaltarEstado && CABECERAS[columnas[indice]]) ||
    null;

  return (
    // «relative»: las etiquetas «sr-only» de dentro van en posición absoluta y,
    // sin un ancestro posicionado aquí, escapaban del recorte y ensanchaban la
    // página entera (desplazamiento horizontal en el resultado del cruce).
    <div className="relative overflow-x-auto rounded-xl border border-borde">
      <table className="w-full border-collapse text-left text-[0.8125rem]">
        <thead>
          <tr>
            {delante && (
              <th
                scope="col"
                className="border-b border-borde bg-fondo/60 px-3 py-2 text-xs font-semibold whitespace-nowrap text-tenue"
              >
                {delante.titulo}
              </th>
            )}
            {orden.map((indice) => (
              <th
                key={columnas[indice]}
                scope="col"
                className="border-b border-borde bg-fondo/60 px-3 py-2 text-xs font-semibold whitespace-nowrap text-tenue"
                title={cabecera(indice) ? `En el archivo: ${columnas[indice]}` : undefined}
              >
                {cabecera(indice) ?? columnas[indice]}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {filas.map((fila, indiceFila) => {
            const detalle = detalles?.[indiceFila];
            const motivo = textoMotivo(detalle, columnasExactas);
            const sinCruce = columnaEstado >= 0 && fila[columnaEstado] === "SIN_CRUCE";
            const puntuacion = columnaPuntuacion >= 0 ? Number(fila[columnaPuntuacion]) : NaN;
            const dudosa =
              columnaEstado >= 0 &&
              fila[columnaEstado] === "CRUZADO" &&
              umbral !== undefined &&
              // Ya la juzgó una persona: no hay nada que comprobar.
              !detalle?.revision &&
              puntuacion < umbral + MARGEN_DUDOSO;
            const revision = detalle?.revision ? REVISIONES[detalle.revision] : undefined;
            return (
              <tr
                key={indiceFila}
                className={`border-b border-borde transition-colors last:border-0 hover:bg-relleno/60 ${sombra[indiceFila] ? "bg-relleno/40" : ""}`}
              >
                {delante && <td className="px-3 py-2">{delante.celda(indiceFila)}</td>}
                {orden.map((indiceColumna) => {
                  const valor = fila[indiceColumna];
                  let contenido: ReactNode;
                  if (indiceColumna === columnaTipo && valor) {
                    const tipo = TIPOS_CAMBIO[valor];
                    contenido = (
                      <Etiqueta tono={tipo?.tono ?? "acento"} titulo={`En el archivo: ${valor}`}>
                        {tipo?.texto ?? valor}
                      </Etiqueta>
                    );
                  } else if (indiceColumna === columnaAntes) {
                    const despues = fila[columnaDespues];
                    const vacia = <span className="text-tenue italic">vacía</span>;
                    contenido = (
                      <span>
                        {valor ? <span className="text-tenue line-through decoration-1">{valor}</span> : vacia}
                        <span aria-hidden className="mx-1.5 text-tenue">→</span>
                        <span className="sr-only"> pasa a </span>
                        {despues ? <span className="font-medium">{despues}</span> : vacia}
                      </span>
                    );
                  } else if (agrupar && indiceColumna === 2 && valor) {
                    contenido = (
                      <Etiqueta
                        tono="alerta"
                        titulo="En este grupo no todos se parecen entre sí, o tiene demasiadas filas"
                      >
                        Revisar
                      </Etiqueta>
                    );
                  } else if (indiceColumna === columnaEstado && valor) {
                    const estado = ESTADOS[dudosa ? "DUDOSO" : valor];
                    contenido = (
                      <span className="flex items-center gap-1.5">
                        <Etiqueta
                          tono={estado?.tono ?? "alerta"}
                          titulo={
                            dudosa
                              ? `Se cruzó por menos de ${MARGEN_DUDOSO} puntos sobre el umbral; compruebe que es la misma. En el archivo: ${valor}`
                              : `En el archivo: ${valor}`
                          }
                        >
                          {estado?.texto ?? valor}
                        </Etiqueta>
                        {detalle?.repetido && (
                          <Etiqueta
                            tono="acento"
                            titulo="Otra fila de A se cruzó con la misma fila de B"
                          >
                            Repetido
                          </Etiqueta>
                        )}
                        {revision && (
                          <Etiqueta
                            tono={revision.tono}
                            titulo={`Lo decidió una persona. En el archivo: ${detalle?.revision}`}
                          >
                            {revision.texto}
                          </Etiqueta>
                        )}
                        {onRevisar && (
                          <button
                            type="button"
                            onClick={() => onRevisar(indiceFila)}
                            className="pulsable ml-auto rounded-md px-2 py-0.5 font-medium text-acento hover:bg-relleno"
                          >
                            Revisar
                            <span className="sr-only"> la fila {indiceFila + 1}</span>
                          </button>
                        )}
                      </span>
                    );
                  } else if (indiceColumna === columnaComparado && sinCruce && (detalle?.candidato || motivo)) {
                    // Lo más parecido que había, para juzgar si el umbral fue justo.
                    contenido = (
                      <span className="text-tenue">
                        {detalle?.candidato && (
                          <span className="block truncate">
                            lo más parecido: «{detalle.candidato}»
                          </span>
                        )}
                        {motivo && <span className="block truncate text-alerta">{motivo}</span>}
                      </span>
                    );
                  } else if (
                    indiceColumna === columnaPuntuacion &&
                    sinCruce &&
                    detalle?.puntuacion_candidato != null
                  ) {
                    contenido = (
                      <span className="text-tenue">
                        {detalle.puntuacion_candidato}
                        {/* Pudo llegar y no cruzar: por la columna exacta o por el uno a uno. */}
                        {umbral !== undefined &&
                          detalle.puntuacion_candidato < umbral &&
                          `, no llegó a ${umbral}`}
                      </span>
                    );
                  } else if (valor === null || valor === "") {
                    contenido = (
                      <>
                        <span aria-hidden className="text-tenue">
                          —
                        </span>
                        <span className="sr-only">vacía</span>
                      </>
                    );
                  } else {
                    contenido = valor;
                  }
                  if (indiceColumna === columnaComparado && detalle?.parecidos) {
                    contenido = (
                      <>
                        {contenido}
                        <Parecidos nombres={nombresDatos} valores={detalle.parecidos} />
                      </>
                    );
                  }
                  return (
                    <td
                      key={indiceColumna}
                      className="max-w-[22rem] truncate px-3 py-2 text-tinta tabular-nums"
                      title={
                        indiceColumna === columnaComparado &&
                        sinCruce &&
                        (detalle?.candidato || motivo)
                          ? [
                              detalle?.candidato && `Lo más parecido en B: ${detalle.candidato}`,
                              motivo,
                            ]
                              .filter(Boolean)
                              .join(" · ")
                          : (valor ?? "")
                      }
                    >
                      {contenido}
                    </td>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
