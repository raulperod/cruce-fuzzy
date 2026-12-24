/** Espejo de `backend/modelos/actividad.py` (la consulta del registro de
 *  actividad) y, en un solo sitio, los textos en español de cada `tipo` de
 *  apunte (`backend/servicios/actividad.py`, `CLAVES_DETALLE`).
 *
 *  Si el servidor añade un tipo, hay que añadirlo aquí: `TIPOS_ACTIVIDAD` es un
 *  `Record` sobre `TipoActividad`, así que el compilador avisa de lo que falte. */

export type TipoActividad =
  | "ENTRADA"
  | "SALIDA"
  | "ENTRADA_FALLIDA"
  | "CUENTA_BLOQUEADA"
  | "EQUIPO_BLOQUEADO"
  | "CONTRASENA_CAMBIADA"
  | "USUARIO_ALTA"
  | "USUARIO_CAMBIO"
  | "USUARIO_BAJA"
  | "USUARIO_REACTIVADO"
  | "CONTRASENA_RESTABLECIDA"
  | "USUARIO_DESBLOQUEADO"
  | "CONSOLA_ADMINISTRADOR_CREADO"
  | "CONSOLA_CONTRASENA_PUESTA"
  | "ARCHIVO_SUBIDO"
  | "RESULTADO_DESCARGADO"
  | "CONSOLIDAR_APLICAR"
  | "CONSOLIDAR_DESHACER"
  | "TRABAJO_LANZADO"
  | "TRABAJO_TERMINADO"
  | "SESION_BORRADA"
  | "SESION_CADUCADA"
  | "PURGA"
  | "ACTIVIDAD_EXPORTADA";

export type TrabajoActividad =
  | "cruzar"
  | "consolidar"
  | "separar"
  | "duplicados"
  | "comparar"
  | "unir"
  | "limpiar"
  | "reglas"
  | "revisar";

export type ResultadoActividad = "bien" | "fallo" | "cancelado";

export interface ApunteActividad {
  id: number;
  /** ISO 8601 en UTC: se muestra en la hora local del navegador. */
  fecha: string;
  usuario: string;
  /** El nombre actual de esa cuenta, o vacío (`sistema`, `consola`, una que ya no existe). */
  nombre: string;
  ip: string;
  /** Un `TipoActividad`; `string` por si el servidor es más nuevo que la interfaz. */
  tipo: string;
  trabajo: string;
  sesion: string;
  detalle: Record<string, unknown>;
  resultado: ResultadoActividad;
}

/** La zona horaria del servidor: los días de los filtros son los suyos. */
export interface ZonaServidor {
  nombre: string;
  desplazamiento: string;
}

export interface PaginaActividad {
  apuntes: ApunteActividad[];
  /** El `antes_de` de la página siguiente, o `null` si ésta es la última. */
  siguiente: number | null;
  zona: ZonaServidor;
}

export interface IntegridadActividad {
  integra: boolean;
  comprobados: number;
  desde: string | null;
  problema: string | null;
  aviso: string | null;
  /** Dónde se rompe la cadena: el primer apunte que falta o, si no falta
   *  ninguno, el que no cuadra. `null` si es íntegra. */
  apunte: number | null;
}

/** Los filtros del listado y del CSV. Las fechas, `AAAA-MM-DD` en la hora del
 *  servidor; `hasta` incluye ese día entero. Vacío es no filtrar. */
export interface FiltrosActividad {
  usuario: string;
  tipo: string;
  trabajo: string;
  desde: string;
  hasta: string;
}

export const FILTROS_VACIOS: FiltrosActividad = {
  usuario: "",
  tipo: "",
  trabajo: "",
  desde: "",
  hasta: "",
};

export type GrupoActividad =
  | "Acceso"
  | "Administración"
  | "Consola del servidor"
  | "Archivos"
  | "Consolidar"
  | "Trabajos"
  | "Sesión de trabajo"
  | "Registro";

/** Qué es cada apunte, en español, y en qué grupo se ofrece en el filtro. */
export const TIPOS_ACTIVIDAD: Record<TipoActividad, { texto: string; grupo: GrupoActividad }> = {
  ENTRADA: { texto: "Entró en la aplicación", grupo: "Acceso" },
  SALIDA: { texto: "Salió de la aplicación", grupo: "Acceso" },
  ENTRADA_FALLIDA: { texto: "Intento de entrada fallido", grupo: "Acceso" },
  CUENTA_BLOQUEADA: { texto: "Cuenta bloqueada por intentos fallidos", grupo: "Acceso" },
  EQUIPO_BLOQUEADO: {
    texto: "Equipo bloqueado por intentos fallidos con cualquier usuario",
    grupo: "Acceso",
  },
  CONTRASENA_CAMBIADA: { texto: "Cambió su contraseña", grupo: "Acceso" },
  USUARIO_ALTA: { texto: "Dio de alta a una persona", grupo: "Administración" },
  USUARIO_CAMBIO: { texto: "Cambió los datos de una persona", grupo: "Administración" },
  USUARIO_BAJA: { texto: "Desactivó a una persona", grupo: "Administración" },
  USUARIO_REACTIVADO: { texto: "Reactivó a una persona", grupo: "Administración" },
  CONTRASENA_RESTABLECIDA: {
    texto: "Restableció la contraseña de una persona",
    grupo: "Administración",
  },
  USUARIO_DESBLOQUEADO: { texto: "Desbloqueó la cuenta de una persona", grupo: "Administración" },
  CONSOLA_ADMINISTRADOR_CREADO: {
    texto: "Creó un administrador desde la consola",
    grupo: "Consola del servidor",
  },
  CONSOLA_CONTRASENA_PUESTA: {
    texto: "Puso una contraseña desde la consola",
    grupo: "Consola del servidor",
  },
  ARCHIVO_SUBIDO: { texto: "Subió un archivo", grupo: "Archivos" },
  RESULTADO_DESCARGADO: { texto: "Descargó un resultado", grupo: "Archivos" },
  CONSOLIDAR_APLICAR: { texto: "Aplicó cambios al archivo base", grupo: "Consolidar" },
  CONSOLIDAR_DESHACER: { texto: "Deshizo la última consolidación", grupo: "Consolidar" },
  TRABAJO_LANZADO: { texto: "Lanzó un trabajo", grupo: "Trabajos" },
  TRABAJO_TERMINADO: { texto: "Terminó un trabajo", grupo: "Trabajos" },
  SESION_BORRADA: { texto: "Se borraron los archivos de un trabajo", grupo: "Sesión de trabajo" },
  SESION_CADUCADA: {
    texto: "Caducó un trabajo sin uso y se borraron sus archivos",
    grupo: "Sesión de trabajo",
  },
  PURGA: { texto: "Se borraron los apuntes más antiguos", grupo: "Registro" },
  ACTIVIDAD_EXPORTADA: { texto: "Descargó el registro de actividad", grupo: "Registro" },
};

/** El texto de un tipo; uno desconocido (un servidor más nuevo) sale tal cual. */
export function textoTipo(tipo: string): string {
  return (TIPOS_ACTIVIDAD as Record<string, { texto: string } | undefined>)[tipo]?.texto ?? tipo;
}

export const TRABAJOS_ACTIVIDAD: Record<TrabajoActividad, string> = {
  cruzar: "Cruzar",
  consolidar: "Consolidar",
  separar: "Separar",
  duplicados: "Duplicados",
  comparar: "Comparar",
  unir: "Unir",
  limpiar: "Limpiar",
  reglas: "Reglas de captura",
  revisar: "Revisar",
};

export function textoTrabajo(trabajo: string): string {
  return (TRABAJOS_ACTIVIDAD as Record<string, string | undefined>)[trabajo] ?? trabajo;
}

export const RESULTADOS_ACTIVIDAD: Record<
  ResultadoActividad,
  { texto: string; tono: "exito" | "fallo" | "neutro" }
> = {
  bien: { texto: "Bien", tono: "exito" },
  fallo: { texto: "Fallo", tono: "fallo" },
  cancelado: { texto: "Cancelado", tono: "neutro" },
};

/** Las cuentas que no son personas: lo automático y la consola del servidor. */
export const AUTORES_ESPECIALES: Record<string, string> = {
  sistema: "El sistema (automático)",
  consola: "La consola del servidor",
};

/** Cómo se lee cada cifra u opción del `detalle`. Lo que no esté aquí se
 *  muestra con su clave, para no esconder nada. */
export const ETIQUETAS_DETALLE: Record<string, string> = {
  filas: "filas",
  columnas: "columnas",
  bytes: "tamaño",
  celdas: "celdas",
  cambios: "cambios",
  grupos: "grupos",
  coincidencias: "coincidencias",
  datos_comparados: "datos comparados",
  sin_coincidencia: "sin coincidencia",
  duplicados: "duplicados",
  anadidas: "filas añadidas",
  quitadas: "filas quitadas",
  excluidos: "excluidos",
  conflictos: "conflictos",
  decisiones: "decididas a mano",
  archivos_generados: "archivos generados",
  columnas_cambiadas_cuenta: "columnas con cambios",
  umbral: "umbral",
  algoritmo: "algoritmo",
  formato: "formato",
  ranura: "como",
  minutos: "minutos de bloqueo",
  borrados: "apuntes borrados",
  hasta: "hasta",
  desde: "desde",
  fase: "fase",
  motivo: "motivo",
};

/** Los `formato` que no se leen solos. Los demás (`xlsx`, `csv`…) se muestran tal cual. */
export const FORMATOS: Record<string, string> = {
  xlsx_datos: "xlsx, sólo los datos (sin el formato original)",
};

/** Las ranuras de `ARCHIVO_SUBIDO` (un código del registro, no la interna). */
export const RANURAS: Record<string, string> = {
  a: "archivo A",
  b: "archivo B",
  base: "archivo base",
  devuelto: "archivo devuelto",
  unir: "archivo para unir",
};

/** Las fases de los dos apuntes de una consolidación. */
export const FASES: Record<string, string> = {
  inicio: "antes de escribir",
  final: "al terminar",
};

/** El `motivo` de un apunte: o un código propio del registro (`SALIDA`,
 *  `TERMINAR`, `BAJA`) o el código de error con el que falló (todos los de
 *  `backend/errores.py`, más `ERROR_INTERNO`). Uno que no esté aquí (un
 *  servidor más nuevo) se muestra tal cual. */
export const MOTIVOS: Record<string, string> = {
  SALIDA: "al salir",
  TERMINAR: "con «Terminar y borrar»",
  BAJA: "al desactivar a su dueño",
  ERROR_INTERNO: "por un error interno",
  ACCESO_DENEGADO: "sin permiso",
  ARCHIVO_CORRUPTO: "el archivo está dañado o no se pudo leer",
  ARCHIVO_DEMASIADO_GRANDE: "el archivo es demasiado grande",
  ARCHIVO_NO_GUARDADO: "no se pudo guardar en el servidor",
  ARCHIVO_VACIO: "el archivo está vacío",
  BASE_DE_OTRA_VERSION: "la base de usuarios es de otra versión",
  CAMBIO_DE_CONTRASENA_PENDIENTE: "tenía pendiente cambiar la contraseña",
  COLUMNA_INEXISTENTE: "falta una columna",
  COLUMNA_SIN_DATOS: "una columna está vacía",
  CONEXION_NO_SEGURA: "conexión no segura",
  CONFIGURACION_INVALIDA: "la configuración no es válida",
  CONSOLIDACION_EN_CURSO: "se estaba aplicando la consolidación",
  CONTRASENA_NO_VALIDA: "la contraseña nueva no cumple las reglas",
  CREDENCIALES_INCORRECTAS: "usuario o contraseña incorrectos",
  CRUCE_EN_CURSO: "había otro trabajo en marcha",
  CUENTA_BLOQUEADA: "cuenta bloqueada",
  DEMASIADAS_CELDAS: "demasiadas celdas para copiar el libro",
  DEMASIADAS_COLUMNAS: "demasiadas columnas",
  DEMASIADAS_FILAS: "demasiadas filas",
  DEMASIADAS_SESIONES: "demasiados trabajos abiertos en el servidor",
  DEMASIADAS_SESIONES_PROPIAS: "demasiados trabajos abiertos por la persona",
  DEMASIADOS_INTENTOS: "demasiados intentos fallidos desde el equipo",
  EXPORTACION_DEMASIADO_GRANDE: "el resultado no cabe en una descarga",
  FORMATO_NO_SOPORTADO: "formato de archivo no admitido",
  HOJA_INEXISTENTE: "falta la hoja elegida",
  NO_AUTENTICADO: "sin entrar",
  ORIGEN_NO_PERMITIDO: "petición desde otra página",
  RECURSO_NO_ENCONTRADO: "no se encontró lo pedido",
  RESULTADO_CADUCADO: "el resultado había caducado",
  SERVIDOR_OCUPADO: "servidor ocupado",
  SESION_NO_ENCONTRADA: "el trabajo ya no existía",
  SIN_ADMINISTRADOR: "no hay administrador",
  TAREA_CANCELADA: "cancelado",
  ULTIMO_ADMINISTRADOR: "es el último administrador",
  USUARIO_NO_VALIDO: "nombre de usuario no válido",
  USUARIO_YA_EXISTE: "el usuario ya existe",
};

/** Los campos de una cuenta que pueden salir en `cambios` de la administración. */
export const CAMPOS_CUENTA: Record<string, string> = {
  nombre: "nombre",
  papel: "papel",
  activo: "activo",
};
