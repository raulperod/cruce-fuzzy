/** Espejo de `backend/modelos/limpieza.py`. */

import type { RespuestaSalida } from "./api";

export type MayusculasLimpieza = "sin_cambio" | "mayusculas" | "minusculas" | "titulo";

export interface ColumnaLimpiable {
  nombre: string;
  limpiable: boolean;
  /** Por qué no se puede limpiar («es de números»); nulo si es de texto. */
  motivo: string | null;
}

export interface RespuestaColumnasLimpieza {
  columnas: ColumnaLimpiable[];
  /** Un .xls antiguo se entrega como .xlsx de datos, sin el formato original. */
  sale_sin_formato: boolean;
}

/** Lo que se hace con una columna. */
export interface OpcionesLimpieza {
  espacios: boolean;
  mayusculas: MayusculasLimpieza;
  quitar_acentos: boolean;
  /** Sólo cuenta si se quitan los acentos. */
  conservar_enie: boolean;
}

export interface ColumnaSolicitada extends OpcionesLimpieza {
  nombre: string;
}

export interface SolicitudLimpieza {
  columnas: ColumnaSolicitada[];
  /** Para un .xlsx: «copia» conserva el formato; «datos», sólo los datos (sin el
   *  tope de celdas de la copia). En un .csv o un .xls no cambia nada. */
  formato?: "copia" | "datos";
}

export interface EjemploLimpieza {
  antes: string;
  /** Nulo: la celda queda vacía. */
  despues: string | null;
}

export interface ResumenColumnaSalida {
  nombre: string;
  cambian: number;
  quedan_vacias: number;
  ejemplos: EjemploLimpieza[];
}

export interface RespuestaVistaPreviaLimpieza {
  columnas: ResumenColumnaSalida[];
  total_cambian: number;
}

export interface RespuestaResultadoLimpieza extends RespuestaSalida {
  escritas: number;
  /** Celdas con fórmula, que no se tocan. */
  con_formula: number;
  /** Celdas que ya no contenían el texto revisado. */
  no_coinciden: number;
}
