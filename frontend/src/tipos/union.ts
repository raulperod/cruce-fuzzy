/** Espejo de `backend/modelos/union.py`. */

export interface ColumnaPlan {
  nombre: string;
  en_todos: boolean;
  faltan_en: string[];
  convertida_a_texto: boolean;
  motivo: string | null;
}

export interface ChoqueColumnas {
  archivo: string;
  columnas: string[];
}

export interface RespuestaPlanUnion {
  columnas: ColumnaPlan[];
  chocan: ChoqueColumnas[];
  admite_formato: boolean;
}

export interface ResumenUnion {
  archivos: { nombre: string; filas: number }[];
  filas: number;
  columnas: number;
  faltan: { columna: string; faltan_en: string[] }[];
  convertidas: { columna: string; motivo: string }[];
  chocan: ChoqueColumnas[];
  admite_formato: boolean;
  segundos: number;
}

/** Qué se descarga: el primer libro con todas las filas, o sólo los datos. */
export type FormatoUnion = "formato" | "xlsx" | "csv";
