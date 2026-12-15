/** Estado del asistente «Limpiar columnas» y su reductor. */

import {
  claveCampo,
  fusionarResolucion,
  hoy,
  porConfirmar,
  propuesta,
} from "../servicios/configuracion";
import type { InfoArchivo, Progreso } from "../tipos/api";
import type {
  ArchivoConfiguracion,
  ColumnaResuelta,
  ConfiguracionEnUso,
} from "../tipos/configuracion";
import type {
  ColumnaLimpiable,
  ColumnaSolicitada,
  OpcionesLimpieza,
  RespuestaColumnasLimpieza,
  RespuestaResultadoLimpieza,
  RespuestaVistaPreviaLimpieza,
} from "../tipos/limpieza";

export type Paso = 1 | 2 | 3;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Cargar archivo" },
  { numero: 2, titulo: "Columnas" },
  { numero: 3, titulo: "Resultado" },
];

/** Campos de la configuración que hay que confirmar si llegan sugeridos. */
export const CAMPOS_LIMPIAR = ["columnas"];

/** El mismo que `max_columnas_limpieza` del servidor, que es quien decide:
 *  aquí sólo sirve para no dejar marcar una más y explicar por qué. */
export const MAX_COLUMNAS = 30;

/** Lo que se propone al marcar una columna: quitar los espacios de más, que
 *  casi siempre sobran, y nada que cambie cómo se escribe. */
export const OPCIONES_POR_DEFECTO: OpcionesLimpieza = {
  espacios: true,
  mayusculas: "sin_cambio",
  quitar_acentos: false,
  conservar_enie: true,
};

/** Una columna de la configuración que no se aplicó, y por qué. */
export interface Descartada {
  indice: number;
  guardada: string;
  motivo: string;
}

export interface EstadoLimpiar {
  paso: Paso;
  sesion: string | null;
  archivo: InfoArchivo | null;
  /** Qué columnas se pueden limpiar; nulo hasta que responde el servidor. */
  columnas: ColumnaLimpiable[] | null;
  /** Un .xls: sale como .xlsx sin formato. */
  saleSinFormato: boolean;
  /** Las marcadas, en el orden del archivo, cada una con sus opciones. */
  elegidas: ColumnaSolicitada[];
  previa: RespuestaVistaPreviaLimpieza | null;
  /** La petición (`firmaPeticion`) a la que corresponde `previa`. */
  previaDe: string | null;
  idTarea: string | null;
  progreso: Progreso | null;
  resultado: RespuestaResultadoLimpieza | null;
  /** El archivo limpio ya se descargó: terminar no pierde nada. */
  descargado: boolean;
  configuracion: ConfiguracionEnUso | null;
  /** Las opciones de cada columna de la configuración, ya validadas por el
   *  servidor, en el mismo orden que sus columnas. */
  opcionesGuardadas: OpcionesLimpieza[];
  descartadas: Descartada[];
  error: string | null;
}

export const estadoInicial: EstadoLimpiar = {
  paso: 1,
  sesion: null,
  archivo: null,
  columnas: null,
  saleSinFormato: false,
  elegidas: [],
  previa: null,
  previaDe: null,
  idTarea: null,
  progreso: null,
  resultado: null,
  descargado: false,
  configuracion: null,
  opcionesGuardadas: [],
  descartadas: [],
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivo"; valor: InfoArchivo | null }
  | { tipo: "columnas"; valor: RespuestaColumnasLimpieza }
  | { tipo: "marcar"; nombre: string; marcada: boolean }
  | { tipo: "opcion"; nombre: string; cambio: Partial<OpcionesLimpieza> }
  | { tipo: "previa"; firma: string; valor: RespuestaVistaPreviaLimpieza }
  | { tipo: "lanzado"; idTarea: string }
  | { tipo: "progreso"; valor: Progreso }
  | { tipo: "cancelado" }
  | { tipo: "resultado"; valor: RespuestaResultadoLimpieza }
  | { tipo: "descargado" }
  /** El archivo limpio ya no se puede servir (se borró o el subido cambió):
   *  se quita, para no seguir ofreciendo una descarga que no existe. */
  | { tipo: "resultadoPerdido"; mensaje: string }
  | {
      tipo: "configuracionCargada";
      valor: ConfiguracionEnUso;
      /** Las opciones ya validadas por el servidor (con sus valores por defecto). */
      opciones: Record<string, unknown>;
    }
  | { tipo: "configuracionResuelta"; columnas: ColumnaResuelta[] }
  | { tipo: "confirmarSugerencia"; clave: string }
  | { tipo: "quitarConfiguracion" }
  | { tipo: "paso"; valor: Paso }
  | { tipo: "error"; valor: string | null };

/** Una columna con estas opciones no cambia nada: el servidor la rechaza. */
export function haceAlgo(opciones: OpcionesLimpieza): boolean {
  return opciones.espacios || opciones.quitar_acentos || opciones.mayusculas !== "sin_cambio";
}

/** Lo que se envía al servidor: las marcadas que piden alguna limpieza. */
export function peticion(estado: EstadoLimpiar): ColumnaSolicitada[] {
  return estado.elegidas.filter(haceAlgo);
}

/** Identifica el archivo y la petición: una vista previa sólo vale para la
 *  petición exacta con la que se pidió. */
export function firmaPeticion(estado: EstadoLimpiar): string {
  const archivo = estado.archivo
    ? [estado.archivo.nombre_mostrado, estado.archivo.hoja_activa, estado.archivo.filas]
    : null;
  return JSON.stringify([archivo, peticion(estado)]);
}

/** La vista previa corresponde a lo que está marcado ahora. */
export function previaVigente(estado: EstadoLimpiar): boolean {
  return Boolean(estado.previa) && estado.previaDe === firmaPeticion(estado);
}

/** Lo que dice cualquier confirmación antes de tirar el archivo limpio. */
export const AVISO_DESCARTAR =
  "Se descartará el archivo limpio que todavía no ha descargado. Si lo necesita, descárguelo antes.";

/** Hay un archivo limpio que se perdería sin haberlo descargado. */
export function resultadoSinDescargar(estado: EstadoLimpiar): boolean {
  return Boolean(estado.resultado) && !estado.descargado;
}

/** La tarea sigue en el servidor y alguien tiene que esperarla: mientras,
 *  no se sale del paso. Deja de estarlo al terminar, al fallar, al cancelarse
 *  o cuando se pierde su rastro (`resultadoPerdido` quita `idTarea`). */
export function enMarcha(estado: EstadoLimpiar): boolean {
  return Boolean(estado.idTarea) && !estado.resultado && estado.progreso?.estado !== "error";
}

/** El nombre que se propone al guardar la configuración. */
export function nombreConfiguracion(estado: EstadoLimpiar): string {
  return `Limpiar ${peticion(estado)
    .map((c) => c.nombre)
    .join(", ")}`;
}

/** El archivo de configuración con lo elegido ahora: nombres y opciones. */
export function construirConfiguracion(
  estado: EstadoLimpiar,
  nombre: string,
): ArchivoConfiguracion {
  return {
    formato: "crucefuzzy-configuracion",
    version: 1,
    tarea: "limpiar",
    nombre,
    guardada: hoy(),
    limpiar: { columnas: peticion(estado).map((c) => ({ ...c })) },
  };
}

/** Cualquier cambio de archivo, de columnas o de opciones deja el archivo
 *  limpio anterior sin valor: se quita, para no descargar uno de otros ajustes. */
function sinResultado(): Partial<EstadoLimpiar> {
  return { idTarea: null, progreso: null, resultado: null, descargado: false };
}

/** Ordena las elegidas como están en el archivo. */
function enOrden(elegidas: ColumnaSolicitada[], columnas: ColumnaLimpiable[] | null) {
  if (!columnas) return elegidas;
  const posicion = new Map(columnas.map((columna, indice) => [columna.nombre, indice]));
  return [...elegidas].sort(
    (a, b) => (posicion.get(a.nombre) ?? Infinity) - (posicion.get(b.nombre) ?? Infinity),
  );
}

export function reductor(estado: EstadoLimpiar, accion: Accion): EstadoLimpiar {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivo":
      return {
        ...estado,
        ...sinResultado(),
        archivo: accion.valor,
        columnas: null,
        saleSinFormato: false,
        elegidas: [],
        previa: null,
        previaDe: null,
        descartadas: [],
        configuracion: olvidarArchivo(estado.configuracion),
        error: null,
      };

    case "columnas": {
      const limpiables = new Set(
        accion.valor.columnas.filter((c) => c.limpiable).map((c) => c.nombre),
      );
      return {
        ...estado,
        columnas: accion.valor.columnas,
        saleSinFormato: accion.valor.sale_sin_formato,
        elegidas: enOrden(
          estado.elegidas.filter((c) => limpiables.has(c.nombre)),
          accion.valor.columnas,
        ),
      };
    }

    case "marcar": {
      const sin = estado.elegidas.filter((c) => c.nombre !== accion.nombre);
      const elegidas = accion.marcada
        ? enOrden([...sin, { nombre: accion.nombre, ...OPCIONES_POR_DEFECTO }], estado.columnas)
        : sin;
      return {
        ...estado,
        ...sinResultado(),
        elegidas,
        // Desmarcar una sugerida es decidir sobre ella: deja de pedir que se
        // confirme (si no, «Continuar» quedaría bloqueado para siempre).
        configuracion: confirmarColumna(estado.configuracion, accion.nombre),
      };
    }

    case "opcion":
      return {
        ...estado,
        ...sinResultado(),
        elegidas: estado.elegidas.map((c) =>
          c.nombre === accion.nombre ? { ...c, ...accion.cambio } : c,
        ),
        // Ajustar a mano una sugerida cuenta como confirmarla.
        configuracion: confirmarColumna(estado.configuracion, accion.nombre),
      };

    case "previa":
      // Una respuesta de una petición anterior no vale: se descarta aquí, con
      // el estado actual, y no con el que vio quien la pidió.
      if (accion.firma !== firmaPeticion(estado)) return estado;
      return { ...estado, previa: accion.valor, previaDe: accion.firma };

    case "lanzado":
      return {
        ...estado,
        ...sinResultado(),
        idTarea: accion.idTarea,
        error: null,
      };

    case "progreso":
      // Si el sondeo vuelve a responder, el aviso de una falla pasajera sobra.
      return {
        ...estado,
        progreso: accion.valor,
        error: accion.valor.estado === "error" ? estado.error : null,
      };

    case "cancelado":
      // Parar no es un error: se vuelve a los ajustes tal y como estaban.
      return { ...estado, ...sinResultado(), error: null };

    case "resultado":
      return { ...estado, resultado: accion.valor, descargado: false, error: null };

    case "descargado":
      return { ...estado, descargado: true };

    case "resultadoPerdido":
      return { ...estado, ...sinResultado(), error: accion.mensaje };

    case "configuracionCargada": {
      const opciones = (accion.opciones as { columnas?: OpcionesLimpieza[] }).columnas ?? [];
      return {
        ...estado,
        ...sinResultado(),
        // Todo pendiente: se empareja cuando se sepa qué columnas se pueden
        // limpiar (véase el asistente), también si el archivo ya estaba.
        configuracion: olvidarArchivo(accion.valor),
        opcionesGuardadas: opciones,
        descartadas: [],
      };
    }

    case "configuracionResuelta":
      return aplicarResolucion(estado, accion.columnas);

    case "confirmarSugerencia":
      return { ...estado, configuracion: confirmar(estado.configuracion, accion.clave) };

    case "quitarConfiguracion":
      return { ...estado, configuracion: null, opcionesGuardadas: [], descartadas: [] };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };
  }
}

/** Aplica lo que el servidor emparejó. Sólo la interfaz sabe qué columnas se
 *  pueden limpiar y cuáles ya se usan, así que aquí se decide:
 *  * la emparejada con una columna que no es de texto queda ausente, con su
 *    motivo (el servidor la rechazaría al pedir la vista previa);
 *  * si dos guardadas caen en la misma columna, se aplica la primera y la otra
 *    queda ausente (el servidor rechazaría la columna «elegida más de una vez»). */
function aplicarResolucion(estado: EstadoLimpiar, nuevas: ColumnaResuelta[]): EstadoLimpiar {
  // Sin la lista de limpiables no se puede decidir: se espera a que llegue
  // (el asistente vuelve a pedir la resolución entonces).
  if (!estado.configuracion || !estado.columnas) return estado;
  const { columnas, aplicar } = fusionarResolucion(estado.configuracion.columnas, nuevas);
  const siguiente: EstadoLimpiar = {
    ...estado,
    configuracion: { ...estado.configuracion, columnas },
  };
  if (aplicar.length === 0) return siguiente;

  const porNombre = new Map(estado.columnas.map((c) => [c.nombre, c]));
  const usadaPor = new Map<string, string>();
  const anuladas = new Set<string>();
  const descartadas: Descartada[] = [];
  const elegidas: ColumnaSolicitada[] = [];

  for (const campo of [...aplicar].sort((a, b) => (a.indice ?? 0) - (b.indice ?? 0))) {
    const indice = campo.indice ?? 0;
    const nombre = propuesta(campo);
    if (nombre === undefined) {
      if (campo.estado === "ausente") {
        descartadas.push({ indice, guardada: campo.guardada, motivo: "no está en este archivo" });
      }
      continue;
    }
    const info = porNombre.get(nombre);
    const anterior = usadaPor.get(nombre);
    let motivo: string | null = null;
    if (!info?.limpiable) {
      motivo = `se emparejó con «${nombre}», que no se puede limpiar porque ${info?.motivo ?? "no es texto"}`;
    } else if (anterior !== undefined) {
      motivo = `se emparejó con «${nombre}», que ya se limpia con las opciones de «${anterior}»`;
    }
    if (motivo) {
      descartadas.push({ indice, guardada: campo.guardada, motivo });
      anuladas.add(claveCampo(campo.campo, campo.indice));
      continue;
    }
    usadaPor.set(nombre, campo.guardada);
    elegidas.push({ nombre, ...(estado.opcionesGuardadas[indice] ?? OPCIONES_POR_DEFECTO) });
  }

  return {
    ...siguiente,
    ...sinResultado(),
    configuracion: {
      ...siguiente.configuracion!,
      // Las anuladas cuentan como ausentes: no se aplican ni se confirman.
      columnas: columnas.map((c) =>
        anuladas.has(claveCampo(c.campo, c.indice))
          ? { ...c, estado: "ausente", columna: null, parecido: null }
          : c,
      ),
    },
    elegidas: enOrden(elegidas, estado.columnas),
    descartadas,
  };
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoLimpiar, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.archivo && estado.columnas);
    case 2:
      return (
        estado.elegidas.length > 0 &&
        estado.elegidas.length <= MAX_COLUMNAS &&
        estado.elegidas.every(haceAlgo) &&
        porConfirmar(estado.configuracion, CAMPOS_LIMPIAR).length === 0 &&
        previaVigente(estado) &&
        (estado.previa?.total_cambian ?? 0) > 0
      );
    case 3:
      return false;
  }
}

function confirmar(
  configuracion: ConfiguracionEnUso | null,
  clave: string,
): ConfiguracionEnUso | null {
  if (!configuracion || configuracion.confirmadas.includes(clave)) return configuracion;
  return { ...configuracion, confirmadas: [...configuracion.confirmadas, clave] };
}

/** Confirma la sugerida que propuso esa columna, si la hay. */
function confirmarColumna(
  configuracion: ConfiguracionEnUso | null,
  nombre: string,
): ConfiguracionEnUso | null {
  const sugerida = configuracion?.columnas.find(
    (c) => c.estado === "sugerida" && c.columna === nombre,
  );
  return sugerida ? confirmar(configuracion, claveCampo(sugerida.campo, sugerida.indice)) : configuracion;
}

/** Un archivo nuevo (u otra hoja) deja pendientes todos los campos: la
 *  configuración se le vuelve a aplicar a él, sin dar nada por confirmado. */
function olvidarArchivo(configuracion: ConfiguracionEnUso | null): ConfiguracionEnUso | null {
  if (!configuracion) return configuracion;
  return {
    ...configuracion,
    columnas: configuracion.columnas.map((c) => ({
      ...c,
      estado: "pendiente",
      columna: null,
      parecido: null,
    })),
    confirmadas: [],
  };
}
