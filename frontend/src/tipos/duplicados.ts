/** Espejo de `backend/modelos/duplicados.py`. */

import type { Algoritmo, OpcionesNormalizacion } from "./api";

export interface SolicitudDuplicados {
  columna: string;
  columna_exacta: string | null;
  umbral: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
}

export interface RespuestaLanzamientoDuplicados {
  id_tarea: string;
  estado: string;
  unicos: number;
  segundos_estimados: number;
  aviso: string | null;
}

export interface ResumenDuplicados {
  filas: number;
  grupos: number;
  filas_en_grupos: number;
  filas_sin_dato: number;
  grupos_revisar: number;
  grupos_grandes: number;
  mayor_grupo: number;
  unicos: number;
  comparaciones: number;
  segundos_total: number;
  umbral: number;
  columna_exacta: boolean;
}

/** Qué grupos se ven en la vista previa. */
export type FiltroDuplicados = "todos" | "revisar";

/** Qué filas lleva el archivo descargado. */
export type FilasSalida = "duplicados" | "todas";
