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

/** Qué lleva el archivo descargado. Sólo las dos últimas miran la regla y las decisiones. */
export type FilasSalida = "duplicados" | "todas" | "depurado" | "quitadas";

/** Qué fila se conserva en cada grupo al depurar. */
export type ReglaConservar = "completa" | "primera" | "ultima" | "reciente";

/** Lo que una persona decidió sobre un grupo; `todas`: no son duplicados. */
export interface DecisionGrupo {
  grupo: number;
  conservar: number[];
  todas: boolean;
}

/** Con qué se calcula qué filas se conservan. */
export interface Depuracion {
  regla: ReglaConservar;
  columna_fecha: string | null;
  decisiones: DecisionGrupo[];
}

export interface DetalleFilaDuplicada {
  fila: number;
  grupo: number;
  conserva: boolean;
  decidido: boolean;
}

export interface ConteosDepuracion {
  quitadas: number;
  quedan: number;
  /** Grupos por revisar que nadie ha decidido: conservan todas sus filas. */
  pendientes: number;
  decididos: number;
  sin_fecha: number;
}

export interface VistaPreviaDuplicados {
  columnas: string[];
  filas: (string | null)[][];
  total: number;
  umbral: number;
  detalles: DetalleFilaDuplicada[];
  conteos: ConteosDepuracion;
  /** El próximo grupo por revisar, después del pedido. */
  siguiente: number | null;
  /** Al pedir un grupo, la fila que elige la regla; puede no venir en esta página. */
  propuesta: number | null;
  /** La misma, con el número que se ve en Excel. */
  fila_propuesta: number | null;
}
