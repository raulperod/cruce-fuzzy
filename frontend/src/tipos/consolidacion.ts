/** Espejo de los esquemas pydantic de la consolidación. */

import type { InfoArchivo } from "./api";
import type { OpcionesReglas } from "./reglas";

export type TipoCambio = "RELLENO" | "MODIFICACION" | "BORRADO" | "CONFLICTO";
export type FiltroTipo = "TODOS" | TipoCambio;

export interface OpcionesClave {
  recortar_espacios: boolean;
  ignorar_mayusculas: boolean;
  ignorar_acentos: boolean;
  ignorar_ceros_izquierda: boolean;
}

export interface Pareja {
  destino: string;
  origen: string;
}

export interface SolicitudInforme {
  columna_clave_base: string;
  columna_clave_aportacion: string;
  parejas: Pareja[];
  opciones_clave: OpcionesClave;
  permitir_borrado: boolean;
  aplicar_a_clave_repetida_base: boolean;
}

export interface Alternativa {
  origen: string;
  valor: string;
}

export interface Cambio {
  identificador: string;
  fila_excel: number;
  clave: string;
  columna: string;
  valor_actual: string;
  valor_nuevo: string;
  tipo: TipoCambio;
  origen: string;
  alternativas: Alternativa[];
  /** Si una ronda anterior ya decidió esta celda. */
  decidido_en_version: number | null;
  decision_anterior: "aplicado" | "rechazado" | null;
}

export interface DetalleIncidencia {
  fila_excel: number;
  clave: string;
}

export interface Incidencia {
  tipo: string;
  origen: string;
  cantidad: number;
  detalle: string;
  /** Las primeras filas afectadas, acotadas por el backend. */
  detalles: DetalleIncidencia[];
}

export interface ResumenInforme {
  filas_base: number;
  aportaciones: number;
  filas_emparejadas: number;
  claves_duplicadas_base: number;
  total_cambios: number;
  rellenos: number;
  modificaciones: number;
  borrados: number;
  conflictos: number;
  filas_afectadas: number;
  incidencias: Incidencia[];
  /** Cambios sobre celdas ya decididas en rondas anteriores: parten desmarcados. */
  ya_decididos: string[];
}

export interface PaginaCambios {
  cambios: Cambio[];
  total: number;
}

export interface ResolucionConflicto {
  identificador: string;
  origen: string;
}

export interface ResultadoAplicacion {
  aplicados: number;
  /** Descartados a mano con la casilla. */
  excluidos: number;
  /** Conflictos que nadie decidió: no se aplican, pero no son una exclusión. */
  conflictos_sin_resolver: number;
  version: number;
  filas_afectadas: number;
}

export interface EntradaBitacora {
  version: number;
  aportaciones: string[];
  aplicados: number;
  momento: string;
}

export interface EstadoConsolidacion {
  base: InfoArchivo | null;
  aportaciones: InfoArchivo[];
  version: number;
  hay_informe: boolean;
  bitacora: EntradaBitacora[];
  se_puede_deshacer: boolean;
}

/** Lo que se pide al separar (y para la vista previa). Sin `reglas`, sólo reparte. */
export interface SolicitudSeparar {
  columnas: string[];
  /** Reglas de captura para cada archivo; la contraseña sólo viaja al lanzar. */
  reglas?: OpcionesReglas;
}

export interface RespuestaLanzamientoSeparar {
  id_tarea: string;
}

export interface GrupoSalida {
  /** Un valor por columna elegida: con una, [valor]; con dos, [carpeta, archivo]. */
  ruta: string[];
  filas: number;
  nombre_archivo: string;
}

/** Lo que saldría al separar, antes de generar nada. */
export interface RespuestaPreviaSeparar {
  grupos: { ruta: string[]; filas: number }[];
}

export interface RespuestaSeparar {
  id_descarga: string;
  nombre_archivo: string;
  bytes: number;
  grupos: GrupoSalida[];
  aviso: string | null;
}
