/** Cliente de la API. Traduce el envoltorio de error del backend a mensajes. */

import type { EstadoServidor } from "../tipos/estado";
import type {
  CambioHoja,
  Decision,
  FiltroEstado,
  RespuestaCandidatos,
  ClaseDeAbreviaturas,
  InfoAlgoritmo,
  InfoArchivo,
  PrimerasFilas,
  PerfilColumna,
  Progreso,
  Ranura,
  RespuestaLanzamiento,
  RespuestaLanzamientoTarea,
  RespuestaSalida,
  RespuestaSesion,
  RespuestaVistaPrevia,
  ResumenCruce,
  SolicitudCruce,
  TrabajoBase,
  TrabajoRanuras,
} from "../tipos/api";
import type {
  EstadoConsolidacion,
  FiltroTipo,
  PaginaCambios,
  ResolucionConflicto,
  ResultadoAplicacion,
  ResumenInforme,
  RespuestaLanzamientoSeparar,
  RespuestaPreviaSeparar,
  RespuestaSeparar,
  SolicitudInforme,
} from "../tipos/consolidacion";

import type {
  ContrasenaTemporalRespuesta,
  SolicitudAlta,
  SolicitudCambioContrasena,
  SolicitudEntrar,
  SolicitudModificar,
  UsuarioListado,
  YoRespuesta,
} from "../tipos/acceso";
import type {
  FiltrosActividad,
  IntegridadActividad,
  PaginaActividad,
} from "../tipos/actividad";
import type { RespuestaResolver, Tarea } from "../tipos/configuracion";
import type {
  RespuestaColumnasComparacion,
  ResumenComparacion,
  SolicitudComparacion,
  VistaComparacion,
} from "../tipos/comparacion";
import type { RespuestaPlanUnion, ResumenUnion } from "../tipos/union";
import type {
  RespuestaColumnasLimpieza,
  RespuestaResultadoLimpieza,
  RespuestaVistaPreviaLimpieza,
  SolicitudLimpieza,
} from "../tipos/limpieza";
import type {
  FiltroProblemas,
  RespuestaColumnasRevision,
  RespuestaProblemas,
  ResumenRevision,
  SalidaRevision,
  SolicitudRevision,
} from "../tipos/revision";
import type {
  OpcionesReglas,
  RespuestaColumnasReglas,
  RespuestaRevisarReglas,
} from "../tipos/reglas";
import type {
  Depuracion,
  FilasSalida,
  FiltroDuplicados,
  RespuestaLanzamientoDuplicados,
  ResumenDuplicados,
  SolicitudDuplicados,
  VistaPreviaDuplicados,
} from "../tipos/duplicados";

const BASE = "/api";

/** Error con el código estable que envía el backend. */
export class ErrorApi extends Error {
  codigo: string;
  detalle: string | null;
  /** El código HTTP de la respuesta del servidor; nulo si no se llegó a él. */
  estado: number | null;

  constructor(
    mensaje: string,
    codigo = "ERROR_DESCONOCIDO",
    detalle: string | null = null,
    estado: number | null = null,
  ) {
    super(mensaje);
    this.name = "ErrorApi";
    this.codigo = codigo;
    this.detalle = detalle;
    this.estado = estado;
  }
}

/** Respuestas que dicen algo de la entrada y no de la operación pedida: la
 *  entrada ya no vale (401 `NO_AUTENTICADO`, que lleva a «Entrar») o hay que
 *  cambiar la contraseña antes de seguir (403). Cualquier otro error, también
 *  un `CREDENCIALES_INCORRECTAS` al cambiarla, es de quien llamó y sólo suyo. */
export type AvisoEntrada = "NO_AUTENTICADO" | "CAMBIO_DE_CONTRASENA_PENDIENTE";

const oyentesEntrada = new Set<(aviso: AvisoEntrada) => void>();

/** Registra a quien debe enterarse de que la entrada caducó (la aplicación,
 *  para volver a «Entrar»). Devuelve la función que lo da de baja.
 *
 *  Se avisa además de lanzar el `ErrorApi` de siempre: quien hizo la petición
 *  sigue recibiendo su error y decide qué hacer con lo suyo, y el trato de la
 *  entrada queda en un solo sitio en vez de repetirse en cada paso. */
export function escucharEntrada(oyente: (aviso: AvisoEntrada) => void): () => void {
  oyentesEntrada.add(oyente);
  return () => {
    oyentesEntrada.delete(oyente);
  };
}

function avisarEntrada(estado: number, codigo: string | undefined): void {
  const aviso: AvisoEntrada | null =
    estado === 401 && codigo === "NO_AUTENTICADO"
      ? "NO_AUTENTICADO"
      : estado === 403 && codigo === "CAMBIO_DE_CONTRASENA_PENDIENTE"
        ? "CAMBIO_DE_CONTRASENA_PENDIENTE"
        : null;
  if (aviso === null) return;
  for (const oyente of [...oyentesEntrada]) {
    try {
      oyente(aviso);
    } catch {
      // Un oyente que falla no puede quitarle su error a quien llamó.
    }
  }
}

/** Lo más que acepta el servidor por archivo, en MB. Lo fija la aplicación con
 *  `limites.tamano_maximo_mb` de `GET /api/acceso/yo` en cuanto lo sabe; hasta
 *  entonces, el valor por defecto del servidor. No es una copia del ajuste: si
 *  cambia en el servidor, llega con la siguiente respuesta de `yo`. */
let topeSubidaMb = 100;

export function fijarTopeSubida(mb: number): void {
  topeSubidaMb = mb;
}

function mensajeTope(): string {
  return `El archivo pasa del máximo de ${topeSubidaMb} MB.`;
}

/** Rechaza antes de enviar un archivo mayor que el tope, con el mismo texto
 *  que el servidor (o Cloudflare) daría tras subirlo entero. */
export function comprobarTamano(archivo: File): void {
  if (archivo.size > topeSubidaMb * 1024 * 1024) {
    throw new ErrorApi(mensajeTope(), "ARCHIVO_DEMASIADO_GRANDE");
  }
}

const MENSAJE_SIN_CONTACTO =
  "No se pudo contactar con el servidor. Compruebe que el servicio está en marcha.";

/** Una respuesta que no viene de la aplicación (no trae su envoltorio de
 *  error): desde fuera de la oficina, la página de error de Cloudflare o la
 *  redirección de Access a su página de entrada. Nulo si la respuesta es buena.
 *
 *  La Pi apagada o sin internet (502-504, 520-530) cuenta como «no se llegó al
 *  servidor» (`SIN_CONEXION`), igual que una falla de red, para que el sondeo
 *  avise a la tercera falla. El 524 no: el servidor sí respondió, pero tarde, y
 *  lo que se pidió puede haber terminado allí. */
export function errorSinEnvoltorio(estado: number, tipo: ResponseType): ErrorApi | null {
  if (tipo === "opaqueredirect") {
    return new ErrorApi(
      "Su acceso por internet caducó. Recargue la página para pedir un código nuevo; " +
        "su trabajo se conserva.",
      "ACCESO_INTERNET_CADUCADO",
    );
  }
  if (estado >= 200 && estado < 300) return null;
  if (estado === 413) return new ErrorApi(mensajeTope(), "ARCHIVO_DEMASIADO_GRANDE");
  if (estado === 524) {
    return new ErrorApi(
      "La operación tardó demasiado para la conexión por internet y se cortó. Puede haber " +
        "terminado en el servidor: recargue la página y compruebe el resultado antes de " +
        "repetirla.",
      "TARDO_DEMASIADO",
    );
  }
  if (estado === 502 || estado === 503 || estado === 504 || (estado >= 520 && estado <= 530)) {
    return new ErrorApi(
      "El servidor de la oficina no responde. Puede estar apagado o sin internet.",
      "SIN_CONEXION",
    );
  }
  return new ErrorApi("No se pudo completar la operación.");
}

interface Envoltorio {
  codigo: string;
  mensaje: string;
  detalle?: string | null;
}

/** El `{ error: { codigo, mensaje } }` de la aplicación, si el cuerpo lo trae. */
function envoltorioDe(texto: string): Envoltorio | null {
  let datos: unknown;
  try {
    datos = JSON.parse(texto);
  } catch {
    return null;
  }
  const error = (datos as { error?: Partial<Envoltorio> } | null)?.error;
  return typeof error?.codigo === "string" && typeof error.mensaje === "string"
    ? (error as Envoltorio)
    : null;
}

/** Hace la petición sin seguir redirecciones: ninguna ruta de `/api` redirige,
 *  así que una redirección es Access (Cloudflare) que manda a su página. */
async function pedir(direccion: string, opciones: RequestInit = {}): Promise<Response> {
  let respuesta: Response;
  try {
    respuesta = await fetch(direccion, { redirect: "manual", ...opciones });
  } catch {
    throw new ErrorApi(MENSAJE_SIN_CONTACTO, "SIN_CONEXION");
  }
  if (respuesta.type === "opaqueredirect") {
    // Ni avisa a los oyentes de la entrada: no hay que volver a «Entrar», hay que recargar.
    throw errorSinEnvoltorio(respuesta.status, respuesta.type)!;
  }
  return respuesta;
}

/** El cuerpo como texto; si la conexión se corta a medias, como una falla de red. */
async function leerTexto(respuesta: Response): Promise<string> {
  try {
    return await respuesta.text();
  } catch {
    throw new ErrorApi(MENSAJE_SIN_CONTACTO, "SIN_CONEXION");
  }
}

/** El error de una respuesta mala: el de la aplicación si trae su envoltorio
 *  (y entonces se avisa de la entrada, como siempre), o el de quien respondió
 *  en su lugar. */
function errorDeRespuesta(
  respuesta: Response,
  texto: string,
  mensajeDesconocido = "No se pudo completar la operación.",
): ErrorApi {
  const error = envoltorioDe(texto);
  if (error === null) {
    const ajeno = errorSinEnvoltorio(respuesta.status, respuesta.type);
    return ajeno === null || ajeno.codigo === "ERROR_DESCONOCIDO"
      ? new ErrorApi(mensajeDesconocido)
      : ajeno;
  }
  avisarEntrada(respuesta.status, error.codigo);
  return new ErrorApi(error.mensaje, error.codigo, error.detalle ?? null, respuesta.status);
}

async function peticion<T>(ruta: string, opciones: RequestInit = {}): Promise<T> {
  const respuesta = await pedir(`${BASE}${ruta}`, opciones);

  if (respuesta.status === 204) {
    return undefined as T;
  }

  const texto = await leerTexto(respuesta);
  if (!respuesta.ok) throw errorDeRespuesta(respuesta, texto);
  if (!texto) return null as T;
  try {
    return JSON.parse(texto) as T;
  } catch {
    // Una respuesta buena que no es de la aplicación (una página HTML).
    throw new ErrorApi("No se pudo completar la operación.");
  }
}

function json(cuerpo: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo),
  };
}

export const api = {
  algoritmos: () => peticion<InfoAlgoritmo[]>("/algoritmos"),

  abreviaturas: () => peticion<ClaseDeAbreviaturas[]>("/abreviaturas"),

  crearSesion: () => peticion<RespuestaSesion>("/sesion", { method: "POST" }),

  eliminarSesion: (sesion: string) =>
    peticion<void>(`/sesion/${sesion}`, { method: "DELETE" }),

  subirArchivo: async (
    sesion: string,
    ranura: Ranura,
    archivo: File,
    trabajo: TrabajoRanuras,
  ) => {
    comprobarTamano(archivo);
    const cuerpo = new FormData();
    cuerpo.append("archivo", archivo);
    cuerpo.append("trabajo", trabajo);
    return peticion<InfoArchivo>(`/sesion/${sesion}/archivos/${ranura}`, {
      method: "POST",
      body: cuerpo,
    });
  },

  cambiarHoja: (sesion: string, ranura: Ranura, cambio: CambioHoja) =>
    peticion<InfoArchivo>(`/sesion/${sesion}/archivos/${ranura}/hoja`, json(cambio)),

  primerasFilas: (sesion: string, ranura: Ranura) =>
    peticion<PrimerasFilas>(`/sesion/${sesion}/archivos/${ranura}/primeras-filas`),

  perfilColumna: (sesion: string, ranura: Ranura, columna: string) =>
    peticion<PerfilColumna>(
      `/sesion/${sesion}/archivos/${ranura}/perfil?columna=${encodeURIComponent(columna)}`,
    ),

  lanzarCruce: (sesion: string, solicitud: SolicitudCruce) =>
    peticion<RespuestaLanzamiento>(`/sesion/${sesion}/cruce`, json(solicitud)),

  cancelarCruce: (sesion: string, tarea: string) =>
    peticion<void>(`/sesion/${sesion}/cruce/${tarea}`, { method: "DELETE" }),

  progreso: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/cruce/${tarea}/progreso`),

  resumen: (sesion: string, tarea: string) =>
    peticion<ResumenCruce>(`/sesion/${sesion}/cruce/${tarea}/resumen`),

  vistaPrevia: (
    sesion: string,
    tarea: string,
    cuerpo: {
      columnas_a: string[];
      columnas_b: string[];
      estado: FiltroEstado;
      limite: number;
      desplazamiento: number;
      decisiones: Decision[];
      /** Sólo esa fila de A, sin mirar el filtro. */
      fila?: number;
    },
  ) =>
    peticion<RespuestaVistaPrevia>(`/sesion/${sesion}/cruce/${tarea}/vista_previa`, json(cuerpo)),

  /** Las filas de B que podrían ser la pareja de una de A. */
  candidatos: (
    sesion: string,
    tarea: string,
    cuerpo: {
      indice_a: number;
      busqueda: string | null;
      limite: number;
      columnas_a: string[];
      columnas_b: string[];
      decisiones: Decision[];
    },
  ) => peticion<RespuestaCandidatos>(`/sesion/${sesion}/cruce/${tarea}/candidatos`, json(cuerpo)),

  generarSalida: (
    sesion: string,
    tarea: string,
    cuerpo: {
      columnas_a: string[];
      columnas_b: string[];
      formato: "xlsx" | "csv";
      solo_sin_cruce: boolean;
      decisiones: Decision[];
    },
  ) =>
    peticion<RespuestaLanzamientoTarea>(`/sesion/${sesion}/cruce/${tarea}/salida`, json(cuerpo)),

  /** El archivo se genera en segundo plano (`generarSalida` lo lanza): se
   *  sigue su progreso y, al completar, el resultado dice qué descargar. */
  progresoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/cruce/${tarea}/salida/${generacion}/progreso`),

  resultadoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<RespuestaSalida>(`/sesion/${sesion}/cruce/${tarea}/salida/${generacion}/resultado`),

  /** El archivo se sirve una sola vez y se borra; por eso se descarga al vuelo.
   *  Sirve para cualquier respuesta de descarga, no sólo la del cruce. */
  descargar: (sesion: string, salida: SalidaDescargable) => {
    anunciarAviso(salida);
    const enlace = document.createElement("a");
    enlace.href = `${BASE}/sesion/${sesion}/descargas/${salida.id_descarga}`;
    enlace.download = salida.nombre_archivo;
    document.body.appendChild(enlace);
    enlace.click();
    enlace.remove();
  },

  /** Descarga el archivo entero antes de devolver, para lo que viene justo
   *  antes de borrar la sesión («Descargar y terminar», «Descargar y salir»).
   *
   *  Con `descargar` (un enlace) el navegador pide el archivo cuando quiere: si
   *  la sesión se borra antes, la descarga se pierde. Aquí se pide con `fetch`
   *  (mismo origen, la cookie de la entrada viaja), se espera el cuerpo entero
   *  y sólo entonces se entrega al navegador desde memoria. Si algo falla,
   *  lanza un `ErrorApi` y quien llama no debe borrar nada. */
  descargarEntero: (
    sesion: string,
    salida: SalidaDescargable,
  ): Promise<void> => {
    anunciarAviso(salida);
    return bajarEntero(
      `${BASE}/sesion/${sesion}/descargas/${salida.id_descarga}`,
      salida.nombre_archivo,
    );
  },
};

interface SalidaDescargable {
  id_descarga: string;
  nombre_archivo: string;
  aviso?: string | null;
}

/** El evento con el aviso de la última descarga, o nulo si no lleva: lo muestra
 *  `AvisoDescarga` en cualquier paso, sin que cada uno tenga que acordarse. */
export const EVENTO_AVISO_DESCARGA = "cruce:aviso-descarga";

function anunciarAviso(salida: SalidaDescargable) {
  window.dispatchEvent(new CustomEvent(EVENTO_AVISO_DESCARGA, { detail: salida.aviso ?? null }));
}

/** Pide un archivo con `fetch`, espera el cuerpo entero y sólo entonces lo
 *  entrega al navegador desde memoria (véase `api.descargarEntero`). Un error
 *  del servidor llega como `ErrorApi` con su mensaje en español, en vez de la
 *  página de error del navegador que daría un enlace. */
async function bajarEntero(direccionArchivo: string, porDefecto: string): Promise<void> {
  const respuesta = await pedir(direccionArchivo);
  if (!respuesta.ok) {
    const texto = await leerTexto(respuesta);
    throw errorDeRespuesta(respuesta, texto, "No se pudo descargar el archivo.");
  }
  let contenido: Blob;
  try {
    contenido = await respuesta.blob();
  } catch {
    throw new ErrorApi(
      "La descarga se cortó antes de terminar. Vuelva a intentarlo.",
      "DESCARGA_INTERRUMPIDA",
    );
  }
  const direccion = URL.createObjectURL(contenido);
  const enlace = document.createElement("a");
  enlace.href = direccion;
  enlace.download = nombreDeDescarga(respuesta, porDefecto);
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  // El archivo ya está entero en memoria; se suelta cuando el navegador lo
  // haya tomado (no depende del servidor, así que la espera no es una carrera).
  window.setTimeout(() => URL.revokeObjectURL(direccion), 60_000);
}

/** El nombre que da el servidor en `Content-Disposition`, o el de la respuesta. */
function nombreDeDescarga(respuesta: Response, porDefecto: string): string {
  const cabecera = respuesta.headers.get("Content-Disposition") ?? "";
  const codificado = /(?:^|;)\s*filename\*\s*=\s*([^;]*)/i.exec(cabecera);
  if (codificado) {
    // Con `filename*` presente manda él; si no se entiende, el nombre de la
    // respuesta, nunca un trozo de la cabecera.
    const valor = /^UTF-8''(.+)$/i.exec(codificado[1].trim());
    if (!valor) return porDefecto;
    try {
      return decodeURIComponent(valor[1]) || porDefecto;
    } catch {
      return porDefecto;
    }
  }
  // `filename` a secas: el «*» no cabe tras el nombre, así que no coincide con `filename*`.
  const simple = /(?:^|;)\s*filename\s*=\s*"?([^";]+)"?/i.exec(cabecera);
  return simple ? simple[1].trim() || porDefecto : porDefecto;
}

// ---------------------------------------------------------------------------
// Consolidación del archivo base
// ---------------------------------------------------------------------------

export const apiConsolidacion = {
  estado: (sesion: string) =>
    peticion<EstadoConsolidacion>(`/sesion/${sesion}/consolidacion`),

  cargarBase: async (sesion: string, archivo: File, trabajo: TrabajoBase) => {
    comprobarTamano(archivo);
    const cuerpo = new FormData();
    cuerpo.append("archivo", archivo);
    cuerpo.append("trabajo", trabajo);
    return peticion<InfoArchivo>(`/sesion/${sesion}/consolidacion/base`, {
      method: "POST",
      body: cuerpo,
    });
  },

  cambiarHojaBase: (sesion: string, cambio: CambioHoja) =>
    peticion<InfoArchivo>(`/sesion/${sesion}/consolidacion/base/hoja`, json(cambio)),

  primerasFilasBase: (sesion: string) =>
    peticion<PrimerasFilas>(`/sesion/${sesion}/consolidacion/base/primeras-filas`),

  cargarAportacion: async (sesion: string, archivo: File) => {
    comprobarTamano(archivo);
    const cuerpo = new FormData();
    cuerpo.append("archivo", archivo);
    return peticion<InfoArchivo>(`/sesion/${sesion}/consolidacion/aportaciones`, {
      method: "POST",
      body: cuerpo,
    });
  },

  cambiarHojaAportacion: (sesion: string, ranura: string, cambio: CambioHoja) =>
    peticion<InfoArchivo>(
      `/sesion/${sesion}/consolidacion/aportaciones/${ranura}/hoja`,
      json(cambio),
    ),

  primerasFilasAportacion: (sesion: string, ranura: string) =>
    peticion<PrimerasFilas>(
      `/sesion/${sesion}/consolidacion/aportaciones/${ranura}/primeras-filas`,
    ),

  quitarAportacion: (sesion: string, ranura: string) =>
    peticion<void>(`/sesion/${sesion}/consolidacion/aportaciones/${ranura}`, {
      method: "DELETE",
    }),

  calcularInforme: (sesion: string, solicitud: SolicitudInforme) =>
    peticion<ResumenInforme>(`/sesion/${sesion}/consolidacion/informe`, json(solicitud)),

  pagina: (
    sesion: string,
    cuerpo: { tipo: FiltroTipo; columna: string | null; limite: number; desplazamiento: number },
  ) => peticion<PaginaCambios>(`/sesion/${sesion}/consolidacion/informe/pagina`, json(cuerpo)),

  aplicar: (
    sesion: string,
    cuerpo: { exclusiones: string[]; conflictos_resueltos: ResolucionConflicto[] },
  ) => peticion<ResultadoAplicacion>(`/sesion/${sesion}/consolidacion/aplicar`, json(cuerpo)),

  deshacer: (sesion: string) =>
    peticion<EstadoConsolidacion>(`/sesion/${sesion}/consolidacion/deshacer`, { method: "POST" }),

  /** El archivo se genera en segundo plano: con un libro grande tarda. */
  generarDescarga: (sesion: string, modo: "formato" | "datos") =>
    peticion<RespuestaLanzamientoTarea>(
      `/sesion/${sesion}/consolidacion/descarga`,
      json({ modo }),
    ),

  progresoDescarga: (sesion: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/consolidacion/descarga/${generacion}/progreso`),

  resultadoDescarga: (sesion: string, generacion: string) =>
    peticion<RespuestaSalida>(`/sesion/${sesion}/consolidacion/descarga/${generacion}/resultado`),

  // Sin reglas la solicitud es la de siempre: el campo ni se envía.
  lanzarSepararPorColumna: (sesion: string, columnas: string[], reglas?: OpcionesReglas) =>
    peticion<RespuestaLanzamientoSeparar>(
      `/sesion/${sesion}/consolidacion/separar`,
      json(reglas ? { columnas, reglas } : { columnas }),
    ),

  previaSeparar: (sesion: string, columnas: string[], reglas?: OpcionesReglas) =>
    peticion<RespuestaPreviaSeparar>(
      `/sesion/${sesion}/consolidacion/separar/previa`,
      json(reglas ? { columnas, reglas } : { columnas }),
    ),

  progresoSeparar: (sesion: string, idTarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/consolidacion/separar/${idTarea}/progreso`),

  resultadoSeparar: (sesion: string, idTarea: string) =>
    peticion<RespuestaSeparar>(`/sesion/${sesion}/consolidacion/separar/${idTarea}/resultado`),
};

// ---------------------------------------------------------------------------
// Encontrar duplicados (el archivo se sube a la ranura «a» con `api.subirArchivo`)
// ---------------------------------------------------------------------------

export const apiDuplicados = {
  lanzar: (sesion: string, solicitud: SolicitudDuplicados) =>
    peticion<RespuestaLanzamientoDuplicados>(`/sesion/${sesion}/duplicados`, json(solicitud)),

  cancelar: (sesion: string, tarea: string) =>
    peticion<void>(`/sesion/${sesion}/duplicados/${tarea}`, { method: "DELETE" }),

  progreso: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/duplicados/${tarea}/progreso`),

  resumen: (sesion: string, tarea: string) =>
    peticion<ResumenDuplicados>(`/sesion/${sesion}/duplicados/${tarea}/resumen`),

  vistaPrevia: (
    sesion: string,
    tarea: string,
    cuerpo: Depuracion & {
      filtro: FiltroDuplicados;
      limite: number;
      desplazamiento: number;
      /** Sólo este grupo, sin mirar el filtro. */
      grupo?: number;
    },
  ) =>
    peticion<VistaPreviaDuplicados>(
      `/sesion/${sesion}/duplicados/${tarea}/vista_previa`,
      json(cuerpo),
    ),

  generarSalida: (
    sesion: string,
    tarea: string,
    cuerpo: Depuracion & { formato: "xlsx" | "csv"; filas: FilasSalida },
  ) =>
    peticion<RespuestaLanzamientoTarea>(
      `/sesion/${sesion}/duplicados/${tarea}/salida`,
      json(cuerpo),
    ),

  /** El archivo se genera en segundo plano (`generarSalida` lo lanza). */
  progresoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/duplicados/${tarea}/salida/${generacion}/progreso`),

  resultadoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<RespuestaSalida>(
      `/sesion/${sesion}/duplicados/${tarea}/salida/${generacion}/resultado`,
    ),
};

// ---------------------------------------------------------------------------
// Comparar dos versiones (la original en la ranura «a», la nueva en la «b»)
// ---------------------------------------------------------------------------

export const apiComparacion = {
  columnas: (sesion: string) =>
    peticion<RespuestaColumnasComparacion>(`/sesion/${sesion}/comparacion/columnas`),

  lanzar: (sesion: string, solicitud: SolicitudComparacion) =>
    peticion<{ id_tarea: string; estado: string }>(
      `/sesion/${sesion}/comparacion`,
      json(solicitud),
    ),

  cancelar: (sesion: string, tarea: string) =>
    peticion<void>(`/sesion/${sesion}/comparacion/${tarea}`, { method: "DELETE" }),

  progreso: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/comparacion/${tarea}/progreso`),

  resumen: (sesion: string, tarea: string) =>
    peticion<ResumenComparacion>(`/sesion/${sesion}/comparacion/${tarea}/resumen`),

  vistaPrevia: (
    sesion: string,
    tarea: string,
    cuerpo: {
      vista: VistaComparacion;
      columna: string | null;
      limite: number;
      desplazamiento: number;
    },
  ) =>
    peticion<RespuestaVistaPrevia>(
      `/sesion/${sesion}/comparacion/${tarea}/vista_previa`,
      json(cuerpo),
    ),

  /** El informe se genera en segundo plano: se sigue su progreso. */
  generarInforme: (sesion: string, tarea: string) =>
    peticion<RespuestaLanzamientoTarea>(`/sesion/${sesion}/comparacion/${tarea}/informe`, {
      method: "POST",
    }),

  progresoInforme: (sesion: string, tarea: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/comparacion/${tarea}/informe/${generacion}/progreso`),

  resultadoInforme: (sesion: string, tarea: string, generacion: string) =>
    peticion<RespuestaSalida>(
      `/sesion/${sesion}/comparacion/${tarea}/informe/${generacion}/resultado`,
    ),

  /** La copia marcada se genera en segundo plano: con un libro grande tarda. */
  lanzarMarcado: (sesion: string, tarea: string) =>
    peticion<{ id_tarea: string; estado: string }>(
      `/sesion/${sesion}/comparacion/${tarea}/marcado`,
      { method: "POST" },
    ),

  progresoMarcado: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/comparacion/marcado/${tarea}/progreso`),

  resultadoMarcado: (sesion: string, tarea: string) =>
    peticion<RespuestaSalida>(`/sesion/${sesion}/comparacion/marcado/${tarea}/resultado`),
};

// ---------------------------------------------------------------------------
// Unir varios archivos (ranuras «un_…», en el orden de la sesión)
// ---------------------------------------------------------------------------

export const apiUnion = {
  subir: async (sesion: string, archivo: File) => {
    comprobarTamano(archivo);
    const cuerpo = new FormData();
    cuerpo.append("archivo", archivo);
    return peticion<InfoArchivo>(`/sesion/${sesion}/union/archivos`, {
      method: "POST",
      body: cuerpo,
    });
  },

  cambiarHoja: (sesion: string, ranura: string, cambio: CambioHoja) =>
    peticion<InfoArchivo>(`/sesion/${sesion}/union/archivos/${ranura}/hoja`, json(cambio)),

  primerasFilas: (sesion: string, ranura: string) =>
    peticion<PrimerasFilas>(`/sesion/${sesion}/union/archivos/${ranura}/primeras-filas`),

  quitar: (sesion: string, ranura: string) =>
    peticion<void>(`/sesion/${sesion}/union/archivos/${ranura}`, { method: "DELETE" }),

  ordenar: (sesion: string, ranuras: string[]) =>
    peticion<{ ranuras: string[] }>(`/sesion/${sesion}/union/orden`, json({ ranuras })),

  plan: (sesion: string) => peticion<RespuestaPlanUnion>(`/sesion/${sesion}/union/plan`),

  lanzar: (sesion: string, conOrigen: boolean) =>
    peticion<{ id_tarea: string; estado: string }>(
      `/sesion/${sesion}/union`,
      json({ con_origen: conOrigen }),
    ),

  cancelar: (sesion: string, tarea: string) =>
    peticion<void>(`/sesion/${sesion}/union/${tarea}`, { method: "DELETE" }),

  progreso: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/union/${tarea}/progreso`),

  resumen: (sesion: string, tarea: string) =>
    peticion<ResumenUnion>(`/sesion/${sesion}/union/${tarea}/resumen`),

  vistaPrevia: (sesion: string, tarea: string, cuerpo: { limite: number; desplazamiento: number }) =>
    peticion<RespuestaVistaPrevia>(`/sesion/${sesion}/union/${tarea}/vista_previa`, json(cuerpo)),

  /** Los datos se generan en segundo plano, como la versión con formato. */
  generarSalida: (sesion: string, tarea: string, formato: "xlsx" | "csv") =>
    peticion<RespuestaLanzamientoTarea>(
      `/sesion/${sesion}/union/${tarea}/salida`,
      json({ formato }),
    ),

  progresoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/union/${tarea}/salida/${generacion}/progreso`),

  resultadoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<RespuestaSalida>(`/sesion/${sesion}/union/${tarea}/salida/${generacion}/resultado`),

  /** La versión con formato se genera en segundo plano: con libros grandes tarda. */
  lanzarFormato: (sesion: string, tarea: string) =>
    peticion<{ id_tarea: string; estado: string }>(
      `/sesion/${sesion}/union/${tarea}/formato`,
      { method: "POST" },
    ),

  progresoFormato: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/union/formato/${tarea}/progreso`),

  resultadoFormato: (sesion: string, tarea: string) =>
    peticion<RespuestaSalida>(`/sesion/${sesion}/union/formato/${tarea}/resultado`),
};

// ---------------------------------------------------------------------------
// Limpiar columnas (el archivo va en la ranura «a», con `api.subirArchivo`)
// ---------------------------------------------------------------------------

export const apiLimpieza = {
  columnas: (sesion: string) =>
    peticion<RespuestaColumnasLimpieza>(`/sesion/${sesion}/limpieza/columnas`),

  vistaPrevia: (sesion: string, solicitud: SolicitudLimpieza) =>
    peticion<RespuestaVistaPreviaLimpieza>(
      `/sesion/${sesion}/limpieza/vista_previa`,
      json(solicitud),
    ),

  lanzar: (sesion: string, solicitud: SolicitudLimpieza) =>
    peticion<RespuestaLanzamientoTarea>(`/sesion/${sesion}/limpieza`, json(solicitud)),

  cancelar: (sesion: string, tarea: string) =>
    peticion<void>(`/sesion/${sesion}/limpieza/${tarea}`, { method: "DELETE" }),

  progreso: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/limpieza/${tarea}/progreso`),

  /** Deja lista la descarga (`api.descargar`) y dice qué celdas no se tocaron.
   *  Responde 404 si el archivo ya se descargó y 409 si el subido cambió. */
  resultado: (sesion: string, tarea: string) =>
    peticion<RespuestaResultadoLimpieza>(`/sesion/${sesion}/limpieza/${tarea}/resultado`),
};

// ---------------------------------------------------------------------------
// Poner reglas de captura (el archivo va en la ranura «a», con `api.subirArchivo`)
// ---------------------------------------------------------------------------

export const apiReglas = {
  columnas: (sesion: string) =>
    peticion<RespuestaColumnasReglas>(`/sesion/${sesion}/reglas/columnas`),

  /** Cuántas reglas y columnas saldrían, qué validaciones previas se reemplazan
   *  y los avisos. No lleva contraseña. */
  revisar: (sesion: string, opciones: OpcionesReglas) =>
    peticion<RespuestaRevisarReglas>(`/sesion/${sesion}/reglas/revisar`, json(opciones)),

  /** Pone en cola la copia con las reglas (202). Se sigue con `useGeneracion`
   *  (`progresoGenerar` y `resultadoGenerar`). La contraseña, si la hay, viaja
   *  sólo aquí. */
  generar: (sesion: string, opciones: OpcionesReglas) =>
    peticion<RespuestaLanzamientoTarea>(`/sesion/${sesion}/reglas/generar`, json(opciones)),

  progresoGenerar: (sesion: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/reglas/generar/${generacion}/progreso`),

  resultadoGenerar: (sesion: string, generacion: string) =>
    peticion<RespuestaSalida>(`/sesion/${sesion}/reglas/generar/${generacion}/resultado`),
};

// ---------------------------------------------------------------------------
// Revisar un archivo (va en la ranura «a», con `api.subirArchivo`)
// ---------------------------------------------------------------------------

export const apiRevision = {
  /** Las columnas del archivo, con lo que se propone revisar en cada una. */
  columnas: (sesion: string) =>
    peticion<RespuestaColumnasRevision>(`/sesion/${sesion}/revision/columnas`),

  lanzar: (sesion: string, solicitud: SolicitudRevision) =>
    peticion<RespuestaLanzamientoTarea>(`/sesion/${sesion}/revision`, json(solicitud)),

  cancelar: (sesion: string, tarea: string) =>
    peticion<void>(`/sesion/${sesion}/revision/${tarea}`, { method: "DELETE" }),

  progreso: (sesion: string, tarea: string) =>
    peticion<Progreso>(`/sesion/${sesion}/revision/${tarea}/progreso`),

  resumen: (sesion: string, tarea: string) =>
    peticion<ResumenRevision>(`/sesion/${sesion}/revision/${tarea}/resumen`),

  problemas: (
    sesion: string,
    tarea: string,
    cuerpo: FiltroProblemas & { limite: number; desplazamiento: number },
  ) =>
    peticion<RespuestaProblemas>(`/sesion/${sesion}/revision/${tarea}/problemas`, json(cuerpo)),

  /** Se genera en segundo plano y se sigue con las dos de abajo. */
  generarSalida: (sesion: string, tarea: string, formato: SalidaRevision) =>
    peticion<RespuestaLanzamientoTarea>(
      `/sesion/${sesion}/revision/${tarea}/salida`,
      json({ formato }),
    ),

  progresoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<Progreso>(`/sesion/${sesion}/revision/${tarea}/salida/${generacion}/progreso`),

  resultadoSalida: (sesion: string, tarea: string, generacion: string) =>
    peticion<RespuestaSalida>(
      `/sesion/${sesion}/revision/${tarea}/salida/${generacion}/resultado`,
    ),
};

export const apiConfiguracion = {
  /** Empareja una configuración guardada con los archivos de la sesión. */
  resolver: (sesion: string, tareaAbierta: Tarea, configuracion: unknown) =>
    peticion<RespuestaResolver>(
      `/sesion/${sesion}/configuracion/resolver`,
      json({ tarea_abierta: tareaAbierta, configuracion }),
    ),
};

// ---------------------------------------------------------------------------
// Acceso: entrar, salir, quién soy y cambiar la contraseña
// ---------------------------------------------------------------------------

export const apiAcceso = {
  /** Con el control apagado responde `{autenticacion: false}`; activado y sin
   *  entrada, 401; sin administrador todavía, 503 `SIN_ADMINISTRADOR`. */
  yo: () => peticion<YoRespuesta>("/acceso/yo"),

  entrar: (solicitud: SolicitudEntrar) => peticion<YoRespuesta>("/acceso/entrar", json(solicitud)),

  salir: () => peticion<void>("/acceso/salir", { method: "POST" }),

  /** Una contraseña actual mal escrita responde `CREDENCIALES_INCORRECTAS`
   *  (401) y no cierra la entrada: es un error del formulario. */
  cambiarContrasena: (solicitud: SolicitudCambioContrasena) =>
    peticion<void>("/acceso/contrasena", json(solicitud)),
};

// ---------------------------------------------------------------------------
// Administración de usuarios (sólo administradores)
// ---------------------------------------------------------------------------

function rutaUsuario(usuario: string): string {
  return `/usuarios/${encodeURIComponent(usuario)}`;
}

export const apiUsuarios = {
  listar: () => peticion<UsuarioListado[]>("/usuarios"),

  /** Devuelve la contraseña temporal una sola vez. */
  darDeAlta: (solicitud: SolicitudAlta) =>
    peticion<ContrasenaTemporalRespuesta>("/usuarios", json(solicitud)),

  modificar: (usuario: string, cambios: SolicitudModificar) =>
    peticion<UsuarioListado>(rutaUsuario(usuario), {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cambios),
    }),

  /** Devuelve la contraseña temporal una sola vez. */
  restablecer: (usuario: string) =>
    peticion<ContrasenaTemporalRespuesta>(`${rutaUsuario(usuario)}/restablecer`, {
      method: "POST",
    }),

  desbloquear: (usuario: string) =>
    peticion<UsuarioListado>(`${rutaUsuario(usuario)}/desbloquear`, { method: "POST" }),
};

// ---------------------------------------------------------------------------
// Registro de actividad (sólo administradores; 404 con el control apagado)
// ---------------------------------------------------------------------------

/** Los filtros como consulta, sin los vacíos (el servidor los trata igual). */
function consultaActividad(filtros: FiltrosActividad, extra: Record<string, string> = {}): string {
  const parametros = new URLSearchParams();
  for (const [clave, valor] of Object.entries({ ...filtros, ...extra })) {
    if (valor) parametros.set(clave, valor);
  }
  const texto = parametros.toString();
  return texto ? `?${texto}` : "";
}

/** Estado del servidor (sólo administradores; 404 con el control apagado). */
export const apiEstado = { leer: () => peticion<EstadoServidor>("/estado") };

export const apiActividad = {
  /** Del más nuevo al más viejo; `antesDe` es el `siguiente` de la página anterior. */
  listar: (filtros: FiltrosActividad, antesDe?: number | null) =>
    peticion<PaginaActividad>(
      `/actividad${consultaActividad(filtros, antesDe ? { antes_de: String(antesDe) } : {})}`,
    ),

  integridad: () => peticion<IntegridadActividad>("/actividad/integridad"),

  /** Se baja entero con `fetch` para poder mostrar el mensaje del servidor si
   *  no se entrega: 413 (demasiados apuntes, «afine los filtros») o 503 (no se
   *  pudo apuntar la descarga). */
  descargarCsv: (filtros: FiltrosActividad) =>
    bajarEntero(`${BASE}/actividad.csv${consultaActividad(filtros)}`, "actividad.csv"),
};
