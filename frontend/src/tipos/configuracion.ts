/** Espejo de `backend/modelos/configuracion.py`: el archivo de configuración
 *  guardada y la respuesta de «resolver». */

import type { ReglaConservar } from "./duplicados";
import type { Algoritmo, OpcionesNormalizacion, OtroDato } from "./api";
import type { OpcionesClave, Pareja } from "./consolidacion";
import type { OpcionesLimpieza } from "./limpieza";
import type { SolicitudRevision } from "./revision";
import type { Regla } from "./reglas";

export type Tarea = "cruce" | "consolidar" | "separar" | "duplicados" | "comparar" | "limpiar" | "reglas" | "revisar";

export interface ConfiguracionCruce {
  columna_a: string;
  columna_b: string;
  /** Un archivo de configuración anterior no los lleva: se compara un solo dato. */
  unir_a?: string[];
  unir_b?: string[];
  otros_datos?: OtroDato[];
  /** Las dos o ninguna; sin ellas, no van en el archivo. */
  columna_exacta_a?: string;
  columna_exacta_b?: string;
  umbral: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
  permitir_multiples: boolean;
  salida_a: string[];
  salida_b: string[];
}

export interface ConfiguracionConsolidar {
  columna_clave_base: string;
  columna_clave_aportacion: string;
  opciones_clave: OpcionesClave;
  parejas: Pareja[];
  permitir_borrado: boolean;
  aplicar_a_clave_repetida_base: boolean;
}

/** Las reglas de captura guardadas. Sin contraseña: sólo la casilla de proteger. */
export interface ConfiguracionReglas {
  reglas: Regla[];
  columnas_captura: string[];
  proteger: boolean;
}

export interface ConfiguracionSeparar {
  columnas: string[];
  /** Un archivo de configuración anterior no la lleva. */
  reglas?: ConfiguracionReglas;
}

export interface ConfiguracionDuplicados {
  columna: string;
  /** Sin ella, el campo no va en el archivo. */
  columna_exacta?: string;
  /** Un archivo de configuración anterior no la lleva: «la más completa». */
  regla?: ReglaConservar;
  /** Sólo con «la más reciente». */
  columna_fecha?: string;
  umbral: number;
  algoritmo: Algoritmo;
  normalizacion: OpcionesNormalizacion;
}

export interface ConfiguracionComparar {
  columna_clave_original: string;
  columna_clave_nueva: string;
  opciones_clave: OpcionesClave;
  /** Las excluidas, no las incluidas: una columna nueva se compara sola. */
  columnas_excluidas: string[];
}

export interface ColumnaConfigLimpiar extends OpcionesLimpieza {
  nombre: string;
}

export interface ConfiguracionLimpiar {
  columnas: ColumnaConfigLimpiar[];
}

export interface ArchivoConfiguracion {
  formato: "crucefuzzy-configuracion";
  version: 1;
  tarea: Tarea;
  nombre?: string;
  /** AAAA-MM-DD */
  guardada?: string;
  cruce?: ConfiguracionCruce;
  consolidar?: ConfiguracionConsolidar;
  separar?: ConfiguracionSeparar;
  duplicados?: ConfiguracionDuplicados;
  comparar?: ConfiguracionComparar;
  limpiar?: ConfiguracionLimpiar;
  reglas?: ConfiguracionReglas;
  revisar?: SolicitudRevision;
}

export type EstadoColumna = "encontrada" | "sugerida" | "ausente" | "pendiente";

export interface ColumnaResuelta {
  campo: string;
  indice: number | null;
  guardada: string;
  estado: EstadoColumna;
  columna: string | null;
  /** 0-100; sólo en las sugeridas. */
  parecido: number | null;
}

export interface RespuestaResolver {
  tarea: Tarea;
  nombre: string | null;
  opciones: Record<string, unknown>;
  columnas: ColumnaResuelta[];
}

/** La configuración que se está usando en un asistente. Vive en su estado,
 *  así que se guarda con él en `sessionStorage` y sobrevive a una recarga. */
export interface ConfiguracionEnUso {
  nombre: string;
  archivo: ArchivoConfiguracion;
  columnas: ColumnaResuelta[];
  /** Claves (`claveCampo`) de las sugeridas que la persona ya confirmó. */
  confirmadas: string[];
}
