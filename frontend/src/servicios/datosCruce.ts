/** Los datos que se comparan al cruzar: qué columnas se usan ya, cuánto cuenta cada uno y
 *  cómo se envían. */

import type { ColumnaElegida, EstadoAsistente } from "../estado/asistente";
import type { Importancia, InfoColumna, Ranura, SolicitudCruce } from "../tipos/api";

/** Los mismos topes que el servidor. */
export const MAX_UNIDAS = 3;
export const MAX_OTROS_DATOS = 3;

/** Los mismos pesos que `servicios/cruce_varios.py`. */
const PESO_PRINCIPAL = 4;
const PESOS: Record<Importancia, number> = { baja: 1, media: 2, alta: 3 };

/** El porcentaje de cada dato, el principal primero. Enteros que suman 100: lo que falta
 *  al recortar se da a los que más perdieron. */
export function reparto(importancias: Importancia[]): number[] {
  const pesos = [PESO_PRINCIPAL, ...importancias.map((importancia) => PESOS[importancia])];
  const suma = pesos.reduce((total, peso) => total + peso, 0);
  const exactos = pesos.map((peso) => (100 * peso) / suma);
  const enteros = exactos.map(Math.floor);
  const falta = 100 - enteros.reduce((total, entero) => total + entero, 0);
  exactos
    .map((exacto, indice) => ({ indice, resto: exacto - enteros[indice] }))
    .sort((x, y) => y.resto - x.resto)
    .slice(0, falta)
    .forEach(({ indice }) => (enteros[indice] += 1));
  return enteros;
}

type Elegidas = Pick<EstadoAsistente, "columnas" | "columnasExactas" | "unir" | "otrosDatos">;

const elegidasDeOtros = (estado: Elegidas, ranura: Ranura): ColumnaElegida[] => [
  ...estado.unir[ranura],
  ...estado.otrosDatos.flatMap((dato) => dato[ranura]),
];

/** Las que se pueden elegir en un selector: las que no usa otro, y la suya. */
export function columnasLibres(
  estado: EstadoAsistente,
  ranura: Ranura,
  actual: string,
): InfoColumna[] {
  const usadas = new Set([
    estado.columnas[ranura],
    estado.columnasExactas[ranura],
    ...elegidasDeOtros(estado, ranura).map((elegida) => elegida.columna),
  ]);
  return (estado.archivos[ranura]?.columnas ?? []).filter(
    ({ nombre }) => nombre === actual || !usadas.has(nombre),
  );
}

/** Hay un selector puesto sin columna: así se cruzaría con menos de lo que se ve. */
export function faltanColumnas(estado: Elegidas): boolean {
  return (["a", "b"] as const).some((ranura) =>
    elegidasDeOtros(estado, ranura).some((elegida) => !elegida.columna),
  );
}

const nombres = (elegidas: ColumnaElegida[]) => elegidas.map((elegida) => elegida.columna);

/** Las columnas de cada dato, el principal primero. */
export function columnasDeCadaDato(estado: Elegidas): Record<Ranura, string[]>[] {
  return [
    {
      a: [estado.columnas.a ?? "", ...nombres(estado.unir.a)],
      b: [estado.columnas.b ?? "", ...nombres(estado.unir.b)],
    },
    ...estado.otrosDatos.map((dato) => ({ a: nombres(dato.a), b: nombres(dato.b) })),
  ];
}

/** Cómo se llama cada dato: su primera columna del Archivo A, como en la descarga. */
export function nombresDatos(estado: Elegidas): string[] {
  return columnasDeCadaDato(estado).map((dato) => dato.a[0]);
}

export function datosParaEnviar(
  estado: Elegidas,
): Pick<SolicitudCruce, "unir_a" | "unir_b" | "otros_datos"> {
  return {
    unir_a: nombres(estado.unir.a),
    unir_b: nombres(estado.unir.b),
    otros_datos: estado.otrosDatos.map((dato) => ({
      columnas_a: nombres(dato.a),
      columnas_b: nombres(dato.b),
      importancia: dato.importancia,
    })),
  };
}

const FECHA = /^\d{1,4}[-/]\d{1,2}[-/]\d{1,4}\b/;

/** Si la columna parece de fechas, por su tipo o porque lo son todos sus ejemplos. */
export function esDeFechas(columna: InfoColumna | undefined): boolean {
  if (!columna) return false;
  if (columna.tipo.startsWith("Date")) return true;
  return columna.ejemplos.length > 0 && columna.ejemplos.every((ejemplo) => FECHA.test(ejemplo));
}
