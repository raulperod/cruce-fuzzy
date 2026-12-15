/** Espejo de `backend/modelos/comparacion.py`. */

import type { OpcionesClave } from "./consolidacion";

export interface ParColumnas {
  original: string;
  nueva: string;
}

export interface RespuestaColumnasComparacion {
  comunes: ParColumnas[];
  solo_original: string[];
  solo_nueva: string[];
  chocan: string[];
  clave_original: string | null;
  clave_nueva: string | null;
}

export interface SolicitudComparacion {
  columna_clave_original: string;
  columna_clave_nueva: string;
  opciones_clave: OpcionesClave;
  /** Nombres de la versión original que no se comparan. */
  columnas_excluidas: string[];
}

export interface IncidenciaComparacion {
  tipo: string;
  origen: string;
  cantidad: number;
  detalle: string;
}

export interface ResumenComparacion {
  filas_original: number;
  filas_nueva: number;
  emparejadas: number;
  anadidas: number;
  quitadas: number;
  filas_con_cambios: number;
  celdas_cambiadas: number;
  rellenos: number;
  borrados: number;
  modificados: number;
  cambios_por_columna: { columna: string; cantidad: number }[];
  segundos_total: number;
  solo_original: string[];
  solo_nueva: string[];
  chocan: string[];
  incidencias: IncidenciaComparacion[];
  admite_marcado: boolean;
  columnas_comparadas: number;
}

/** Qué se ve en la vista previa. */
export type VistaComparacion = "cambios" | "anadidas" | "quitadas";
