/** Espejo de `backend/modelos/reglas.py`: las reglas de captura que se escriben
 *  como validaciones de datos de Excel. Sólo nombres de columnas, opciones y
 *  textos de aviso; nunca datos del archivo. */

export type OperadorValor =
  | "entre"
  | "mayor_que"
  | "menor_que"
  | "mayor_o_igual"
  | "menor_o_igual"
  | "igual_a";

export type TipoValor = "lista" | "entero" | "decimal" | "fecha" | "hora";

export type OperadorCondicion = "igual_a" | "distinto_de" | "vacia" | "no_vacia";

export type EfectoDependencia = "solo_si" | "no_si" | "obligatoria_si";

export type CombinarCondiciones = "todas" | "alguna";

/** Las 18 tramas de Excel, con el nombre que usa el servidor. */
export type Trama =
  | "solida"
  | "gris_75"
  | "gris_50"
  | "gris_25"
  | "gris_12"
  | "gris_6"
  | "horizontal_gruesa"
  | "vertical_gruesa"
  | "diagonal_baja_gruesa"
  | "diagonal_sube_gruesa"
  | "cuadricula_gruesa"
  | "enrejado_grueso"
  | "horizontal_fina"
  | "vertical_fina"
  | "diagonal_baja_fina"
  | "diagonal_sube_fina"
  | "cuadricula_fina"
  | "enrejado_fino";

/** La marca de campo pendiente admite además «ninguna» (sin marca). */
export type TramaPendiente = "ninguna" | Trama;

/** Cómo se llama cada trama en la interfaz, en el orden en que se ofrecen. */
export const NOMBRES_TRAMA: Record<TramaPendiente, string> = {
  ninguna: "Sin marca",
  solida: "Sólido",
  gris_75: "Gris 75 %",
  gris_50: "Gris 50 %",
  gris_25: "Gris 25 %",
  gris_12: "Gris 12,5 %",
  gris_6: "Gris 6,25 %",
  horizontal_gruesa: "Horizontal gruesa",
  vertical_gruesa: "Vertical gruesa",
  diagonal_baja_gruesa: "Diagonal hacia abajo gruesa",
  diagonal_sube_gruesa: "Diagonal hacia arriba gruesa",
  cuadricula_gruesa: "Cuadrícula gruesa",
  enrejado_grueso: "Enrejado grueso",
  horizontal_fina: "Horizontal fina",
  vertical_fina: "Vertical fina",
  diagonal_baja_fina: "Diagonal hacia abajo fina",
  diagonal_sube_fina: "Diagonal hacia arriba fina",
  cuadricula_fina: "Cuadrícula fina",
  enrejado_fino: "Enrejado fino",
};

/** Avisos, colores y tramas con que Excel enseña la regla. */
export interface Presentacion {
  /** Hasta 32 caracteres (el límite de Excel). */
  titulo_error: string;
  /** Hasta 225. */
  mensaje_error: string;
  /** Hasta 32. */
  titulo_ayuda: string;
  /** Hasta 255. */
  mensaje_ayuda: string;
  /** `#RRGGBB`: el fondo de la celda bloqueada. */
  color_bloqueada: string;
  /** `#RRGGBB`: el fondo de la celda con error. */
  color_error: string;
  trama_error: Trama;
  /** `#RRGGBB` (no cuenta con la trama sólida). */
  color_trama_error: string;
  trama_bloqueada: Trama;
  color_trama_bloqueada: string;
  /** La marca del campo pendiente: se ve mientras la celda está vacía. */
  trama_pendiente: TramaPendiente;
  color_trama_pendiente: string;
  color_pendiente: string;
}

export const LIMITES_PRESENTACION = {
  titulo_error: 32,
  mensaje_error: 225,
  titulo_ayuda: 32,
  mensaje_ayuda: 255,
} as const;

export const PRESENTACION_INICIAL: Presentacion = {
  titulo_error: "",
  mensaje_error: "",
  titulo_ayuda: "",
  mensaje_ayuda: "",
  color_bloqueada: "#D9D9D9",
  color_error: "#FF9999",
  trama_error: "solida",
  color_trama_error: "#C00000",
  trama_bloqueada: "solida",
  color_trama_bloqueada: "#7F7F7F",
  trama_pendiente: "ninguna",
  color_trama_pendiente: "#A6A6A6",
  color_pendiente: "#FFFFFF",
};

export interface ReglaValores {
  clase: "valores";
  columna: string;
  tipo: TipoValor;
  /** Sólo con `tipo: "lista"`. */
  valores?: string[] | null;
  /** Con los demás tipos. */
  operador?: OperadorValor | null;
  /** Entero o decimal como texto; fecha `AAAA-MM-DD`; hora `HH:MM`. */
  valor_1?: string | null;
  /** Sólo con el operador «entre». */
  valor_2?: string | null;
  presentacion: Presentacion;
}

export interface Condicion {
  /** Otra columna del archivo, nunca la de la regla. */
  columna: string;
  operador: OperadorCondicion;
  /** Sólo con `igual_a` y `distinto_de`; con los demás no va. */
  valor?: string | null;
}

export interface ReglaDependencia {
  clase: "dependencia";
  columna: string;
  efecto: EfectoDependencia;
  condiciones: Condicion[];
  combinar: CombinarCondiciones;
  presentacion: Presentacion;
}

export type Regla = ReglaValores | ReglaDependencia;

/** Lo que se pide al revisar y al generar. */
export interface OpcionesReglas {
  reglas: Regla[];
  columnas_captura: string[];
  proteger: boolean;
  /** Sólo viaja en la petición de generar. NUNCA se guarda en el estado
   *  persistido, ni en la configuración guardada, ni en un registro. */
  contrasena?: string | null;
}

export interface RespuestaColumnasReglas {
  columnas: string[];
  filas: number;
  /** Un .csv o un .xls se entrega como .xlsx de datos, sin formato original. */
  sale_sin_formato: boolean;
}

export interface RespuestaRevisarReglas {
  reglas: number;
  columnas_con_reglas: number;
  /** Validaciones de datos previas del libro que las nuevas reemplazan. */
  sustituidas: number;
  avisos: string[];
}
