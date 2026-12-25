/** Estado del asistente «Revisar un archivo» y su reductor. */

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
  ColumnaRevision,
  Comparacion,
  FiltroProblemas,
  OpcionesRevision,
  RespuestaColumnasRevision,
  ResumenRevision,
  SalidaRevision,
  SolicitudRevision,
} from "../tipos/revision";

export type Paso = 1 | 2 | 3;
export type DatoComparado = keyof Comparacion;

export const PASOS: { numero: Paso; titulo: string }[] = [
  { numero: 1, titulo: "Cargar archivo" },
  { numero: 2, titulo: "Qué revisar" },
  { numero: 3, titulo: "Problemas" },
];

const DATOS: DatoComparado[] = [
  "curp",
  "nacimiento",
  "sexo",
  "rfc",
  "nombre",
  "paterno",
  "materno",
];

/** Campos de la configuración que hay que confirmar si llegan sugeridos. */
export const CAMPOS_REVISAR = ["columnas", ...DATOS.map((dato) => `comparacion.${dato}`)];

/** El mismo que `max_columnas_revision` del servidor, que es quien decide. */
export const MAX_COLUMNAS = 50;

/** La fecha más antigua que se propone, la misma que en el servidor. */
const DESDE = "1900-01-01";

const NADA: OpcionesRevision = {
  revision: null,
  obligatoria: false,
  sin_repetir: false,
  desde: null,
  hasta: null,
  permitir_futuras: false,
};
const SIN_COMPARAR: Comparacion = {
  curp: null,
  nacimiento: null,
  sexo: null,
  rfc: null,
  nombre: null,
  paterno: null,
  materno: null,
};
const SIN_FILTRO: FiltroProblemas = { nivel: null, columna: null, motivo: null };

export interface ColumnaElegida extends ColumnaRevision {
  /** Lo puso la aplicación y nadie lo ha tocado. */
  propuesta: boolean;
}

/** Algo de la configuración que no se aplicó, y por qué. */
export interface Descartada {
  clave: string;
  guardada: string;
  motivo: string;
}

export interface EstadoRevisar {
  paso: Paso;
  sesion: string | null;
  archivo: InfoArchivo | null;
  /** Las columnas con lo que propone el servidor; nulo hasta que responde. */
  propuestas: RespuestaColumnasRevision | null;
  /** Todas las del archivo, en su orden, con lo elegido en cada una. */
  columnas: ColumnaElegida[];
  comparacion: Comparacion;
  comparacionPropuesta: boolean;
  /** Se cambió a mano algo de lo que se revisa: cambiar de archivo lo tira. */
  aMano: boolean;
  idTarea: string | null;
  progreso: Progreso | null;
  resumen: ResumenRevision | null;
  filtro: FiltroProblemas;
  /** Lo elegido para descargar; nulo: la copia si se puede. */
  salida: SalidaRevision | null;
  descargado: boolean;
  configuracion: ConfiguracionEnUso | null;
  /** Las opciones de cada columna de la configuración, ya validadas por el
   *  servidor, en el mismo orden que sus columnas. */
  opcionesGuardadas: OpcionesRevision[];
  descartadas: Descartada[];
  error: string | null;
}

export const estadoInicial: EstadoRevisar = {
  paso: 1,
  sesion: null,
  archivo: null,
  propuestas: null,
  columnas: [],
  comparacion: SIN_COMPARAR,
  comparacionPropuesta: false,
  aMano: false,
  idTarea: null,
  progreso: null,
  resumen: null,
  filtro: SIN_FILTRO,
  salida: null,
  descargado: false,
  configuracion: null,
  opcionesGuardadas: [],
  descartadas: [],
  error: null,
};

export type Accion =
  | { tipo: "sesion"; valor: string }
  | { tipo: "archivo"; valor: InfoArchivo | null }
  | { tipo: "columnas"; valor: RespuestaColumnasRevision }
  | { tipo: "columna"; nombre: string; cambio: Partial<OpcionesRevision> }
  | { tipo: "comparar"; dato: DatoComparado; valor: string | null }
  | { tipo: "lanzado"; idTarea: string }
  | { tipo: "progreso"; valor: Progreso }
  | { tipo: "cancelado" }
  | { tipo: "resumen"; valor: ResumenRevision }
  /** La tarea o la sesión ya no existen, o el archivo cambió. */
  | { tipo: "tareaPerdida"; mensaje: string }
  | { tipo: "filtro"; cambio: Partial<FiltroProblemas> }
  | { tipo: "salida"; valor: SalidaRevision }
  | { tipo: "descargado" }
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

export function pideAlgo(columna: OpcionesRevision): boolean {
  return columna.revision !== null || columna.obligatoria || columna.sin_repetir;
}

export function rangoAlReves(columna: OpcionesRevision): boolean {
  return (
    columna.revision === "fecha" &&
    Boolean(columna.desde && columna.hasta && columna.desde > columna.hasta)
  );
}

/** Falta elegir con qué se compara la CURP. */
export function comparacionIncompleta(comparacion: Comparacion): boolean {
  return Boolean(comparacion.curp) && DATOS.filter((dato) => comparacion[dato]).length < 2;
}

/** Lo que se envía al servidor. */
export function peticion(estado: EstadoRevisar): SolicitudRevision {
  const { comparacion } = estado;
  // El segundo apellido sólo cuenta con el primero, y éste, con el nombre.
  const paterno = comparacion.nombre && comparacion.paterno;
  return {
    columnas: estado.columnas.filter(pideAlgo).map((columna) => {
      const esFecha = columna.revision === "fecha";
      return {
        nombre: columna.nombre,
        revision: columna.revision,
        obligatoria: columna.obligatoria,
        sin_repetir: columna.sin_repetir,
        // Lo que se puso cuando la columna era de fechas no viaja si ya no lo es.
        desde: esFecha ? columna.desde : null,
        hasta: esFecha ? columna.hasta : null,
        permitir_futuras: esFecha && columna.permitir_futuras,
      };
    }),
    comparacion: comparacion.curp
      ? { ...comparacion, paterno, materno: paterno && comparacion.materno }
      : null,
  };
}

/** Lo elegido se puede revisar tal y como está. */
export function puedeRevisar(estado: EstadoRevisar): boolean {
  const { columnas, comparacion } = peticion(estado);
  return (
    Boolean(estado.propuestas) &&
    (columnas.length > 0 || comparacion !== null) &&
    columnas.length <= MAX_COLUMNAS &&
    !columnas.some(rangoAlReves) &&
    !comparacionIncompleta(estado.comparacion) &&
    // Con la configuración sin aplicar, lo elegido todavía no es lo suyo.
    !configuracionPendiente(estado) &&
    porConfirmar(estado.configuracion, CAMPOS_REVISAR).length === 0
  );
}

export function configuracionPendiente(estado: EstadoRevisar): boolean {
  return Boolean(estado.configuracion?.columnas.some((c) => c.estado === "pendiente"));
}

/** Indica si se puede avanzar desde el paso indicado. */
export function puedeAvanzar(estado: EstadoRevisar, paso: Paso): boolean {
  switch (paso) {
    case 1:
      return Boolean(estado.archivo && estado.propuestas);
    case 2:
      return estado.resumen !== null;
    case 3:
      return false;
  }
}

/** Hay algo que cambiar de archivo, hoja o fila de los nombres tiraría. */
export function sePerderiaAlgo(estado: EstadoRevisar): boolean {
  return estado.aMano || estado.resumen !== null;
}

/** Lo que dice la confirmación antes de tirarlo. */
export const AVISO_DESCARTAR_REVISION =
  "Se descartará lo que eligió para revisar y el resultado de la revisión. Si lo va a repetir con otro archivo, guárdelo antes como configuración.";

/** La revisión sigue en el servidor y alguien tiene que esperarla. */
export function enMarcha(estado: EstadoRevisar): boolean {
  return Boolean(estado.idTarea) && !estado.resumen && estado.progreso?.estado !== "error";
}

export function salidaDe(estado: EstadoRevisar): SalidaRevision {
  return estado.propuestas?.copia ? (estado.salida ?? "copia") : "lista";
}

/** El nombre que se propone al guardar la configuración. */
export function nombreConfiguracion(estado: EstadoRevisar): string {
  const nombres = peticion(estado).columnas.map((c) => c.nombre);
  const resto = nombres.length - 3;
  const lista = nombres.slice(0, 3).join(", ") || "la CURP con sus datos";
  // El servidor admite 120 caracteres.
  return `Revisar ${lista.slice(0, 90)}${resto > 0 ? ` y ${resto} más` : ""}`;
}

/** El archivo de configuración con lo elegido ahora: nombres y opciones. */
export function construirConfiguracion(
  estado: EstadoRevisar,
  nombre: string,
): ArchivoConfiguracion {
  return {
    formato: "crucefuzzy-configuracion",
    version: 1,
    tarea: "revisar",
    nombre,
    guardada: hoy(),
    revisar: peticion(estado),
  };
}

/** Cualquier cambio de archivo o de lo que se revisa deja el resultado sin valor. */
function sinResultado(): Partial<EstadoRevisar> {
  return {
    idTarea: null,
    progreso: null,
    resumen: null,
    filtro: SIN_FILTRO,
    descargado: false,
  };
}

/** Sin nada elegido en ninguna columna. */
function enBlanco(propuestas: RespuestaColumnasRevision): Partial<EstadoRevisar> {
  return {
    columnas: propuestas.columnas.map(({ nombre }) => ({ nombre, ...NADA, propuesta: false })),
    comparacion: SIN_COMPARAR,
    comparacionPropuesta: false,
    aMano: false,
  };
}

function conPropuesta(propuestas: RespuestaColumnasRevision): Partial<EstadoRevisar> {
  return {
    columnas: propuestas.columnas.map(({ ejemplos: _, ...columna }) => ({
      ...columna,
      propuesta: pideAlgo(columna),
    })),
    comparacion: propuestas.comparacion ?? SIN_COMPARAR,
    comparacionPropuesta: propuestas.comparacion !== null,
    aMano: false,
  };
}

export function reductor(estado: EstadoRevisar, accion: Accion): EstadoRevisar {
  switch (accion.tipo) {
    case "sesion":
      return { ...estado, sesion: accion.valor };

    case "archivo":
      return {
        ...estado,
        ...sinResultado(),
        archivo: accion.valor,
        propuestas: null,
        columnas: [],
        comparacion: SIN_COMPARAR,
        comparacionPropuesta: false,
        aMano: false,
        salida: null,
        descartadas: [],
        configuracion: olvidarArchivo(estado.configuracion),
        error: null,
      };

    case "columnas":
      return {
        ...estado,
        ...sinResultado(),
        propuestas: accion.valor,
        // Con una configuración, lo elegido es lo suyo: se aplica al resolverse.
        ...(estado.configuracion ? enBlanco(accion.valor) : conPropuesta(accion.valor)),
      };

    case "columna":
      return {
        ...estado,
        ...sinResultado(),
        aMano: true,
        columnas: estado.columnas.map((columna) => {
          if (columna.nombre !== accion.nombre) return columna;
          const cambiada = { ...columna, ...accion.cambio, propuesta: false };
          // Al pasar a fechas, el mismo comienzo que se propone.
          return accion.cambio.revision === "fecha" && columna.revision !== "fecha"
            ? { ...cambiada, desde: columna.desde ?? DESDE }
            : cambiada;
        }),
        // Ajustar a mano una sugerida cuenta como confirmarla.
        configuracion: confirmarCampo(
          estado.configuracion,
          (c) => c.campo === "columnas" && c.columna === accion.nombre,
        ),
      };

    case "comparar": {
      const comparacion = { ...estado.comparacion };
      // Cada columna, en un solo sitio: la última elección manda.
      for (const dato of DATOS) {
        if (accion.valor !== null && comparacion[dato] === accion.valor) comparacion[dato] = null;
      }
      comparacion[accion.dato] = accion.valor;
      if (!comparacion.nombre) comparacion.paterno = null;
      if (!comparacion.paterno) comparacion.materno = null;
      return {
        ...estado,
        ...sinResultado(),
        comparacion,
        comparacionPropuesta: false,
        aMano: true,
        configuracion: confirmarCampo(estado.configuracion, (c) => {
          const dato = DATOS.find((d) => c.campo === `comparacion.${d}`);
          // También las que esta elección dejó sin efecto.
          return dato !== undefined && (dato === accion.dato || comparacion[dato] !== c.columna);
        }),
      };
    }

    case "lanzado":
      return { ...estado, ...sinResultado(), idTarea: accion.idTarea, error: null };

    case "progreso":
      if (accion.valor.id_tarea !== estado.idTarea) return estado;
      // Si el sondeo vuelve a responder, el aviso de una falla pasajera sobra.
      return {
        ...estado,
        progreso: accion.valor,
        error: accion.valor.estado === "error" ? estado.error : null,
      };

    case "cancelado":
      // Parar no es un error: se vuelve a lo elegido tal y como estaba.
      return { ...estado, ...sinResultado(), error: null };

    case "resumen":
      return { ...estado, resumen: accion.valor, descargado: false, paso: 3, error: null };

    case "tareaPerdida":
      return { ...estado, ...sinResultado(), error: accion.mensaje };

    case "filtro":
      return { ...estado, filtro: { ...estado.filtro, ...accion.cambio } };

    case "salida":
      return { ...estado, salida: accion.valor };

    case "descargado":
      return { ...estado, descargado: true };

    case "configuracionCargada":
      return {
        ...estado,
        ...sinResultado(),
        // Todo pendiente: se empareja cuando se sepa qué columnas hay (véase el
        // asistente), también si el archivo ya estaba.
        configuracion: olvidarArchivo(accion.valor),
        opcionesGuardadas:
          (accion.opciones as { columnas?: OpcionesRevision[] }).columnas ?? [],
        descartadas: [],
      };

    case "configuracionResuelta":
      return aplicarResolucion(estado, accion.columnas);

    case "confirmarSugerencia":
      return {
        ...estado,
        configuracion: confirmarCampo(
          estado.configuracion,
          (c) => claveCampo(c.campo, c.indice) === accion.clave,
        ),
      };

    case "quitarConfiguracion":
      return {
        ...estado,
        // Si no llegó a aplicarse, no hay nada elegido: vuelve lo propuesto.
        ...(estado.propuestas && configuracionPendiente(estado)
          ? conPropuesta(estado.propuestas)
          : {}),
        configuracion: null,
        opcionesGuardadas: [],
        descartadas: [],
      };

    case "paso":
      return { ...estado, paso: accion.valor, error: null };

    case "error":
      return { ...estado, error: accion.valor };
  }
}

/** Aplica lo que el servidor emparejó, en lugar de lo que hubiera. Aquí se decide
 *  lo que él no mira: dos guardadas que caen en la misma columna (vale la primera)
 *  y una comparación a la que le falta una parte. */
function aplicarResolucion(estado: EstadoRevisar, nuevas: ColumnaResuelta[]): EstadoRevisar {
  if (!estado.configuracion || !estado.propuestas) return estado;
  const { columnas: campos, aplicar } = fusionarResolucion(estado.configuracion.columnas, nuevas);
  if (aplicar.length === 0) {
    return { ...estado, configuracion: { ...estado.configuracion, columnas: campos } };
  }

  const descartadas = new Map<string, Descartada>();
  const descartar = (campo: ColumnaResuelta, motivo: string) => {
    const clave = claveCampo(campo.campo, campo.indice);
    if (!descartadas.has(clave)) {
      descartadas.set(clave, { clave, guardada: campo.guardada, motivo });
    }
  };

  const elegidas = new Map<string, OpcionesRevision>();
  const usadaPor = new Map<string, string>();
  const comparacion: Comparacion = { ...SIN_COMPARAR };
  const deLaComparacion = new Map<DatoComparado, ColumnaResuelta>();
  for (const campo of aplicar) {
    const nombre = propuesta(campo);
    if (nombre === undefined) descartar(campo, "no está en este archivo");
    const dato = DATOS.find((d) => campo.campo === `comparacion.${d}`);
    if (dato) {
      deLaComparacion.set(dato, campo);
      if (nombre === undefined) continue;
      if (DATOS.some((d) => comparacion[d] === nombre)) {
        descartar(campo, `se emparejó con «${nombre}», que ya se usa para comparar la CURP`);
      } else comparacion[dato] = nombre;
    } else if (nombre !== undefined) {
      const anterior = usadaPor.get(nombre);
      if (anterior !== undefined) {
        descartar(
          campo,
          `se emparejó con «${nombre}», que ya se revisa con las opciones de «${anterior}»`,
        );
        continue;
      }
      usadaPor.set(nombre, campo.guardada);
      elegidas.set(nombre, estado.opcionesGuardadas[campo.indice ?? 0] ?? NADA);
    }
  }

  // Sin un apellido, la CURP no cuadraría con casi ninguna fila buena: el nombre se
  // compara con todo lo que se guardó, o no se compara.
  const delNombre = (["nombre", "paterno", "materno"] as const).filter((dato) =>
    deLaComparacion.has(dato),
  );
  if (delNombre.some((dato) => !comparacion[dato])) {
    for (const dato of delNombre) {
      if (comparacion[dato]) {
        descartar(deLaComparacion.get(dato)!, "falta otra columna del nombre para compararlo");
      }
      comparacion[dato] = null;
    }
  }
  const quedan = DATOS.filter((dato) => comparacion[dato]);
  if (quedan.length > 0 && (!comparacion.curp || quedan.length < 2)) {
    for (const dato of quedan) {
      descartar(
        deLaComparacion.get(dato)!,
        comparacion.curp ? "no queda con qué comparar la CURP" : "falta la columna de la CURP",
      );
    }
    Object.assign(comparacion, SIN_COMPARAR);
  }

  return {
    ...estado,
    ...sinResultado(),
    configuracion: {
      ...estado.configuracion,
      // Las descartadas cuentan como ausentes: no hay nada que confirmar.
      columnas: campos.map((c) =>
        descartadas.has(claveCampo(c.campo, c.indice))
          ? { ...c, estado: "ausente", columna: null, parecido: null }
          : c,
      ),
    },
    columnas: estado.propuestas.columnas.map(({ nombre }) => ({
      nombre,
      ...(elegidas.get(nombre) ?? NADA),
      propuesta: false,
    })),
    comparacion,
    comparacionPropuesta: false,
    aMano: false,
    descartadas: [...descartadas.values()],
  };
}

/** Da por confirmadas las sugeridas que cumplen `cual`. */
function confirmarCampo(
  configuracion: ConfiguracionEnUso | null,
  cual: (campo: ColumnaResuelta) => boolean,
): ConfiguracionEnUso | null {
  if (!configuracion) return configuracion;
  const claves = configuracion.columnas
    .filter((c) => c.estado === "sugerida" && cual(c))
    .map((c) => claveCampo(c.campo, c.indice))
    .filter((clave) => !configuracion.confirmadas.includes(clave));
  if (claves.length === 0) return configuracion;
  return { ...configuracion, confirmadas: [...configuracion.confirmadas, ...claves] };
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
