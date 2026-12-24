/** Espejo de `backend/modelos/revision.py`. */

export type TipoRevision = "curp" | "rfc" | "fecha" | "correo" | "telefono" | "cp";
/** `error`, lo que no puede ser correcto; `confirmar`, lo raro pero a veces legítimo. */
export type Nivel = "error" | "confirmar";

export interface OpcionesRevision {
  revision: TipoRevision | null;
  obligatoria: boolean;
  sin_repetir: boolean;
  /** AAAA-MM-DD; sólo en las fechas, y los dos extremos entran. */
  desde: string | null;
  hasta: string | null;
  permitir_futuras: boolean;
}

export interface ColumnaRevision extends OpcionesRevision {
  nombre: string;
}

/** Con qué columnas de la misma fila se compara la CURP. */
export interface Comparacion {
  curp: string | null;
  nacimiento: string | null;
  sexo: string | null;
  rfc: string | null;
  nombre: string | null;
  paterno: string | null;
  materno: string | null;
}

export interface ColumnaPropuesta extends ColumnaRevision {
  ejemplos: string[];
}

export interface RespuestaColumnasRevision {
  columnas: ColumnaPropuesta[];
  comparacion: Comparacion | null;
  /** Si se puede descargar el libro marcado y, si no, por qué. */
  copia: boolean;
  motivo_sin_copia: string | null;
}

export interface SolicitudRevision {
  columnas: ColumnaRevision[];
  comparacion: Comparacion | null;
}

export interface ResumenRevision {
  filas: number;
  filas_con_problema: number;
  errores: number;
  por_confirmar: number;
  avisos: string[];
  columnas: { nombre: string; errores: number; por_confirmar: number }[];
  motivos: { motivo: string; texto: string; nivel: Nivel; cuantos: number }[];
}

export interface FiltroProblemas {
  nivel: Nivel | null;
  columna: string | null;
  motivo: string | null;
}

export interface Problema {
  /** Como se ve en Excel: la 1 es la cabecera. */
  fila: number;
  columna: string;
  otra_columna: string | null;
  /** Nulo si la celda está vacía. */
  valor: string | null;
  nivel: Nivel;
  motivo: string;
  texto: string;
}

export interface RespuestaProblemas {
  total: number;
  filas: Problema[];
}

/** `copia`: el libro con las celdas en color; `lista`: sólo las hojas del informe. */
export type SalidaRevision = "copia" | "lista";
