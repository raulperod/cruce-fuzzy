/** Las abreviaturas propias, sin la pantalla: qué se envía, qué se guarda y qué cuenta. */

import type { Equivalencia, OpcionesNormalizacion } from "../tipos/api";

const vacia = (equivalencia: Equivalencia) =>
  !equivalencia.abreviatura.trim() && !equivalencia.significado.trim();

/** Si dos listas dan lo mismo al comparar: una fila en blanco no cambia nada. */
export function mismasEquivalencias(una: Equivalencia[], otra: Equivalencia[]): boolean {
  const utiles = (lista: Equivalencia[]) => JSON.stringify(lista.filter((e) => !vacia(e)));
  return utiles(una) === utiles(otra);
}

/** Lo que se envía o se guarda: sin las filas que se quedaron en blanco. */
export function limpiezaSinBlancos(normalizacion: OpcionesNormalizacion): OpcionesNormalizacion {
  return {
    ...normalizacion,
    equivalencias: (normalizacion.equivalencias ?? []).filter((e) => !vacia(e)),
  };
}

/** Lo que se guarda en una configuración: sólo las completas. Con una a medias, el
 *  archivo no se podría volver a cargar. */
export function limpiezaParaGuardar(normalizacion: OpcionesNormalizacion): OpcionesNormalizacion {
  return {
    ...normalizacion,
    equivalencias: (normalizacion.equivalencias ?? []).filter(
      (e) => e.abreviatura.trim() && e.significado.trim(),
    ),
  };
}
