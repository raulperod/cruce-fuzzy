/** Espejo de los esquemas pydantic del backend. */

export type Ranura = "a" | "b";

/** Qué trabajo sube a las ranuras A y B, o al base (`TrabajoRanuras` y `TrabajoBase`
 * en `modelos/archivos.py`): para el registro de actividad, que no lo sabe de otra forma. */
export type TrabajoRanuras = "cruzar" | "duplicados" | "comparar" | "limpiar" | "reglas" | "revisar";
export type TrabajoBase = "consolidar" | "separar";

export type Algoritmo =
  | "ratio"
  | "partial_ratio"
  | "token_sort_ratio"
  | "token_set_ratio"
  | "WRatio";

export interface InfoColumna {
  nombre: string;
  tipo: string;
  no_nulos: number;
  /** Valores distintos; aproximado en archivos de más de 100 000 filas. */
  unicos: number;
  unicos_exactos: boolean;
  ejemplos: string[];
}

export interface VistaPreviaArchivo {
  columnas: string[];
  filas: (string | null)[][];
}

export interface InfoArchivo {
  ranura: Ranura;
  nombre_mostrado: string;
  formato: string;
  tamano_bytes: number;
  filas: number;
  columnas: InfoColumna[];
  vista_previa: VistaPreviaArchivo;
  hojas: string[];
  hoja_activa: string | null;
  codificacion: string | null;
  delimitador: string | null;
  /** En qué fila del archivo están los nombres, desde 1. */
  fila_cabecera: number;
  avisos: string[];
}

/** Otra hoja u otra fila de nombres. Con otra hoja y sin fila, el servidor la propone. */
export type CambioHoja = { hoja: string } | { fila_cabecera: number };

/** Las primeras filas tal como están en el archivo. */
export interface PrimerasFilas {
  filas: (string | null)[][];
  columnas_fuera: number;
  fila_cabecera: number;
}

export interface PerfilColumna {
  nombre: string;
  tipo: string;
  total: number;
  no_nulos: number;
  vacios: number;
  unicos: number;
  longitud_media: number;
  ejemplos: string[];
}

/** Una abreviatura de quien usa la aplicación y lo que significa. */
export interface Equivalencia {
  abreviatura: string;
  significado: string;
}

export interface OpcionesNormalizacion {
  minusculas: boolean;
  quitar_acentos: boolean;
  colapsar_espacios: boolean;
  quitar_puntuacion: boolean;
  abreviaturas: boolean;
  equivalencias: Equivalencia[];
}

export type ClaveLimpieza = Exclude<keyof OpcionesNormalizacion, "equivalencias">;

/** Cuánto cuenta un dato frente al principal. */
export type Importancia = "baja" | "media" | "alta";

/** Un dato que se compara además del principal: de 1 a 4 columnas por lado. */
export interface OtroDato {
  columnas_a: string[];
  columnas_b: string[];
  importancia: Importancia;
}

export interface SolicitudCruce {
  columna_a: string;
  columna_b: string;
  /** Las que se unen a la principal, para lo que viene en partes. */
  unir_a: string[];
  unir_b: string[];
  otros_datos: OtroDato[];
  /** Las dos o ninguna: sólo cruzan las filas con el mismo dato en ellas. */
  columna_exacta_a: string | null;
  columna_exacta_b: string | null;
  umbral: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
  permitir_multiples: boolean;
}

export interface RespuestaLanzamiento {
  id_tarea: string;
  estado: string;
  unicos_a: number;
  unicos_b: number;
  segundos_estimados: number;
  aviso: string | null;
}

export interface Progreso {
  id_tarea: string;
  estado: "pendiente" | "ejecutando" | "completado" | "error";
  fase: string;
  procesadas: number;
  totales: number;
  porcentaje: number;
  segundos_transcurridos: number;
  segundos_restantes: number | null;
  codigo_error: string | null;
  mensaje_error: string | null;
}

export interface ResumenCruce {
  filas_a: number;
  filas_b: number;
  cruzadas: number;
  sin_cruce: number;
  /** Cruzadas por menos de 10 puntos sobre el umbral. */
  dudosas: number;
  porcentaje_cruce: number;
  unicos_a: number;
  unicos_b: number;
  unicos_normalizados_a: number;
  unicos_normalizados_b: number;
  vacios_a: number;
  vacios_b: number;
  comparaciones: number;
  desplazadas_uno_a_uno: number;
  /** Con columna exacta: filas sin dato en ella, que por eso no cruzan. */
  sin_exacta_a: number;
  sin_exacta_b: number;
  segundos_preparacion: number;
  segundos_comparacion: number;
  segundos_resolucion: number;
  segundos_total: number;
}

export type FiltroEstado = "TODOS" | "CRUZADO" | "DUDOSO" | "SIN_CRUCE" | "REVISADO" | "INCOMPLETO";

/** Lo que una persona decidió sobre una fila de A del cruce. */
export interface Decision {
  indice_a: number;
  accion: "confirmar" | "usar" | "quitar";
  /** La fila de B elegida; sólo con «usar». */
  indice_b: number | null;
}

/** Cómo va el resultado con las decisiones. Las dudosas y las incompletas son las del
 *  programa. */
export interface ConteosCruce {
  cruzadas: number;
  sin_cruce: number;
  dudosas: number;
  dudosas_revisadas: number;
  /** Cruzadas sin poder comparar todos los datos. */
  incompletas: number;
  revisadas: number;
}

export interface CandidatoSalida {
  indice_b: number;
  valor: string;
  puntuacion: number;
  /** Como en `DetalleFilaPrevia`. */
  parecidos: (number | null)[] | null;
  celdas: (string | null)[];
  exacto: string | null;
  situacion_exacta: "igual" | "distinto" | "sin_dato" | null;
  /** El valor de otra fila de A que ya la tiene de pareja. */
  usada_por: string | null;
  /** Cuál es esa fila de A. */
  usada_por_fila: number | null;
}

export interface RespuestaCandidatos {
  valor_a: string;
  exacto_a: string | null;
  celdas_a: (string | null)[];
  actual: CandidatoSalida | null;
  candidatos: CandidatoSalida[];
  hay_mas: boolean;
  /** Cómo se hizo el cruce, aunque después se moviera el interruptor del paso 3. */
  uno_a_uno: boolean;
}

export interface DetalleFilaPrevia {
  indice_a: number;
  /** Lo decidido a mano: el valor de REVISION en el archivo, o nulo. */
  revision: string | null;
  /** Otra fila de A se cruzó con la misma fila de B. */
  repetido: boolean;
  /** Sólo en las filas sin cruce: lo más parecido que había en B. */
  candidato: string | null;
  puntuacion_candidato: number | null;
  /** Con columna exacta, por qué no cruzó la fila; nulo si no fue por ella. */
  motivo: "sin_dato_a" | "sin_dato_b" | "exacto_distinto" | null;
  /** Los dos valores, sólo con «exacto_distinto». */
  exacto_a: string | null;
  exacto_b: string | null;
  /** Comparando varios datos, el parecido de cada uno con su pareja, el principal
   *  primero; nulo dentro de la lista, el que faltó. Sin pareja, nulo entero. */
  parecidos: (number | null)[] | null;
}

export interface RespuestaVistaPrevia {
  columnas: string[];
  filas: (string | null)[][];
  total: number;
  detalles: DetalleFilaPrevia[];
  umbral: number;
  /** Sólo en el cruce. */
  conteos: ConteosCruce | null;
}

/** Una tarea puesta en cola (`RespuestaLanzamientoTarea`): un trabajo o una
 *  descarga generada en segundo plano. Se sigue con su progreso; el resultado de
 *  una descarga generada es la `RespuestaSalida` de siempre. */
export interface RespuestaLanzamientoTarea {
  id_tarea: string;
  estado: string;
}

export interface RespuestaSalida {
  id_descarga: string;
  nombre_archivo: string;
  bytes: number;
  filas: number;
  segundos: number;
  /** Algo del archivo original que éste no lleva. */
  aviso: string | null;
}

export interface ClaseDeAbreviaturas {
  nombre: string;
  palabras: { significado: string; abreviaturas: string[] }[];
}

export interface InfoAlgoritmo {
  nombre: Algoritmo;
  descripcion: string;
}

export interface RespuestaSesion {
  identificador: string;
  expira_en_minutos: number;
}
