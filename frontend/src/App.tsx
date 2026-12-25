import {
  ChevronRight,
  ClipboardCheck,
  Combine,
  CopyCheck,
  GitCompare,
  GitCompareArrows,
  LayoutGrid,
  Layers,
  ListChecks,
  LogOut,
  Split,
  Trash2,
  WandSparkles,
} from "lucide-react";
import { lazy, useCallback, useEffect, useId, useRef, useState } from "react";

import CambiarContrasena from "./acceso/CambiarContrasena";
import MenuUsuario from "./acceso/MenuUsuario";
import PantallaEntrar, {
  PantallaSinAdministrador,
  PantallaSinServidor,
  type MotivoEntrar,
} from "./acceso/PantallaEntrar";

import Alerta from "./componentes/Alerta";
import AvisoDescarga from "./componentes/AvisoDescarga";
import Boton from "./componentes/Boton";
import CargaDiferida from "./componentes/CargaDiferida";
import Dialogo from "./componentes/Dialogo";
import Etiqueta from "./componentes/Etiqueta";
import SelectorTema from "./componentes/SelectorTema";
import { esperarGeneracion } from "./componentes/useGeneracion";
import {
  ErrorApi,
  api,
  apiAcceso,
  apiComparacion,
  apiConsolidacion,
  apiDuplicados,
  apiEstado,
  apiLimpieza,
  apiRevision,
  apiReglas,
  apiUnion,
  escucharEntrada,
  fijarTopeSubida,
} from "./servicios/api";
import type { EstadoAsistente } from "./estado/asistente";
import type { EstadoConsolidar } from "./estado/consolidacion";
import type { EstadoComparar } from "./estado/comparar";
import type { FilasSalida } from "./tipos/duplicados";
import {
  type EstadoDuplicados,
  depuracionDe,
  estadoInicial as estadoInicialDuplicados,
} from "./estado/duplicados";
import type { EstadoLimpiar } from "./estado/limpiar";
import { type EstadoRevisar, salidaDe } from "./estado/revisar";
import type { EstadoReglas } from "./estado/reglas";
import type { EstadoUnir } from "./estado/unir";
import {
  borrarGuardado,
  borrarGuardados,
  guardar,
  guardarUltimaPersona,
  leerGuardado,
  leerUltimaPersona,
  olvidarUltimaPersona,
} from "./servicios/persistencia";
import { anunciarPestanas, escucharPestanas } from "./servicios/pestanas";
import type { LimitesAcceso, Persona, YoRespuesta } from "./tipos/acceso";
import type { FiltrosActividad } from "./tipos/actividad";

type Modo =
  | "inicio"
  | "cruce"
  | "consolidar"
  | "separar"
  | "duplicados"
  | "comparar"
  | "unir"
  | "limpiar"
  | "revisar"
  | "reglas";

type Tarea = Exclude<Modo, "inicio">;

// Cada asistente, y las dos pantallas de administración, se cargan sólo al abrirlos:
// todos juntos eran 502 KB de JavaScript en cada carga, para usar uno. Sus archivos
// salen de /assets/, como el resto (CSP de main.py).
const CARGAR_ASISTENTE = {
  cruce: () => import("./pasos/AsistenteCruce"),
  consolidar: () => import("./consolidacion/AsistenteConsolidacion"),
  separar: () => import("./separar/AsistenteSeparar"),
  duplicados: () => import("./duplicados/AsistenteDuplicados"),
  comparar: () => import("./comparar/AsistenteComparar"),
  unir: () => import("./unir/AsistenteUnir"),
  limpiar: () => import("./limpiar/AsistenteLimpiar"),
  revisar: () => import("./revisar/AsistenteRevisar"),
  reglas: () => import("./reglas/AsistenteReglas"),
} satisfies Record<Tarea, () => Promise<unknown>>;
const AsistenteCruce = lazy(CARGAR_ASISTENTE.cruce);
const AsistenteConsolidacion = lazy(CARGAR_ASISTENTE.consolidar);
const AsistenteSeparar = lazy(CARGAR_ASISTENTE.separar);
const AsistenteDuplicados = lazy(CARGAR_ASISTENTE.duplicados);
const AsistenteComparar = lazy(CARGAR_ASISTENTE.comparar);
const AsistenteUnir = lazy(CARGAR_ASISTENTE.unir);
const AsistenteLimpiar = lazy(CARGAR_ASISTENTE.limpiar);
const AsistenteRevisar = lazy(CARGAR_ASISTENTE.revisar);
const AsistenteReglas = lazy(CARGAR_ASISTENTE.reglas);
const PantallaUsuarios = lazy(() => import("./acceso/PantallaUsuarios"));
const PantallaActividad = lazy(() => import("./acceso/PantallaActividad"));
const PantallaEstado = lazy(() => import("./acceso/PantallaEstado"));

/** Qué se guarda de la aplicación para retomarla tras recargar. */
interface Guardado {
  modo: Modo;
  /** Una sesión del servidor por tarea: así ir a «Otra tarea» no pisa nada
   *  (consolidar y separar usan la misma ranura del servidor). */
  sesiones?: Partial<Record<Tarea, string>>;
  /** Formato anterior, de cuando había una sola sesión. */
  sesion?: string | null;
}

/** Lo que `api.descargarEntero` necesita para bajar un archivo generado. */
type SalidaPreparada = Parameters<typeof api.descargarEntero>[1];

/** Lo que se perdería al terminar una tarea, y cómo evitarlo si se puede. */
interface Pendiente {
  mensaje: string;
  /** Genera la descarga en segundo plano y espera a que termine
   *  (`esperarGeneracion`); con `senal` abortada deja de esperar. Quien llama la
   *  baja entera (`api.descargarEntero`) y sólo entonces borra la sesión: si
   *  algo falla, no se borra nada. */
  preparar?: (sesion: string, senal: AbortSignal) => Promise<SalidaPreparada>;
}

/** Mira el estado guardado de la tarea: es lo mismo que ve la persona. */
function trabajoPendiente(tarea: Tarea): Pendiente | null {
  if (tarea === "cruce") {
    const estado = leerGuardado<EstadoAsistente>("cruce");
    if (!estado?.resumen || estado.descargado || !estado.idTarea) return null;
    const idTarea = estado.idTarea;
    return {
      mensaje: "Todavía no ha descargado el resultado del cruce.",
      preparar: (sesion, senal) => {
        return esperarGeneracion(
          () =>
            api.generarSalida(sesion, idTarea, {
              columnas_a: estado.salidaA,
              columnas_b: estado.salidaB,
              formato: "xlsx",
              solo_sin_cruce: false,
              // Un estado guardado por la versión anterior no las trae.
              decisiones: estado.decisiones ?? [],
            }),
          (generacion) => api.progresoSalida(sesion, idTarea, generacion),
          (generacion) => api.resultadoSalida(sesion, idTarea, generacion),
          undefined,
          senal,
        );
      },
    };
  }
  if (tarea === "unir") {
    const estado = leerGuardado<EstadoUnir>("unir");
    if (!estado?.resumen || estado.descargado || !estado.idTarea) return null;
    const idTarea = estado.idTarea;
    return {
      mensaje: "Todavía no ha descargado el archivo unido.",
      preparar: (sesion, senal) => {
        return esperarGeneracion(
          () => apiUnion.generarSalida(sesion, idTarea, "xlsx"),
          (generacion) => apiUnion.progresoSalida(sesion, idTarea, generacion),
          (generacion) => apiUnion.resultadoSalida(sesion, idTarea, generacion),
          undefined,
          senal,
        );
      },
    };
  }
  if (tarea === "limpiar") {
    const estado = leerGuardado<EstadoLimpiar>("limpiar");
    if (!estado?.resultado || estado.descargado || !estado.idTarea) return null;
    const idTarea = estado.idTarea;
    return {
      mensaje: "Todavía no ha descargado el archivo limpio.",
      preparar: (sesion) => apiLimpieza.resultado(sesion, idTarea),
    };
  }
  if (tarea === "revisar") {
    const estado = leerGuardado<EstadoRevisar>("revisar");
    if (!estado?.resumen || estado.descargado || !estado.idTarea) return null;
    // Sin problemas no hay nada que descargar.
    if (estado.resumen.errores + estado.resumen.por_confirmar === 0) return null;
    const idTarea = estado.idTarea;
    return {
      mensaje: "Todavía no ha descargado los problemas encontrados.",
      preparar: (sesion, senal) => {
        return esperarGeneracion(
          () => apiRevision.generarSalida(sesion, idTarea, salidaDe(estado)),
          (generacion) => apiRevision.progresoSalida(sesion, idTarea, generacion),
          (generacion) => apiRevision.resultadoSalida(sesion, idTarea, generacion),
          undefined,
          senal,
        );
      },
    };
  }
  if (tarea === "reglas") {
    const estado = leerGuardado<EstadoReglas>("reglas");
    if (!estado || estado.paso !== 3 || estado.reglas.length === 0 || estado.descargado) {
      return null;
    }
    const mensaje = "Todavía no ha descargado el archivo con las reglas de captura.";
    // Con la hoja protegida la copia lleva una contraseña que no se guarda en
    // ningún sitio: no se puede generar por la persona, sólo avisar.
    if (estado.proteger) return { mensaje };
    return {
      mensaje,
      preparar: (sesion, senal) => {
        return esperarGeneracion(
          () =>
            apiReglas.generar(sesion, {
              reglas: estado.reglas,
              columnas_captura: estado.columnasCaptura,
              proteger: false,
            }),
          (generacion) => apiReglas.progresoGenerar(sesion, generacion),
          (generacion) => apiReglas.resultadoGenerar(sesion, generacion),
          "No se pudo generar el archivo con las reglas.",
          senal,
        );
      },
    };
  }
  if (tarea === "comparar") {
    const estado = leerGuardado<EstadoComparar>("comparar");
    if (!estado?.resumen || estado.descargado || !estado.idTarea) return null;
    const idTarea = estado.idTarea;
    return {
      mensaje: "Todavía no ha descargado el informe de diferencias.",
      preparar: (sesion, senal) => {
        return esperarGeneracion(
          () => apiComparacion.generarInforme(sesion, idTarea),
          (generacion) => apiComparacion.progresoInforme(sesion, idTarea, generacion),
          (generacion) => apiComparacion.resultadoInforme(sesion, idTarea, generacion),
          "No se pudo generar el informe.",
          senal,
        );
      },
    };
  }
  if (tarea === "duplicados") {
    const guardado = leerGuardado<EstadoDuplicados>("duplicados");
    // Uno guardado por la versión anterior no trae lo de depurar.
    const estado = guardado && { ...estadoInicialDuplicados, ...guardado };
    if (!estado?.resumen || estado.descargado || !estado.idTarea) return null;
    const idTarea = estado.idTarea;
    return {
      mensaje: "Todavía no ha descargado el resultado de los duplicados.",
      preparar: (sesion, senal) => {
        const generar = (filas: FilasSalida) =>
          apiDuplicados.generarSalida(sesion, idTarea, {
            ...depuracionDe(estado),
            formato: estado.formato,
            filas,
          });
        return esperarGeneracion(
          // Si no se quitó ninguna fila no hay archivo de quitadas: va el depurado.
          () =>
            estado.filasSalida === "quitadas"
              ? generar("quitadas").catch(() => generar("depurado"))
              : generar(estado.filasSalida),
          (generacion) => apiDuplicados.progresoSalida(sesion, idTarea, generacion),
          (generacion) => apiDuplicados.resultadoSalida(sesion, idTarea, generacion),
          undefined,
          senal,
        );
      },
    };
  }
  if (tarea === "consolidar") {
    const estado = leerGuardado<EstadoConsolidar>("consolidar");
    if (!estado) return null;
    if (estado.version > 0 && estado.versionDescargada !== estado.version) {
      return {
        mensaje: "Aplicó cambios a su base y no ha descargado el archivo actualizado.",
        preparar: (sesion, senal) => {
          return esperarGeneracion(
            () => apiConsolidacion.generarDescarga(sesion, "formato"),
            (generacion) => apiConsolidacion.progresoDescarga(sesion, generacion),
            (generacion) => apiConsolidacion.resultadoDescarga(sesion, generacion),
            undefined,
            senal,
          );
        },
      };
    }
    if (estado.resumen && !estado.ultimaAplicacion) {
      return {
        mensaje: `Tiene un informe con ${estado.resumen.total_cambios} cambios que todavía no ha aplicado.`,
      };
    }
  }
  return null;
}

/** Dónde está el control de acceso. Con el control apagado («libre») la
 *  aplicación es la de siempre, sin entrar ni cabecera de usuario. */
type EstadoAcceso =
  | { tipo: "comprobando" }
  | { tipo: "libre"; limites: LimitesAcceso }
  | { tipo: "sin-servidor"; mensaje: string }
  | { tipo: "sin-administrador"; mensaje: string }
  | { tipo: "entrar"; motivo: MotivoEntrar; minutosSesion?: number }
  | { tipo: "dentro"; persona: Persona };

/** Falló una comprobación de la entrada estando dentro. `sinRespuesta`: no se
 *  llegó al servidor (y sólo entonces se dice que no responde). */
interface AvisoConexion {
  mensaje: string;
  sinRespuesta: boolean;
}

/** Por qué se vuelve a preguntar quién está dentro. */
type MotivoComprobar = "arranque" | "recomprobar" | "otra-pestana-salio";

function mismaPersona(a: Persona, b: Persona): boolean {
  return (
    a.usuario === b.usuario &&
    a.nombre === b.nombre &&
    a.papel === b.papel &&
    a.debe_cambiar === b.debe_cambiar &&
    a.limites.longitud_minima_contrasena === b.limites.longitud_minima_contrasena &&
    a.limites.longitud_maxima_contrasena === b.limites.longitud_maxima_contrasena &&
    a.limites.minutos_expiracion_sesion === b.limites.minutos_expiracion_sesion &&
    a.limites.tamano_maximo_mb === b.limites.tamano_maximo_mb
  );
}

/** Nada de quien estaba queda en la pestaña. */
function olvidarTodo(): void {
  borrarGuardados();
  olvidarUltimaPersona();
}

function comoPersona(yo: YoRespuesta): Persona {
  return {
    usuario: yo.usuario ?? "",
    nombre: yo.nombre || yo.usuario || "",
    papel: yo.papel ?? "usuario",
    debe_cambiar: yo.debe_cambiar,
    limites: yo.limites,
  };
}

/** Lo guardado en la pestaña es de quien entró la última vez. Si ahora entra
 *  otra persona, se borra antes de pintar nada: no puede ver ni los nombres de
 *  archivo de la anterior (sus sesiones del servidor, además, no son suyas). */
function admitir(persona: Persona): void {
  if (leerUltimaPersona() !== persona.usuario) borrarGuardados();
  guardarUltimaPersona(persona.usuario);
}

/** Arranque: antes de nada se pregunta quién está dentro (`/api/acceso/yo`).
 *
 *  Con el control apagado, la aplicación de siempre. Activado: «Entrar», el
 *  cambio de contraseña obligado o la falta de administrador, según responda.
 *  Después, cualquier 401 `NO_AUTENTICADO` de cualquier petición (lo avisa el
 *  cliente de la API) devuelve a «Entrar» sin borrar lo guardado: si vuelve a
 *  entrar la misma persona, sigue donde estaba. */
export default function App() {
  const [acceso, setAcceso] = useState<EstadoAcceso>({ tipo: "comprobando" });
  // Una comprobación que falla por la red estando dentro no desmonta nada:
  // se avisa y se sigue en cuanto el servidor vuelva a responder.
  const [avisoConexion, setAvisoConexion] = useState<AvisoConexion | null>(null);
  const actual = useRef(acceso);
  useEffect(() => {
    actual.current = acceso;
  });
  // Sólo cuenta la respuesta de la última comprobación lanzada: si se cruzan
  // dos (volver a la pestaña y un aviso de otra), la vieja no pisa a la nueva.
  const turno = useRef(0);
  // Un «salió» de otra pestaña todavía sin resolver. Sobrevive a que otra
  // comprobación (volver a la pestaña) adelante a la suya: su 401 se resuelve
  // igual como «salió», con borrado, y no como una entrada caducada.
  const salioPendiente = useRef(false);

  const comprobar = useCallback(async (motivo: MotivoComprobar = "arranque") => {
    const mio = ++turno.current;
    const previo = actual.current;
    if (motivo === "otra-pestana-salio") salioPendiente.current = true;
    try {
      const yo = await apiAcceso.yo();
      if (mio !== turno.current) return;
      // También con el control apagado: el tope de subida es del servidor.
      fijarTopeSubida(yo.limites.tamano_maximo_mb);
      salioPendiente.current = false;
      setAvisoConexion(null);
      if (!yo.autenticacion) {
        setAcceso({ tipo: "libre", limites: yo.limites });
        return;
      }
      const persona = comoPersona(yo);
      // Si es otra persona (p. ej. entró en otra pestaña), lo de la anterior
      // se borra aquí, antes de pintar nada.
      admitir(persona);
      setAcceso((antes) =>
        antes.tipo === "dentro" && mismaPersona(antes.persona, persona)
          ? antes
          : { tipo: "dentro", persona },
      );
    } catch (error) {
      if (!(error instanceof ErrorApi)) throw error;
      if (mio !== turno.current) return;
      if (error.codigo === "NO_AUTENTICADO") {
        const salio = salioPendiente.current;
        salioPendiente.current = false;
        if (salio) {
          // Salió en otra pestaña de este navegador: aquí tampoco queda nada.
          olvidarTodo();
          setAcceso({ tipo: "entrar", motivo: "salio-otra" });
          return;
        }
        if (previo.tipo === "entrar") return;
        // Quedaba alguien apuntado en la pestaña: es su entrada la que caducó.
        setAcceso({ tipo: "entrar", motivo: leerUltimaPersona() ? "caducada" : "inicio" });
      } else if (error.codigo === "SIN_ADMINISTRADOR") {
        setAcceso({ tipo: "sin-administrador", mensaje: error.message });
      } else if (previo.tipo === "dentro") {
        // «El servidor no responde» sólo si no se llegó a él.
        setAvisoConexion({
          mensaje: error.message,
          sinRespuesta: error.codigo === "SIN_CONEXION",
        });
      } else if (previo.tipo !== "entrar" || motivo === "arranque") {
        setAcceso({ tipo: "sin-servidor", mensaje: error.message });
      }
    }
  }, []);

  useEffect(() => {
    void comprobar();
  }, [comprobar]);

  // Mientras el servidor no responde, se vuelve a preguntar de vez en cuando
  // para quitar el aviso en cuanto vuelva.
  // Fuera de «dentro» no hay nada que conservar: el aviso se quita y se deja
  // de preguntar.
  const dentro = acceso.tipo === "dentro";
  useEffect(() => {
    if (!dentro) setAvisoConexion(null);
  }, [dentro]);
  useEffect(() => {
    if (!avisoConexion || !dentro) return;
    const intervalo = window.setInterval(() => void comprobar("recomprobar"), 10_000);
    return () => window.clearInterval(intervalo);
  }, [avisoConexion, dentro, comprobar]);

  // Las pestañas de este navegador comparten la entrada: lo que haga una vale
  // para todas. Avisan por el canal y, por si no lo hay o el cambio vino de
  // otro navegador, se vuelve a preguntar al volver a la pestaña.
  useEffect(
    () =>
      escucharPestanas((aviso) => {
        if (actual.current.tipo === "libre") return;
        void comprobar(aviso.tipo === "salio" ? "otra-pestana-salio" : "recomprobar");
      }),
    [comprobar],
  );
  useEffect(() => {
    const alVolver = () => {
      if (document.visibilityState !== "visible") return;
      const tipo = actual.current.tipo;
      if (tipo === "libre" || tipo === "comprobando") return;
      void comprobar("recomprobar");
    };
    document.addEventListener("visibilitychange", alVolver);
    return () => document.removeEventListener("visibilitychange", alVolver);
  }, [comprobar]);

  // Sólo con alguien dentro: en «Entrar» un 401 es lo esperado, y al arrancar
  // ya lo trata `comprobar`.
  useEffect(
    () =>
      escucharEntrada((aviso) => {
        if (actual.current.tipo !== "dentro") return;
        if (aviso === "NO_AUTENTICADO") setAcceso({ tipo: "entrar", motivo: "caducada" });
        else void comprobar();
      }),
    [comprobar],
  );

  function reintentar() {
    setAcceso({ tipo: "comprobando" });
    void comprobar();
  }

  if (acceso.tipo === "comprobando") {
    return <div className="min-h-screen bg-fondo" aria-busy="true" />;
  }
  if (acceso.tipo === "libre") return <Aplicacion persona={null} limites={acceso.limites} />;
  if (acceso.tipo === "sin-servidor") {
    return <PantallaSinServidor mensaje={acceso.mensaje} onReintentar={reintentar} />;
  }
  if (acceso.tipo === "sin-administrador") {
    return <PantallaSinAdministrador mensaje={acceso.mensaje} onReintentar={reintentar} />;
  }
  if (acceso.tipo === "entrar") {
    return (
      <PantallaEntrar
        motivo={acceso.motivo}
        usuarioSugerido={acceso.motivo === "caducada" ? leerUltimaPersona() : null}
        minutosSesion={acceso.minutosSesion}
        onEntrar={(yo) => {
          salioPendiente.current = false;
          fijarTopeSubida(yo.limites.tamano_maximo_mb);
          const persona = comoPersona(yo);
          admitir(persona);
          setAcceso({ tipo: "dentro", persona });
          anunciarPestanas({ tipo: "entro", usuario: persona.usuario });
        }}
        onSinAdministrador={(mensaje) => setAcceso({ tipo: "sin-administrador", mensaje })}
      />
    );
  }

  const { persona } = acceso;
  /** Tras «Salir»: nada de esta persona queda en la pestaña, y las demás
   *  pestañas se enteran. Si la entrada ya había caducado, el servidor no
   *  borró nada (no sabía de quién era la petición), y se dice así. */
  const alSalir = (yaCaducada: boolean) => {
    olvidarTodo();
    setAcceso({
      tipo: "entrar",
      motivo: yaCaducada ? "salio-caducada" : "salio",
      minutosSesion: persona.limites.minutos_expiracion_sesion,
    });
    anunciarPestanas({ tipo: "salio" });
  };

  if (persona.debe_cambiar) {
    return (
      <CambiarContrasena
        persona={persona}
        obligado
        onHecho={() => {
          anunciarPestanas({ tipo: "entro", usuario: persona.usuario });
          void comprobar("recomprobar");
        }}
        onSalir={async () => {
          // Si falla por otra cosa, la entrada sigue abierta: no se finge
          // salir, y el error lo muestra la pantalla.
          try {
            await apiAcceso.salir();
          } catch (error) {
            if (error instanceof ErrorApi && error.codigo === "NO_AUTENTICADO") {
              alSalir(true);
              return;
            }
            throw error;
          }
          alSalir(false);
        }}
      />
    );
  }

  return (
    <Aplicacion
      key={persona.usuario}
      persona={persona}
      limites={persona.limites}
      avisoConexion={dentro ? avisoConexion : null}
      onSalida={alSalir}
      onRecomprobar={() => void comprobar("recomprobar")}
    />
  );
}

/** El aviso cuando no se pudo bajar lo pendiente: no se borra nada. */
/** En qué va «Descargar y terminar» o «Descargar y salir»: el servidor prepara
 *  el archivo (se puede cancelar) o el navegador lo está bajando (ya no). */
type FaseDescarga = "preparando" | "bajando";

const TEXTO_FASE_DESCARGA: Record<FaseDescarga, string> = {
  preparando:
    "Preparando el archivo en el servidor… Puede tardar con archivos grandes. Si cancela, no se borra nada.",
  bajando: "Descargando el archivo… Después se borrarán los datos.",
};

function mensajeDescargaFallida(pendiente: Pendiente, error: unknown): string {
  const motivo = error instanceof ErrorApi ? ` (${error.message})` : "";
  return `${pendiente.mensaje} No se pudo descargar${motivo}; no se borró nada. Vuelva a la tarea y descárguelo desde allí.`;
}

/** Verdadero en cuanto hay contenido pasando por debajo de la cabecera: es
 *  cuando tiene sentido marcar su borde, no antes. */
function useDesplazado(): boolean {
  const [desplazado, setDesplazado] = useState(false);
  useEffect(() => {
    const actualizar = () => setDesplazado(window.scrollY > 4);
    actualizar();
    window.addEventListener("scroll", actualizar, { passive: true });
    return () => window.removeEventListener("scroll", actualizar);
  }, []);
  return desplazado;
}

/** Lo que se ve en lugar de las tareas, desde el menú de la persona. */
type PantallaCuenta = "usuarios" | "actividad" | "estado" | "contrasena";

const TITULOS_CUENTA: Record<PantallaCuenta, string> = {
  usuarios: "Usuarios",
  actividad: "Actividad",
  estado: "Estado del servidor",
  contrasena: "Cambiar la contraseña",
};

const NOMBRES_TAREA: Record<Tarea, string> = {
  cruce: "Cruzar",
  consolidar: "Consolidar",
  separar: "Separar",
  duplicados: "Duplicados",
  comparar: "Comparar",
  unir: "Unir",
  limpiar: "Limpiar",
  revisar: "Revisar",
  reglas: "Reglas",
};

/** Lo que se perdería al salir: cada tarea abierta con su pendiente, si lo tiene. */
interface ConfirmarSalida {
  pendientes: { tarea: Tarea; pendiente: Pendiente }[];
  /** Sin tareas abiertas en esta pestaña: el aviso habla sólo de las otras. */
  sinTareasAqui: boolean;
}

function Aplicacion({
  persona,
  limites,
  avisoConexion = null,
  onSalida,
  onRecomprobar,
}: {
  /** Nula con el control de acceso apagado: sin cabecera de usuario ni «Salir». */
  persona: Persona | null;
  /** Las cifras de `config.py` que se anuncian (p. ej. lo que tardan en
   *  borrarse los archivos); vienen con `/api/acceso/yo`. */
  limites: LimitesAcceso;
  /** La última comprobación de la entrada falló (sin respuesta o con error). */
  avisoConexion?: AvisoConexion | null;
  /** Tras salir; `yaCaducada` si la entrada ya no valía (no se borró nada). */
  onSalida?: (yaCaducada: boolean) => void;
  onRecomprobar?: () => void;
}) {
  const [modo, setModo] = useState<Modo>("inicio");
  const [pantallaCuenta, setPantallaCuenta] = useState<PantallaCuenta | null>(null);
  const [confirmandoSalida, setConfirmandoSalida] = useState<ConfirmarSalida | null>(null);
  const [saliendo, setSaliendo] = useState(false);
  const [descargaAlSalir, setDescargaAlSalir] = useState<FaseDescarga | null>(null);
  const [errorSalida, setErrorSalida] = useState<string | null>(null);
  const [papelPerdido, setPapelPerdido] = useState(false);
  const [avisosServidor, setAvisosServidor] = useState(0);
  const [filtrosActividad, setFiltrosActividad] = useState<Partial<FiltrosActividad>>();
  const administra = persona?.papel === "administrador";
  // Al entrar y al abrir el menú. Si falla no se dice: nadie lo pidió, y la pantalla de
  // estado sí lo dirá.
  const mirarAvisos = useCallback(() => {
    if (!administra) {
      setAvisosServidor(0);
      return;
    }
    apiEstado
      .leer()
      .then((estado) => setAvisosServidor(estado.avisos.length))
      .catch(() => {});
  }, [administra]);
  useEffect(mirarAvisos, [mirarAvisos]);
  const [sesiones, setSesiones] = useState<Partial<Record<Tarea, string>>>({});
  // Mientras se comprueba si las sesiones guardadas siguen vivas no se pinta
  // ningún asistente: si se pintara, arrancaría vacío y pisaría lo guardado.
  const [restaurando, setRestaurando] = useState(true);
  const [sesionCaducada, setSesionCaducada] = useState(false);
  // Cierre del momento de más peso: tras borrar, se dice que se borró.
  const [datosBorrados, setDatosBorrados] = useState(false);
  const [contrasenaCambiada, setContrasenaCambiada] = useState(false);
  const [confirmando, setConfirmando] = useState<Pendiente | "sin-pendientes" | null>(null);
  const [borrando, setBorrando] = useState(false);
  const [descargaAlTerminar, setDescargaAlTerminar] = useState<FaseDescarga | null>(null);
  // La descarga generada del paso, en cola o generándose: «Descargar y terminar»
  // lanzaría otra a la vez, así que «Terminar y borrar» espera a que acabe.
  const [descargaEnMarcha, setDescargaEnMarcha] = useState(false);
  // La espera de la generación en curso de «Descargar y terminar» o «Descargar y
  // salir»: «Cancelar» la aborta mientras se prepara el archivo.
  const esperaDescarga = useRef<AbortController | null>(null);
  const creacionEnCurso = useRef<Partial<Record<Tarea, Promise<string>>>>({});
  const desplazado = useDesplazado();
  const tarea: Tarea | null = modo === "inicio" ? null : modo;
  const sesion = tarea ? (sesiones[tarea] ?? null) : null;

  // Retomar tras recargar: el servidor guarda cada sesión un rato
  // (`limites.minutos_expiracion_sesion`), así que
  // un F5 no debe tirar el trabajo. Las que ya caducaron se olvidan y se dice.
  useEffect(() => {
    const guardado = leerGuardado<Guardado>("app");
    // El asistente que la pestaña tenía abierto se pide ya, a la vez que se comprueban
    // las sesiones: al recargar no se espera un viaje más. Si falla, ya lo dirá
    // CargaDiferida al mostrarlo.
    if (guardado && guardado.modo !== "inicio") {
      CARGAR_ASISTENTE[guardado.modo]?.().catch(() => {});
    }
    const previas: Partial<Record<Tarea, string>> = { ...(guardado?.sesiones ?? {}) };
    if (guardado?.sesion && guardado.modo !== "inicio") previas[guardado.modo] = guardado.sesion;
    const pares = Object.entries(previas) as [Tarea, string][];
    if (!guardado || pares.length === 0) {
      borrarGuardados();
      setRestaurando(false);
      return;
    }
    Promise.all(
      pares.map(([clave, identificador]) =>
        apiConsolidacion
          .estado(identificador)
          .then(() => [clave, identificador] as const)
          .catch((error: unknown) => {
            // Con la entrada caducada no se sabe si la sesión vive: se
            // conserva, y el cliente de la API ya lleva a «Entrar».
            if (error instanceof ErrorApi && error.codigo === "NO_AUTENTICADO") {
              return [clave, identificador] as const;
            }
            borrarGuardado(clave);
            return null;
          }),
      ),
    )
      .then((resultados) => {
        const vivas = Object.fromEntries(
          resultados.filter((par): par is readonly [Tarea, string] => par !== null),
        ) as Partial<Record<Tarea, string>>;
        setSesiones(vivas);
        const volverA = guardado.modo;
        if (volverA !== "inicio" && !vivas[volverA] && previas[volverA]) {
          setSesionCaducada(true);
          setModo("inicio");
        } else {
          setModo(volverA);
        }
      })
      .finally(() => setRestaurando(false));
  }, []);

  useEffect(() => {
    if (!restaurando) guardar("app", { modo, sesiones } satisfies Guardado);
  }, [modo, sesiones, restaurando]);

  // La pestaña dice en qué se está, como la cabecera.
  const subtitulo = pantallaCuenta ? TITULOS_CUENTA[pantallaCuenta] : SUBTITULOS[modo];
  useEffect(() => {
    document.title =
      modo === "inicio" && !pantallaCuenta ? "CruceFuzzy" : `${subtitulo} · CruceFuzzy`;
  }, [modo, pantallaCuenta, subtitulo]);

  // Cerrar la pestaña con archivos cargados pierde el trabajo (y lo deja en el
  // servidor hasta que caduque): el navegador pregunta antes. Recargar ya no
  // pierde nada, pero el navegador no distingue una cosa de otra.
  const hayTrabajo = Object.keys(sesiones).length > 0;
  useEffect(() => {
    if (!hayTrabajo) return;
    const avisar = (evento: BeforeUnloadEvent) => {
      evento.preventDefault();
      evento.returnValue = "";
    };
    window.addEventListener("beforeunload", avisar);
    return () => window.removeEventListener("beforeunload", avisar);
  }, [hayTrabajo]);

  /** Crea la sesión de la tarea la primera vez que hace falta.
   *
   * Se guarda la promesa en curso porque si el usuario suelta varios archivos a
   * la vez, todas las subidas llaman aquí antes de que el estado se haya
   * actualizado: sin esto se crearían varias sesiones y cada archivo acabaría
   * en una distinta.
   */
  const asegurarSesion = useCallback(async () => {
    if (!tarea) throw new Error("No hay ninguna tarea abierta.");
    if (sesion) return sesion;
    const enCurso = creacionEnCurso.current[tarea];
    if (enCurso) return enCurso;
    const promesa = api
      .crearSesion()
      .then((respuesta) => {
        setSesiones((actuales) => ({ ...actuales, [tarea]: respuesta.identificador }));
        return respuesta.identificador;
      })
      .finally(() => {
        delete creacionEnCurso.current[tarea];
      });
    creacionEnCurso.current[tarea] = promesa;
    return promesa;
  }, [tarea, sesion]);

  /** Borra la tarea actual del servidor y vuelve al inicio. Las demás tareas
   *  en curso no se tocan. */
  const terminar = useCallback(async () => {
    if (!tarea) return;
    setBorrando(true);
    if (sesion) {
      try {
        await api.eliminarSesion(sesion);
      } catch (error) {
        if (!(error instanceof ErrorApi)) throw error;
        // Si la sesión ya había caducado, el objetivo está cumplido igualmente.
      }
    }
    borrarGuardado(tarea);
    setSesiones(({ [tarea]: _, ...resto }) => resto);
    setModo("inicio");
    setBorrando(false);
    setConfirmando(null);
    setDatosBorrados(Boolean(sesion));
  }, [tarea, sesion]);

  /** Prepara la descarga del pendiente y la baja entera, avisando de la fase
   *  (`alCambiar`). Verdadero si el archivo ya está en el navegador; falso si se
   *  canceló mientras se preparaba. Una falla sube tal cual. */
  async function prepararYBajar(
    sesionPendiente: string,
    pendiente: Pendiente,
    alCambiar: (fase: FaseDescarga | null) => void,
  ): Promise<boolean> {
    if (!pendiente.preparar) return false;
    esperaDescarga.current?.abort();
    const control = new AbortController();
    esperaDescarga.current = control;
    try {
      alCambiar("preparando");
      let salida: SalidaPreparada;
      try {
        salida = await pendiente.preparar(sesionPendiente, control.signal);
      } catch (error) {
        if (control.signal.aborted) return false;
        throw error;
      }
      if (control.signal.aborted) return false;
      // Desde aquí ya no se cancela: se baja entera y después se borra.
      alCambiar("bajando");
      await api.descargarEntero(sesionPendiente, salida);
      return true;
    } finally {
      if (esperaDescarga.current === control) esperaDescarga.current = null;
    }
  }

  /** «Cancelar» mientras se prepara el archivo: se deja de esperar y no se
   *  borra nada. Con el archivo ya bajando, el diálogo no deja cancelar. */
  function dejarDeEsperarDescarga() {
    esperaDescarga.current?.abort();
    esperaDescarga.current = null;
    setDescargaAlTerminar(null);
    setDescargaAlSalir(null);
  }

  async function descargarYTerminar(pendiente: Pendiente) {
    if (!sesion || !pendiente.preparar) return;
    try {
      // Entera antes de borrar: si se borrara antes, la descarga se perdería.
      if (!(await prepararYBajar(sesion, pendiente, setDescargaAlTerminar))) return;
    } catch (error) {
      setDescargaAlTerminar(null);
      setConfirmando({ mensaje: mensajeDescargaFallida(pendiente, error) });
      return;
    }
    setDescargaAlTerminar(null);
    await terminar();
  }

  /** Sin nada cargado no hay nada que perder: se vuelve al inicio sin preguntar. */
  function pedirTerminar() {
    if (!tarea || !sesion) {
      setModo("inicio");
      return;
    }
    setConfirmando(trabajoPendiente(tarea) ?? "sin-pendientes");
  }

  /** Abre una pantalla de la cuenta en lugar de las tareas. Las tareas no se
   *  tocan: es como «Otra tarea». */
  function abrirCuenta(pantalla: PantallaCuenta) {
    setModo("inicio");
    setDatosBorrados(false);
    setSesionCaducada(false);
    setContrasenaCambiada(false);
    setPapelPerdido(false);
    setErrorSalida(null);
    setPantallaCuenta(pantalla);
  }

  /** «Salir» cierra la entrada y el servidor borra las sesiones de trabajo de
   *  la persona: si hay algo sin descargar, se pregunta como al terminar.
   *
   *  Se pregunta siempre, también sin tareas abiertas en esta pestaña: el
   *  servidor borra *todas* las sesiones de la persona, también las de sus
   *  otras pestañas o equipos, y desde aquí no se ve si las tiene. */
  function pedirSalir() {
    setErrorSalida(null);
    const abiertas = Object.keys(sesiones) as Tarea[];
    const pendientes = abiertas.flatMap((abierta) => {
      const pendiente = trabajoPendiente(abierta);
      return pendiente ? [{ tarea: abierta, pendiente }] : [];
    });
    setConfirmandoSalida({ pendientes, sinTareasAqui: abiertas.length === 0 });
  }

  async function salir() {
    if (saliendo) return;
    setSaliendo(true);
    let yaCaducada = false;
    try {
      await apiAcceso.salir();
    } catch (error) {
      if (!(error instanceof ErrorApi)) throw error;
      // Si la entrada ya no valía, ya está fuera (aunque el servidor no borró
      // nada). Con cualquier otra falla no se finge haber salido: la entrada
      // seguiría abierta en el servidor.
      if (error.codigo !== "NO_AUTENTICADO") {
        setSaliendo(false);
        setConfirmandoSalida(null);
        setErrorSalida(error.message);
        return;
      }
      yaCaducada = true;
    }
    onSalida?.(yaCaducada);
  }

  async function descargarYSalir(tareaPendiente: Tarea, pendiente: Pendiente) {
    const sesionPendiente = sesiones[tareaPendiente];
    if (!sesionPendiente || !pendiente.preparar) return;
    try {
      // Entera antes de salir, que borra la sesión que la sirve.
      if (!(await prepararYBajar(sesionPendiente, pendiente, setDescargaAlSalir))) return;
    } catch (error) {
      setDescargaAlSalir(null);
      setConfirmandoSalida({
        pendientes: [
          {
            tarea: tareaPendiente,
            pendiente: { mensaje: mensajeDescargaFallida(pendiente, error) },
          },
        ],
        sinTareasAqui: false,
      });
      return;
    }
    setDescargaAlSalir(null);
    await salir();
  }

  if (restaurando) {
    return <div className="min-h-screen bg-fondo" aria-busy="true" />;
  }

  const pendientesSalida = confirmandoSalida?.pendientes ?? [];
  const unicoPendiente =
    pendientesSalida.length === 1 && pendientesSalida[0].pendiente.preparar
      ? pendientesSalida[0]
      : null;

  const pendiente = confirmando && confirmando !== "sin-pendientes" ? confirmando : null;

  return (
    <div data-tarea={modo === "inicio" ? undefined : modo} className="flex min-h-screen flex-col bg-fondo">
      <header
        data-desplazado={desplazado ? "si" : "no"}
        className="material borde-desplazamiento sticky top-0 z-30"
      >
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-2 px-5 sm:gap-3">
          <IconoApp modo={modo} />
          <div className="mr-auto min-w-0">
            <h1 className="truncate text-[0.9375rem] leading-tight font-semibold tracking-[-0.01em]">
              CruceFuzzy
            </h1>
            <p className="truncate text-xs leading-tight text-tenue" title={subtitulo}>
              {subtitulo}
            </p>
          </div>
          {tarea && (
            // En el celular, como en una barra de iOS: el icono y debajo una
            // palabra, con 44 px de alto para el dedo. Nunca un icono suelto: una
            // papelera roja sin texto junto a la navegación invita a equivocarse.
            <>
              <Boton
                tono="sutil"
                onClick={() => setModo("inicio")}
                icono={<LayoutGrid size={15} />}
                title="Volver al inicio sin borrar nada"
                className={`shrink-0 whitespace-nowrap ${BOTON_BARRA_MOVIL}`}
              >
                <span className="sm:hidden">Inicio</span>
                <span className="max-sm:hidden">Otra tarea</span>
              </Boton>
              <Boton
                tono="sutil"
                onClick={pedirTerminar}
                disabled={descargaEnMarcha}
                icono={<Trash2 size={15} />}
                title={
                  descargaEnMarcha
                    ? "Espere a que termine de prepararse la descarga"
                    : "Borrar los archivos de esta tarea del servidor"
                }
                className={`shrink-0 whitespace-nowrap ${descargaEnMarcha ? "" : "text-fallo!"} ${BOTON_BARRA_MOVIL}`}
              >
                <span className="md:hidden">Borrar</span>
                <span className="max-md:hidden">Terminar y borrar</span>
              </Boton>
              <span aria-hidden className="h-5 w-px shrink-0 bg-borde max-sm:hidden" />
            </>
          )}
          {/* Dentro de una tarea, en el celular no cabe junto al nombre de la
              tarea: se cambia desde el inicio (y por defecto sigue al sistema). */}
          <div className={tarea ? "max-sm:hidden" : undefined}>
            <SelectorTema />
          </div>
          {persona && (
            <MenuUsuario
              persona={persona}
              saliendo={saliendo && confirmandoSalida === null}
              onCambiarContrasena={() => abrirCuenta("contrasena")}
              onUsuarios={() => abrirCuenta("usuarios")}
              onActividad={() => {
                setFiltrosActividad(undefined);
                abrirCuenta("actividad");
              }}
              onEstado={() => abrirCuenta("estado")}
              avisos={administra ? avisosServidor : 0}
              onAbrir={mirarAvisos}
              onSalir={pedirSalir}
            />
          )}
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-5 pt-8 pb-10">
        <AvisoDescarga />
        {avisoConexion && (
          <div className="desplegar mb-6">
            <Alerta
              tono="aviso"
              titulo={
                avisoConexion.sinRespuesta
                  ? "El servidor no responde"
                  : "El servidor tuvo un problema; se vuelve a intentar"
              }
            >
              {avisoConexion.mensaje} Lo que tiene en pantalla se conserva;{" "}
              {avisoConexion.sinRespuesta
                ? "en cuanto vuelva a responder, podrá seguir."
                : "se vuelve a comprobar dentro de un momento."}
            </Alerta>
          </div>
        )}
        {papelPerdido && (
          <div className="desplegar mb-6">
            <Alerta tono="aviso" titulo="Ya no es administrador">
              Otra persona administradora le quitó ese papel. Puede seguir usando la aplicación.
            </Alerta>
          </div>
        )}
        {errorSalida && (
          <div className="desplegar mb-6">
            <Alerta tono="error" titulo="No se pudo salir">
              {errorSalida} Sigue dentro: vuelva a intentarlo dentro de un momento.
            </Alerta>
          </div>
        )}
        <CargaDiferida>
        {persona && pantallaCuenta === "usuarios" && persona.papel === "administrador" && (
          <PantallaUsuarios
            persona={persona}
            onVolver={() => setPantallaCuenta(null)}
            onCambioPropio={(perdido) => {
              setPantallaCuenta(null);
              setPapelPerdido(perdido);
              onRecomprobar?.();
            }}
          />
        )}
        {persona && pantallaCuenta === "actividad" && persona.papel === "administrador" && (
          <PantallaActividad
            // Desde el menú, sin los filtros con que se abrió desde el estado.
            key={filtrosActividad ? "filtrada" : "entera"}
            persona={persona}
            filtrosIniciales={filtrosActividad}
            onVolver={() => setPantallaCuenta(null)}
            onPapelPerdido={() => {
              setPantallaCuenta(null);
              setPapelPerdido(true);
              onRecomprobar?.();
            }}
          />
        )}
        {persona && pantallaCuenta === "estado" && persona.papel === "administrador" && (
          <PantallaEstado
            onVolver={() => setPantallaCuenta(null)}
            onPapelPerdido={() => {
              setPantallaCuenta(null);
              setPapelPerdido(true);
              onRecomprobar?.();
            }}
            onVerActividad={(filtros) => {
              setFiltrosActividad(filtros);
              setPantallaCuenta("actividad");
            }}
            onEstado={(estado) => setAvisosServidor(estado.avisos.length)}
          />
        )}
        </CargaDiferida>
        {persona && pantallaCuenta === "contrasena" && (
          <CambiarContrasena
            persona={persona}
            obligado={false}
            onHecho={() => {
              setPantallaCuenta(null);
              setContrasenaCambiada(true);
            }}
            onVolver={() => setPantallaCuenta(null)}
          />
        )}
        {modo === "inicio" && !pantallaCuenta && (
          <>
            {contrasenaCambiada && (
              <div ref={enfocarAlMontar} tabIndex={-1} className="desplegar mb-6 outline-none">
                <Alerta tono="exito" titulo="Contraseña cambiada">
                  Úsela la próxima vez que entre. Su entrada en otros navegadores se cerró.
                </Alerta>
              </div>
            )}
            {datosBorrados && (
              // El foco va al mensaje, no al título: es lo que acaba de pasar.
              <div ref={enfocarAlMontar} tabIndex={-1} className="desplegar mb-6 outline-none">
                <Alerta tono="exito" titulo="Se borraron los archivos de este servidor">
                  Lo que ya descargó sigue en su equipo. Puede empezar otra tarea cuando quiera.
                </Alerta>
              </div>
            )}
            {sesionCaducada && (
              <div className="desplegar mb-6">
                <Alerta tono="aviso" titulo="La sesión anterior ya no estaba disponible">
                  Pasaron más de {limites.minutos_expiracion_sesion} minutos sin actividad y
                  el servidor borró sus archivos, como hace siempre. Puede empezar de nuevo.
                </Alerta>
              </div>
            )}
            <Inicio
              enfocar={!datosBorrados && !contrasenaCambiada}
              enCurso={new Set(Object.keys(sesiones) as Tarea[])}
              onElegir={(elegido) => {
                setSesionCaducada(false);
                setDatosBorrados(false);
                setContrasenaCambiada(false);
                setModo(elegido);
              }}
            />
          </>
        )}
        <CargaDiferida>
        {modo === "cruce" && (
          <AsistenteCruce
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        {modo === "consolidar" && (
          <AsistenteConsolidacion
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        {modo === "separar" && (
          <AsistenteSeparar
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
          />
        )}
        {modo === "duplicados" && (
          <AsistenteDuplicados
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        {modo === "comparar" && (
          <AsistenteComparar
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        {modo === "unir" && (
          <AsistenteUnir
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        {modo === "limpiar" && (
          <AsistenteLimpiar asegurarSesion={asegurarSesion} onInicio={() => setModo("inicio")} />
        )}
        {modo === "revisar" && (
          <AsistenteRevisar
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        {modo === "reglas" && (
          <AsistenteReglas
            asegurarSesion={asegurarSesion}
            onInicio={() => setModo("inicio")}
            onDescargaEnMarcha={setDescargaEnMarcha}
          />
        )}
        </CargaDiferida>
      </main>

      <Dialogo
        abierto={confirmando !== null}
        destructivo
        cargando={borrando}
        icono={<Trash2 size={20} className="text-fallo" />}
        titulo={pendiente ? "Hay trabajo sin descargar" : "¿Terminar y borrar los datos?"}
        textoConfirmar={pendiente ? "Borrar sin descargar" : "Terminar y borrar"}
        onConfirmar={terminar}
        onCancelar={() => {
          dejarDeEsperarDescarga();
          setConfirmando(null);
        }}
        alternativa={
          pendiente?.preparar
            ? {
                texto: "Descargar y terminar",
                onClick: () => void descargarYTerminar(pendiente),
                cargando: descargaAlTerminar !== null,
                cancelable: descargaAlTerminar === "preparando",
                estado: descargaAlTerminar ? TEXTO_FASE_DESCARGA[descargaAlTerminar] : undefined,
              }
            : undefined
        }
      >
        {pendiente
          ? `${pendiente.mensaje} Si termina ahora, se borra del servidor y no se podrá recuperar.`
          : "Los archivos de esta tarea se borran del servidor ahora, sin esperar a que caduquen. Lo que ya descargó no se ve afectado."}
      </Dialogo>

      <Dialogo
        abierto={confirmandoSalida !== null}
        destructivo
        cargando={saliendo}
        icono={<LogOut size={20} className="text-fallo" />}
        titulo={
          pendientesSalida.length > 0 ? "Hay trabajo sin descargar" : "¿Salir y borrar los datos?"
        }
        textoConfirmar={pendientesSalida.length > 0 ? "Salir sin descargar" : "Salir y borrar"}
        onConfirmar={() => void salir()}
        onCancelar={() => {
          dejarDeEsperarDescarga();
          setConfirmandoSalida(null);
        }}
        alternativa={
          unicoPendiente
            ? {
                texto: "Descargar y salir",
                onClick: () =>
                  void descargarYSalir(unicoPendiente.tarea, unicoPendiente.pendiente),
                cargando: descargaAlSalir !== null,
                cancelable: descargaAlSalir === "preparando",
                estado: descargaAlSalir ? TEXTO_FASE_DESCARGA[descargaAlSalir] : undefined,
              }
            : undefined
        }
      >
        {pendientesSalida.length > 0 ? (
          <>
            {pendientesSalida.length === 1 ? (
              <p>{pendientesSalida[0].pendiente.mensaje}</p>
            ) : (
              <ul className="mt-1 flex flex-col gap-1 text-left">
                {pendientesSalida.map(({ tarea: conPendiente, pendiente }) => (
                  <li key={conPendiente}>
                    <span className="font-semibold text-tinta">
                      {NOMBRES_TAREA[conPendiente]}:
                    </span>{" "}
                    {pendiente.mensaje}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2">
              Al salir se borran del servidor los archivos de todas sus tareas, también los de sus
              otras pestañas o equipos, y no se podrán recuperar.
            </p>
          </>
        ) : confirmandoSalida?.sinTareasAqui ? (
          "Saldrá de la aplicación y se borrarán del servidor sus archivos, también los de sus otras pestañas o equipos, sin esperar a que caduquen. Lo que ya descargó no se ve afectado."
        ) : (
          "Al salir se borran del servidor los archivos de sus tareas en curso, también los de sus otras pestañas o equipos, sin esperar a que caduquen. Lo que ya descargó no se ve afectado."
        )}
      </Dialogo>

      <footer className="pie mx-auto w-full max-w-6xl px-5 pb-8 text-xs">
        Los archivos se guardan en un directorio temporal aislado y se eliminan al terminar
        o a los {limites.minutos_expiracion_sesion} minutos de inactividad. Ningún dato sale de
        este servidor.
      </footer>
    </div>
  );
}

/** Botones de la cabecera en el celular: icono encima, palabra debajo. */
const BOTON_BARRA_MOVIL =
  "max-sm:min-h-11 max-sm:min-w-12 max-sm:flex-col max-sm:gap-0.5 max-sm:px-2 max-sm:py-1 max-sm:text-[0.6875rem]";

const SUBTITULOS: Record<Modo, string> = {
  inicio: "Procesamiento local, sin salir de este servidor",
  cruce: "Cruzar dos archivos",
  consolidar: "Consolidar un archivo base",
  separar: "Separar un archivo",
  duplicados: "Encontrar duplicados",
  comparar: "Comparar dos versiones",
  unir: "Unir varios archivos",
  limpiar: "Limpiar columnas",
  revisar: "Revisar un archivo",
  reglas: "Poner reglas de captura",
};

/** Cada trabajo con su color y su símbolo, los mismos en la cabecera y en la
 *  tarjeta de inicio: así se reconoce dónde se está. */
const ASPECTO: Record<Modo, { color: string; icono: (tamano: number) => React.ReactNode }> = {
  inicio: { color: "bg-acento", icono: (tamano) => <GitCompareArrows size={tamano} /> },
  cruce: { color: "bg-acento", icono: (tamano) => <GitCompareArrows size={tamano} /> },
  consolidar: { color: "bg-indigo", icono: (tamano) => <Layers size={tamano} /> },
  separar: { color: "bg-verde", icono: (tamano) => <Split size={tamano} /> },
  duplicados: { color: "bg-verdeazulado", icono: (tamano) => <CopyCheck size={tamano} /> },
  comparar: { color: "bg-violeta", icono: (tamano) => <GitCompare size={tamano} /> },
  unir: { color: "bg-frambuesa", icono: (tamano) => <Combine size={tamano} /> },
  limpiar: { color: "bg-ambar", icono: (tamano) => <WandSparkles size={tamano} /> },
  revisar: { color: "bg-pizarra", icono: (tamano) => <ClipboardCheck size={tamano} /> },
  reglas: { color: "bg-oliva", icono: (tamano) => <ListChecks size={tamano} /> },
};

/** Icono de la aplicación: un cuadrado redondeado con el símbolo en blanco,
 *  del color del trabajo en curso. */
function IconoApp({ modo }: { modo: Modo }) {
  return (
    <span
      aria-hidden
      className={`flex size-8 shrink-0 items-center justify-center rounded-[0.5625rem] text-sobre-acento shadow-[inset_0_0_0_0.5px_rgb(0_0_0/0.08)] transition-colors duration-300 ${ASPECTO[modo].color}`}
    >
      {ASPECTO[modo].icono(17)}
    </span>
  );
}

/** Lleva el foco al elemento en cuanto aparece, un ciclo después por lo mismo
 *  que en `Inicio`. */
function enfocarAlMontar(elemento: HTMLElement | null) {
  if (elemento) window.setTimeout(() => elemento.focus({ preventScroll: true }), 0);
}

function Inicio({
  enfocar,
  enCurso,
  onElegir,
}: {
  enfocar: boolean;
  enCurso: Set<Tarea>;
  onElegir: (modo: Modo) => void;
}) {
  const titulo = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (!enfocar) return;
    // Un ciclo después: al cerrarse el diálogo de borrar, el navegador intenta
    // devolver el foco al botón que lo abrió (que ya no existe) y lo dejaría
    // en el vacío.
    const espera = window.setTimeout(() => titulo.current?.focus({ preventScroll: true }), 0);
    return () => window.clearTimeout(espera);
  }, [enfocar]);
  return (
    <div>
      <h2 ref={titulo} tabIndex={-1} className="titulo-grande revelar outline-none">
        ¿Qué quiere hacer?
      </h2>
      <p
        className="revelar mt-2 max-w-2xl text-[0.9375rem] leading-relaxed text-tenue"
        style={{ "--orden": 1 } as React.CSSProperties}
      >
        Todas admiten Excel o CSV, salvo separar, que necesita un libro .xlsx. Todo se procesa
        en este servidor.
      </p>

      {/* Siete tareas: cuatro y tres en pantalla ancha, dos columnas en tableta
          y una en el celular. */}
      <div className="mt-8 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        <Opcion
          tarea="cruce"
          color={ASPECTO.cruce.color}
          icono={ASPECTO.cruce.icono(20)}
          titulo="Cruzar dos archivos"
          descripcion="Encuentra qué filas de un archivo se corresponden con las de otro aunque estén escritas de forma distinta, y genera un archivo nuevo con las columnas de ambos."
          ejemplo="Por ejemplo, un padrón contra un listado de expedientes, emparejando por nombre."
          enCurso={enCurso.has("cruce")}
          onElegir={() => onElegir("cruce")}
          orden={2}
        />
        <Opcion
          tarea="consolidar"
          color={ASPECTO.consolidar.color}
          icono={ASPECTO.consolidar.icono(20)}
          titulo="Consolidar un archivo base"
          descripcion="Integra en un archivo base lo que llenaron varias personas. Muestra cambio por cambio antes de tocar nada y conserva el formato del libro original."
          ejemplo="Por ejemplo, un formato que se repartió por áreas y se lo devuelven lleno."
          enCurso={enCurso.has("consolidar")}
          onElegir={() => onElegir("consolidar")}
          orden={3}
        />
        <Opcion
          tarea="separar"
          color={ASPECTO.separar.color}
          icono={ASPECTO.separar.icono(20)}
          titulo="Separar un archivo"
          descripcion="Reparte un libro de Excel en varios archivos según el valor de una o dos columnas, conservando el formato del original. Se descarga todo en un .zip."
          ejemplo="Por ejemplo, un listado general que hay que enviar a cada área con sólo sus filas."
          enCurso={enCurso.has("separar")}
          onElegir={() => onElegir("separar")}
          orden={4}
        />
        <Opcion
          tarea="duplicados"
          color={ASPECTO.duplicados.color}
          icono={ASPECTO.duplicados.icono(20)}
          titulo="Encontrar duplicados"
          descripcion="Busca dentro de un archivo las filas que parecen la misma aunque estén escritas de forma distinta, y las devuelve agrupadas y marcadas para revisarlas en Excel."
          ejemplo="Por ejemplo, un padrón donde la misma persona se capturó dos veces con el nombre escrito distinto."
          enCurso={enCurso.has("duplicados")}
          onElegir={() => onElegir("duplicados")}
          orden={5}
        />
        <Opcion
          tarea="comparar"
          color={ASPECTO.comparar.color}
          icono={ASPECTO.comparar.icono(20)}
          titulo="Comparar dos versiones"
          descripcion="Compara la versión original de un archivo con la que le devuelven: qué filas se añadieron o quitaron y qué celdas cambiaron, con un informe y una copia marcada en color."
          ejemplo="Por ejemplo, un archivo que repartió y le devuelven: qué filas añadieron o quitaron y qué celdas tocaron."
          enCurso={enCurso.has("comparar")}
          onElegir={() => onElegir("comparar")}
          orden={6}
        />
        <Opcion
          tarea="unir"
          color={ASPECTO.unir.color}
          icono={ASPECTO.unir.icono(20)}
          titulo="Unir varios archivos"
          descripcion="Junta en un solo archivo las filas de varios con casi las mismas columnas, emparejadas por su nombre. Puede conservar el formato del primero."
          ejemplo="Por ejemplo, el listado que separó por áreas y le devuelven en varias partes: se juntan en uno solo."
          enCurso={enCurso.has("unir")}
          onElegir={() => onElegir("unir")}
          orden={7}
        />
        <Opcion
          tarea="limpiar"
          color={ASPECTO.limpiar.color}
          icono={ASPECTO.limpiar.icono(20)}
          titulo="Limpiar columnas"
          descripcion="Quitar espacios de más, unificar mayúsculas y acentos en una o varias columnas, y descargar el mismo archivo corregido."
          ejemplo="Por ejemplo, un padrón con nombres en mayúsculas y minúsculas, con espacios dobles o al final."
          enCurso={enCurso.has("limpiar")}
          onElegir={() => onElegir("limpiar")}
          orden={8}
        />
        <Opcion
          tarea="revisar"
          color={ASPECTO.revisar.color}
          icono={ASPECTO.revisar.icono(20)}
          titulo="Revisar un archivo"
          descripcion="Señala las celdas mal capturadas (CURP, RFC, fechas, correos, teléfonos, códigos postales, vacías y repetidas) y comprueba que la CURP cuadre con el resto de la fila. No corrige nada."
          ejemplo="Por ejemplo, un padrón que acaba de recibir: qué está mal, en qué fila y por qué, antes de usarlo o devolverlo."
          enCurso={enCurso.has("revisar")}
          onElegir={() => onElegir("revisar")}
          orden={9}
        />
        <Opcion
          tarea="reglas"
          color={ASPECTO.reglas.color}
          icono={ASPECTO.reglas.icono(20)}
          titulo="Poner reglas de captura"
          descripcion="Escribe en una copia de su archivo las reglas de Excel con las que se capturarán los datos: listas desplegables, rangos y columnas que dependen de otras. Puede proteger la hoja con una contraseña."
          ejemplo="Por ejemplo, un formato que repartirá a varias áreas: que «Estatus» sólo admita tres opciones y que «Motivo» sólo se llene si «Estatus» es «Rechazado»."
          enCurso={enCurso.has("reglas")}
          onElegir={() => onElegir("reglas")}
          orden={10}
        />
      </div>
    </div>
  );
}

function Opcion({
  tarea,
  color,
  icono,
  titulo,
  descripcion,
  ejemplo,
  enCurso,
  onElegir,
  orden,
}: {
  tarea: Tarea;
  color: string;
  icono: React.ReactNode;
  titulo: string;
  descripcion: string;
  ejemplo: string;
  enCurso: boolean;
  onElegir: () => void;
  orden: number;
}) {
  const id = useId();
  // La tarjeta entera responde al clic, pero el control es el botón del pie
  // (estirado sobre toda la tarjeta con ::after): un título no puede ir dentro
  // de un <button>, y así el lector de pantalla oye «Empezar, Cruzar dos archivos».
  return (
    <article
      // Cada tarjeta ya lleva el tinte de su tarea: el mismo color que tendrá
      // dentro, para reconocerla al entrar.
      data-tarea={tarea}
      aria-labelledby={`${id}-titulo`}
      style={{ "--orden": orden } as React.CSSProperties}
      className="revelar group relative flex flex-col rounded-(--radius-tarjeta) bg-superficie p-6 transition-[box-shadow,transform] duration-300 ease-resorte hover:shadow-[0_8px_30px_rgb(0_0_0/0.08)] has-[button:active]:scale-[0.985] has-[button:focus-visible]:outline-3 has-[button:focus-visible]:outline-acento/45"
    >
      <div className="flex items-center gap-3">
        <span
          aria-hidden
          className={`flex size-10 shrink-0 items-center justify-center rounded-[0.625rem] text-sobre-acento ${color}`}
        >
          {icono}
        </span>
        <h3 id={`${id}-titulo`} className="titulo-1 text-[1.3125rem] text-balance">
          {titulo}
        </h3>
      </div>
      <p className="mt-3 max-w-md text-[0.9375rem] leading-relaxed text-tenue">{descripcion}</p>
      <p className="pie mt-3 max-w-md">{ejemplo}</p>

      <div className="mt-auto flex items-center justify-between gap-3 pt-6">
        <button
          type="button"
          onClick={onElegir}
          // Siete botones «Empezar» seguidos suenan iguales en la lista de
          // botones del lector de pantalla: el nombre lleva la tarea.
          aria-label={`${enCurso ? "Continuar" : "Empezar"}: ${titulo}`}
          className="flex items-center gap-0.5 text-[0.9375rem] font-medium text-acento outline-none after:absolute after:inset-0 after:rounded-(--radius-tarjeta)"
        >
          {enCurso ? "Continuar" : "Empezar"}
          <ChevronRight
            size={17}
            aria-hidden
            className="transition-transform duration-300 ease-resorte group-hover:translate-x-0.5"
          />
        </button>
        {enCurso && <Etiqueta tono="acento">En curso</Etiqueta>}
      </div>
    </article>
  );
}
