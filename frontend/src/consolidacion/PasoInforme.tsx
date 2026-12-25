import {
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  Download,
  GitMerge,
  Split,
  Undo2,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import { CLASE_CAMPO_COMPACTO } from "../componentes/Campo";
import Cifra from "../componentes/Cifra";
import ControlSegmentado from "../componentes/ControlSegmentado";
import Dialogo from "../componentes/Dialogo";
import Etiqueta from "../componentes/Etiqueta";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import { AccionPrincipal, PistaAccion } from "../componentes/Pantalla";
import SepararPorColumnas from "../componentes/SepararPorColumnas";
import Tarjeta from "../componentes/Tarjeta";
import TarjetaOpcion from "../componentes/TarjetaOpcion";
import { Cargando, Vacio } from "../componentes/estados";
import { CABECERA_TABLA, CELDA_TABLA, MARCO_TABLA, TABLA } from "../componentes/tabla";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import type { AccionConsolidar, EstadoConsolidar } from "../estado/consolidacion";
import { ErrorApi, apiConsolidacion } from "../servicios/api";
import { numero, plural } from "../servicios/formato";
import type { Cambio, FiltroTipo, TipoCambio } from "../tipos/consolidacion";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import { hoy } from "../servicios/configuracion";
import type { ArchivoConfiguracion } from "../tipos/configuracion";

interface Props {
  estado: EstadoConsolidar;
  despachar: (accion: AccionConsolidar) => void;
  asegurarSesion: () => Promise<string>;
  /** Vuelve a calcular el informe con la misma configuración (tras deshacer). */
  onRecalcular: () => Promise<void>;
  /** Avisa de si hay una separación o una descarga en marcha (bloquea la
   *  barra de pasos). */
  onEnMarcha?: (enMarcha: boolean) => void;
}

const POR_PAGINA = 50;
// Lotes del informe que se piden a la vez al marcar o desmarcar todo el filtro.
const LOTES_A_LA_VEZ = 4;
// Lo máximo que la API devuelve de una vez; se usa para recorrer un filtro
// entero al marcar o desmarcar todo.
const LOTE_MAXIMO = 500;
// Espejo del tope del backend (MAX_DETALLES_INCIDENCIA): si se alcanza, puede
// haber más filas de las que se muestran.
const TOPE_DETALLE_INCIDENCIA = 500;

const NOMBRE_TIPO: Record<TipoCambio, string> = {
  RELLENO: "Se llena",
  MODIFICACION: "Modificación",
  BORRADO: "Borrado",
  CONFLICTO: "Conflicto",
};

const TONO_TIPO: Record<TipoCambio, "exito" | "acento" | "alerta" | "fallo"> = {
  RELLENO: "exito",
  MODIFICACION: "acento",
  BORRADO: "fallo",
  CONFLICTO: "alerta",
};

export default function PasoInforme({
  estado,
  despachar,
  asegurarSesion,
  onRecalcular,
  onEnMarcha,
}: Props) {
  const [incidenciasAbiertas, setIncidenciasAbiertas] = useState<Set<string>>(new Set());
  const [filtro, setFiltro] = useState<FiltroTipo>("TODOS");
  const [columna, setColumna] = useState<string>("");
  // La página va con el filtro con que se eligió: al cambiar de filtro se vuelve a la
  // primera sin un efecto aparte (con él salía una petición con la página vieja que
  // luego se tiraba).
  const [paginaDe, setPaginaDe] = useState({ clave: "TODOS|", pagina: 0 });
  const claveFiltro = `${filtro}|${columna}`;
  const pagina = paginaDe.clave === claveFiltro ? paginaDe.pagina : 0;
  const setPagina = (cambio: (actual: number) => number) =>
    setPaginaDe({ clave: claveFiltro, pagina: cambio(pagina) });
  const [cambios, setCambios] = useState<Cambio[]>([]);
  const [total, setTotal] = useState(0);
  const [cargando, setCargando] = useState(false);
  const [conflictos, setConflictos] = useState<Cambio[]>([]);
  const [marcandoTodo, setMarcandoTodo] = useState(false);
  const [confirmarAplicar, setConfirmarAplicar] = useState(false);
  const [aplicando, setAplicando] = useState(false);
  const [deshaciendo, setDeshaciendo] = useState(false);
  const [versionDeshecha, setVersionDeshecha] = useState<number | null>(null);
  const [mostrarSeparar, setMostrarSeparar] = useState(false);
  // Mientras se separa o se prepara la descarga no se sale del paso ni se toca
  // la base: ni otra ronda, ni deshacer, ni plegar el formulario (lo
  // desmontaría a medias). Con la base cambiada, la descarga en cola caducaría.
  const [separando, setSeparando] = useState(false);
  const descarga = useGeneracion<"formato" | "datos">({
    consultar: apiConsolidacion.progresoDescarga,
    recoger: apiConsolidacion.resultadoDescarga,
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  const descargando = descarga.motivo;
  const ocupado = separando || descarga.enMarcha;
  useAvisarEnMarcha(ocupado, onEnMarcha);

  /** Lo elegido en esta consolidación, como archivo de configuración. Las
   *  decisiones del informe (exclusiones, conflictos) no van: son de estos
   *  datos, no de la tarea. */
  const construirConfiguracion = (nombre: string): ArchivoConfiguracion => ({
    formato: "crucefuzzy-configuracion",
    version: 1,
    tarea: "consolidar",
    nombre,
    guardada: hoy(),
    consolidar: {
      columna_clave_base: estado.claveBase ?? "",
      columna_clave_aportacion: estado.claveAportacion ?? "",
      opciones_clave: estado.opcionesClave,
      parejas: estado.parejas.filter((pareja) => pareja.destino && pareja.origen),
      permitir_borrado: estado.permitirBorrado,
      aplicar_a_clave_repetida_base: estado.aplicarClaveRepetidaBase,
    },
  });
  const avisarError = useCallback(
    (mensaje: string | null) => despachar({ tipo: "error", valor: mensaje }),
    [despachar],
  );

  // Aplicar o deshacer cambia la vista entera sin cambiar de paso, y lo que pasó se
  // dice arriba: el botón está abajo.
  const vista = useRef(estado.ultimaAplicacion);
  useEffect(() => {
    if (vista.current !== estado.ultimaAplicacion) window.scrollTo({ top: 0 });
    vista.current = estado.ultimaAplicacion;
  }, [estado.ultimaAplicacion]);

  const resumen = estado.resumen;
  const hayInforme = Boolean(resumen);
  const hayConflictos = (resumen?.conflictos ?? 0) > 0;

  const cargarPagina = useCallback(async () => {
    if (!hayInforme) return;
    setCargando(true);
    try {
      const sesion = await asegurarSesion();
      const datos = await apiConsolidacion.pagina(sesion, {
        tipo: filtro,
        columna: columna || null,
        limite: POR_PAGINA,
        desplazamiento: pagina * POR_PAGINA,
      });
      setCambios(datos.cambios);
      setTotal(datos.total);
    } catch (error) {
      avisarError(error instanceof ErrorApi ? error.message : "No se pudo leer el informe.");
    } finally {
      setCargando(false);
    }
  }, [hayInforme, filtro, columna, pagina, asegurarSesion, avisarError]);

  useEffect(() => {
    cargarPagina();
  }, [cargarPagina]);

  // Los conflictos se piden aparte y enteros: son pocos, y resolverlos no
  // puede depender de encontrar el filtro adecuado en la tabla.
  useEffect(() => {
    if (!hayConflictos) {
      setConflictos([]);
      return;
    }
    let vigente = true;
    asegurarSesion()
      .then((sesion) =>
        apiConsolidacion.pagina(sesion, {
          tipo: "CONFLICTO",
          columna: null,
          limite: LOTE_MAXIMO,
          desplazamiento: 0,
        }),
      )
      .then((datos) => {
        if (vigente) setConflictos(datos.cambios);
      })
      .catch((error) => {
        if (vigente) {
          avisarError(
            error instanceof ErrorApi ? error.message : "No se pudieron leer los conflictos.",
          );
        }
      });
    return () => {
      vigente = false;
    };
  }, [hayConflictos, asegurarSesion, avisarError]);

  function alternarIncidencia(clave: string) {
    setIncidenciasAbiertas((actual) => {
      const nuevo = new Set(actual);
      if (nuevo.has(clave)) nuevo.delete(clave);
      else nuevo.add(clave);
      return nuevo;
    });
  }

  /** Marca o desmarca todo lo que cumple el filtro, no sólo la página visible. */
  async function marcarTodoElFiltro(excluir: boolean) {
    setMarcandoTodo(true);
    try {
      const sesion = await asegurarSesion();
      // De LOTES_A_LA_VEZ en LOTES_A_LA_VEZ y no uno detrás de otro: con 50 000 cambios
      // son 100 lotes, y por el túnel cada viaje cuenta. Cada lote se pide entero; si
      // uno falla, no se marca nada.
      const desplazamientos: number[] = [];
      for (let desplazamiento = 0; desplazamiento < total; desplazamiento += LOTE_MAXIMO) {
        desplazamientos.push(desplazamiento);
      }
      const porLote: string[][] = new Array(desplazamientos.length);
      let siguiente = 0;
      const pedirLotes = async () => {
        while (siguiente < desplazamientos.length) {
          const posicion = siguiente++;
          const lote = await apiConsolidacion.pagina(sesion, {
            tipo: filtro,
            columna: columna || null,
            limite: LOTE_MAXIMO,
            desplazamiento: desplazamientos[posicion],
          });
          porLote[posicion] = lote.cambios.map((cambio) => cambio.identificador);
        }
      };
      await Promise.all(
        Array.from({ length: Math.min(LOTES_A_LA_VEZ, desplazamientos.length) }, pedirLotes),
      );
      despachar({ tipo: "excluirVarios", identificadores: porLote.flat(), excluir });
    } catch (error) {
      avisarError(error instanceof ErrorApi ? error.message : "No se pudo leer el informe.");
    } finally {
      setMarcandoTodo(false);
    }
  }

  async function aplicar() {
    setAplicando(true);
    try {
      const sesion = await asegurarSesion();
      const resultado = await apiConsolidacion.aplicar(sesion, {
        exclusiones: [...estado.exclusiones],
        conflictos_resueltos: Object.entries(estado.conflictos).map(
          ([identificador, origen]) => ({ identificador, origen }),
        ),
      });
      const actual = await apiConsolidacion.estado(sesion);
      despachar({ tipo: "aplicado", resultado, bitacora: actual.bitacora, base: actual.base });
    } catch (error) {
      avisarError(
        error instanceof ErrorApi ? error.message : "No se pudieron aplicar los cambios.",
      );
    } finally {
      setAplicando(false);
      setConfirmarAplicar(false);
    }
  }

  async function deshacer() {
    setDeshaciendo(true);
    try {
      const sesion = await asegurarSesion();
      const anterior = await apiConsolidacion.deshacer(sesion);
      despachar({ tipo: "deshecho", estado: anterior });
      await onRecalcular();
      setVersionDeshecha(anterior.version + 1);
    } catch (error) {
      avisarError(error instanceof ErrorApi ? error.message : "No se pudo deshacer.");
    } finally {
      setDeshaciendo(false);
    }
  }

  function descargar(modo: "formato" | "datos") {
    avisarError(null);
    void descarga.generar(modo, asegurarSesion, (sesion) =>
      apiConsolidacion.generarDescarga(sesion, modo),
    );
  }

  // --- Después de aplicar -------------------------------------------------

  if (estado.ultimaAplicacion) {
    const hecho = estado.ultimaAplicacion;
    const pendientes = hecho.conflictos_sin_resolver;
    return (
      <div className="flex flex-col gap-5">
        <Alerta tono="exito" titulo="Su base, actualizada">
          <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
            <p className="max-w-2xl">
              Se {hecho.aplicados === 1 ? "actualizó" : "actualizaron"}{" "}
              <strong>{plural(hecho.aplicados, "celda", "celdas")}</strong> en{" "}
              <strong>{plural(hecho.filas_afectadas, "fila", "filas")}</strong>. Su archivo
              original no se tocó: los cambios están en la copia de esta sesión, que es la
              que se descarga.
              {hecho.excluidos > 0 &&
                ` ${plural(hecho.excluidos, "cambio quedó", "cambios quedaron")} fuera porque usted ${hecho.excluidos === 1 ? "lo desmarcó" : "los desmarcó"}.`}
            </p>
            {pendientes === 0 && (
              <Boton
                tono="secundario"
                onClick={deshacer}
                disabled={ocupado}
                cargando={deshaciendo}
                icono={<Undo2 size={15} />}
              >
                Deshacer
              </Boton>
            )}
          </div>
        </Alerta>

        {pendientes > 0 && (
          <Alerta
            tono="aviso"
            titulo={`${plural(pendientes, "conflicto quedó", "conflictos quedaron")} sin aplicar`}
          >
            <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
              <p className="max-w-2xl">
                {pendientes === 1
                  ? "Nadie eligió qué valor vale, así que esa celda sigue como estaba. Para aplicarlo, deshaga esta actualización: volverá al informe con los mismos archivos, elija el valor y aplique otra vez."
                  : "Nadie eligió qué valor vale, así que esas celdas siguen como estaban. Para aplicarlos, deshaga esta actualización: volverá al informe con los mismos archivos, elija el valor de cada conflicto y aplique otra vez."}
              </p>
              <Boton
                tono="secundario"
                onClick={deshacer}
                disabled={ocupado}
                cargando={deshaciendo}
                icono={<Undo2 size={15} />}
              >
                Deshacer y resolver
              </Boton>
            </div>
          </Alerta>
        )}

        {/* El cierre de la tarea: la descarga, con su botón dentro. El resto de
            caminos va aparte y debajo, para que no compitan con él. */}
        <Tarjeta
          titulo="Descargar el archivo actualizado"
          descripcion="Puede descargarlo ahora o seguir integrando archivos y descargarlo al final."
        >
          <p className="max-w-2xl text-sm leading-relaxed text-tenue">
            Con formato, se escriben únicamente las celdas que cambiaron sobre su libro original:
            conserva colores, anchos, formatos de fecha, listas desplegables y fórmulas.
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <Boton
              onClick={() => descargar("formato")}
              cargando={descargando === "formato"}
              icono={<Download size={15} />}
              disabled={ocupado}
            >
              Descargar con formato
            </Boton>
            <Boton
              tono="sutil"
              onClick={() => descargar("datos")}
              cargando={descargando === "datos"}
              disabled={ocupado}
            >
              Sólo los datos, sin estilos
            </Boton>
          </div>
          <EsperaGeneracion generacion={descarga} />
        </Tarjeta>

        <section
          aria-labelledby="titulo-y-ahora"
          className="rounded-tarjeta bg-superficie px-5 py-4"
        >
          <h3 id="titulo-y-ahora" className="titular">
            ¿Y ahora?
          </h3>
          <ul className="mt-2 divide-y divide-borde">
            <li className="flex flex-wrap items-center justify-between gap-3 py-3">
              <p className="text-sm text-tenue">
                ¿Le devolvieron más archivos? Cárguelos sobre esta misma base. Al hacerlo ya no
                podrá deshacer esta actualización.
              </p>
              <Boton
                tono="secundario"
                disabled={ocupado}
                onClick={() => despachar({ tipo: "siguienteTanda" })}
                icono={<ArrowRight size={15} />}
              >
                Cargar más archivos devueltos
              </Boton>
            </li>
            <li className="flex flex-wrap items-center justify-between gap-3 py-3">
              <p className="text-sm text-tenue">
                ¿Lo repetirá con los archivos del mes que viene? Guarde las columnas y opciones.
              </p>
              <GuardarConfiguracion
                tono="secundario"
                nombreSugerido={`Consolidar por ${estado.claveBase ?? ""}`}
                construir={construirConfiguracion}
              />
            </li>
            <li className="py-3">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm text-tenue">
                  ¿Hay que repartirla? Un .xlsx por cada valor de una o dos columnas, con el
                  mismo formato.
                </p>
                <Boton
                  tono="secundario"
                  disabled={ocupado}
                  onClick={() => setMostrarSeparar((actual) => !actual)}
                  icono={<Split size={15} />}
                  aria-expanded={mostrarSeparar}
                  aria-controls="separar-tras-aplicar"
                >
                  Separar en varios archivos
                </Boton>
              </div>
              {mostrarSeparar && (
                <div id="separar-tras-aplicar" className="desplegar mt-4">
                  <SepararPorColumnas
                    columnas={estado.base?.columnas ?? []}
                    filas={estado.base?.filas ?? 0}
                    asegurarSesion={asegurarSesion}
                    onError={avisarError}
                    onEnMarcha={setSeparando}
                    bloqueado={descarga.enMarcha}
                  />
                </div>
              )}
            </li>
          </ul>
        </section>
      </div>
    );
  }

  if (!resumen) {
    return (
      <Alerta tono="info">
        Todavía no hay ningún informe calculado. Vuelva al paso 3 y dé clic en «Calcular los
        cambios».
      </Alerta>
    );
  }

  // --- Informe ------------------------------------------------------------

  const resueltos = conflictos.filter((cambio) => estado.conflictos[cambio.identificador]).length;
  const conflictosSinResolver = resumen.conflictos - resueltos;
  // Un conflicto sin decidir que además se desmarcó no se aplica por partida
  // doble: se descuenta una sola vez.
  const pendientesMarcados = conflictos.filter(
    (cambio) =>
      !estado.conflictos[cambio.identificador] && !estado.exclusiones.has(cambio.identificador),
  ).length;
  const aplicables = Math.max(
    resumen.total_cambios - estado.exclusiones.size - pendientesMarcados,
    0,
  );
  const porDecidir = (cambio: Cambio) =>
    cambio.tipo === "CONFLICTO" && !estado.conflictos[cambio.identificador];
  // Un conflicto sin decidir no se puede marcar: no cuenta para «todos».
  const identificadoresPagina = cambios
    .filter((cambio) => !porDecidir(cambio))
    .map((cambio) => cambio.identificador);
  const todosMarcados =
    identificadoresPagina.length > 0 &&
    identificadoresPagina.every((identificador) => !estado.exclusiones.has(identificador));
  const paginaConPendientes = cambios.some(porDecidir);

  // Cuántas celdas que ya tienen dato se pisan. El resumen no dice de qué tipo es lo
  // desmarcado: si hay algo fuera de los conflictos, las cifras son un máximo.
  const idsConflicto = new Set(conflictos.map((cambio) => cambio.identificador));
  const esMaximo = [...estado.exclusiones].some((id) => !idsConflicto.has(id));
  const valoresElegidos = conflictos
    .filter((cambio) => cambio.valor_actual && !estado.exclusiones.has(cambio.identificador))
    .flatMap((cambio) =>
      cambio.alternativas
        .filter((a) => a.origen === estado.conflictos[cambio.identificador])
        .map((a) => a.valor),
    );
  const reemplazadas = resumen.modificaciones + valoresElegidos.filter(Boolean).length;
  const vaciadas = resumen.borrados + valoresElegidos.filter((valor) => !valor).length;

  // Sólo se ofrecen los filtros que tienen algo: uno con 0 es un callejón.
  const filtros: { valor: FiltroTipo; etiqueta: string; cuenta?: number }[] = [
    { valor: "TODOS", etiqueta: "Todos", cuenta: resumen.total_cambios },
    ...(resumen.rellenos > 0
      ? [{ valor: "RELLENO" as FiltroTipo, etiqueta: "Se llenan", cuenta: resumen.rellenos }]
      : []),
    ...(resumen.modificaciones > 0
      ? [
          {
            valor: "MODIFICACION" as FiltroTipo,
            etiqueta: "Modificaciones",
            cuenta: resumen.modificaciones,
          },
        ]
      : []),
    ...(resumen.borrados > 0
      ? [{ valor: "BORRADO" as FiltroTipo, etiqueta: "Borrados", cuenta: resumen.borrados }]
      : []),
    ...(resumen.conflictos > 0
      ? [{ valor: "CONFLICTO" as FiltroTipo, etiqueta: "Conflictos", cuenta: resumen.conflictos }]
      : []),
  ];

  return (
    <div className="flex flex-col gap-5">
      {versionDeshecha !== null && (
        <div className="desplegar">
          <Alerta tono="info" titulo="Se deshizo la última actualización">
            Su base vuelve a estar como antes y los archivos devueltos siguen
            cargados. Sus exclusiones y los conflictos que ya había decidido se conservaron.
          </Alerta>
        </div>
      )}

      {resumen.ya_decididos.length > 0 && (
        <Alerta
          tono="aviso"
          titulo={`${plural(resumen.ya_decididos.length, "cambio toca una celda", "cambios tocan celdas")} que ya decidió antes`}
        >
          En una actualización anterior usted ya aplicó o descartó un valor en{" "}
          {resumen.ya_decididos.length === 1 ? "esa celda" : "esas celdas"}. Para no pasar por
          encima de esa decisión, {resumen.ya_decididos.length === 1 ? "aparece" : "aparecen"}{" "}
          desmarcado{resumen.ya_decididos.length === 1 ? "" : "s"}: márquelo sólo si quiere
          cambiar lo decidido.
        </Alerta>
      )}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {/* Sólo las cifras que tienen algo; los borrados, que son lo más
            delicado, siempre a la vista si los hay. */}
        <Cifra etiqueta="Cambios en total" valor={numero(resumen.total_cambios)} />
        {resumen.rellenos > 0 && (
          <Cifra etiqueta="Celdas vacías que se llenan" valor={numero(resumen.rellenos)} />
        )}
        {resumen.modificaciones > 0 && (
          <Cifra etiqueta="Valores que cambian" valor={numero(resumen.modificaciones)} />
        )}
        {resumen.borrados > 0 && (
          <Cifra
            etiqueta="Celdas que se vaciarían"
            valor={numero(resumen.borrados)}
            tono="fallo"
          />
        )}
        {resumen.conflictos > 0 && (
          <Cifra
            etiqueta="Conflictos por decidir"
            valor={numero(conflictosSinResolver)}
            tono={conflictosSinResolver > 0 ? "alerta" : "neutro"}
          />
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="pie">
          {numero(resumen.filas_emparejadas)} de {numero(resumen.filas_base)} filas del archivo
          base encontraron su pareja · {plural(resumen.filas_afectadas, "fila cambiaría", "filas cambiarían")}
          {resumen.borrados > 0 && ` · ${plural(resumen.borrados, "celda se vaciaría", "celdas se vaciarían")}`}
        </p>
        <GuardarConfiguracion
          nombreSugerido={`Consolidar por ${estado.claveBase ?? ""}`}
          construir={construirConfiguracion}
        />
      </div>

      {resumen.incidencias.map((incidencia) => {
        const clave = `${incidencia.tipo}-${incidencia.origen}`;
        const abierta = incidenciasAbiertas.has(clave);
        return (
          <Alerta
            key={clave}
            tono="aviso"
            titulo={`${incidencia.origen} · ${plural(incidencia.cantidad, "fila", "filas")}`}
          >
            <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
              <p>{incidencia.detalle}</p>
              {incidencia.detalles.length > 0 && (
                <Boton
                  tono="sutil"
                  tamano="compacto"
                  onClick={() => alternarIncidencia(clave)}
                  aria-expanded={abierta}
                  className="shrink-0"
                >
                  {abierta ? "Ocultar filas" : `Ver filas (${numero(incidencia.detalles.length)})`}
                  <ChevronDown
                    size={15}
                    aria-hidden
                    className={`transition-transform duration-200 ease-salida ${abierta ? "rotate-180" : ""}`}
                  />
                </Boton>
              )}
            </div>

            {abierta && (
              <div className={`desplegar mt-3 max-h-56 bg-superficie text-tinta ${MARCO_TABLA}`}>
                <table className={TABLA}>
                  <thead>
                    <tr>
                      <th className={`sticky top-0 ${CABECERA_TABLA}`}>
                        Fila
                      </th>
                      <th className={`sticky top-0 ${CABECERA_TABLA}`}>
                        Clave
                      </th>
                    </tr>
                  </thead>
                  <tbody>
                    {incidencia.detalles.map((detalle) => (
                      <tr key={detalle.fila_excel}>
                        <td className={`${CELDA_TABLA} text-tenue`}>{detalle.fila_excel}</td>
                        <td className={CELDA_TABLA}>
                          {detalle.clave || <span className="text-tenue italic">vacía</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {incidencia.detalles.length === TOPE_DETALLE_INCIDENCIA && (
                  <p className="pie border-t border-borde px-3 py-1.5">
                    Se muestran las primeras {numero(TOPE_DETALLE_INCIDENCIA)} filas; puede haber
                    más.
                  </p>
                )}
              </div>
            )}
          </Alerta>
        );
      })}

      {hayConflictos && (
        <TarjetaConflictos
          conflictos={conflictos}
          total={resumen.conflictos}
          elegidos={estado.conflictos}
          onElegir={(identificador, origen) =>
            despachar({ tipo: "resolverConflicto", identificador, origen })
          }
        />
      )}

      {resumen.total_cambios === 0 ? (
        <Tarjeta>
          <Vacio>
            No hay nada que cambiar: la base ya tiene esos datos o ninguna fila coincidió.
          </Vacio>
        </Tarjeta>
      ) : (
      <Tarjeta
        titulo="Revise los cambios"
        descripcion={`${plural(total, "cambio", "cambios")} con este filtro. Desmarque los que no quiera aplicar.`}
        accion={
          <div className="flex flex-wrap items-center gap-2">
            {estado.parejas.length > 1 && (
              <select
                aria-label="Filtrar por columna"
                value={columna}
                onChange={(evento) => setColumna(evento.target.value)}
                className={CLASE_CAMPO_COMPACTO}
              >
                <option value="">Todas las columnas</option>
                {estado.parejas.map((pareja) => (
                  <option key={pareja.destino} value={pareja.destino}>
                    {pareja.destino}
                  </option>
                ))}
              </select>
            )}
            <ControlSegmentado
              etiqueta="Filtrar por tipo de cambio"
              opciones={filtros}
              valor={filtro}
              onCambio={setFiltro}
            />
          </div>
        }
      >
        {cargando && cambios.length === 0 ? (
          <Cargando className="justify-center py-8">Cargando…</Cargando>
        ) : cambios.length === 0 ? (
          <Vacio>No hay cambios con este filtro.</Vacio>
        ) : (
          <div aria-busy={cargando} className={cargando ? "recargando" : undefined}>
            <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
              <label className="flex cursor-pointer items-center gap-2">
                <input
                  type="checkbox"
                  checked={todosMarcados && !paginaConPendientes}
                  ref={(casilla) => {
                    if (casilla) casilla.indeterminate = todosMarcados && paginaConPendientes;
                  }}
                  disabled={identificadoresPagina.length === 0}
                  onChange={() =>
                    despachar({
                      tipo: "excluirVarios",
                      identificadores: identificadoresPagina,
                      excluir: todosMarcados,
                    })
                  }
                />
                <span className="text-tenue">
                  Todos los de esta página
                </span>
              </label>
              {total > cambios.length && (
                <Boton
                  tono="sutil"
                  tamano="compacto"
                  cargando={marcandoTodo}
                  onClick={() => marcarTodoElFiltro(todosMarcados)}
                >
                  {todosMarcados ? "Desmarcar" : "Marcar"} los {numero(total)} de este filtro
                </Boton>
              )}
              {estado.exclusiones.size > 0 && (
                <span className="pie ml-auto tabular-nums">
                  {plural(estado.exclusiones.size, "desmarcado", "desmarcados")} en total
                </span>
              )}
            </div>

            {/* En el teléfono, cada cambio es una tarjeta: la tabla obligaba a
                desplazarse de lado para ver el valor nuevo. */}
            <ul className="flex flex-col gap-2 sm:hidden">
              {cambios.map((cambio) => {
                const excluido = estado.exclusiones.has(cambio.identificador);
                const elegido = estado.conflictos[cambio.identificador];
                const nuevo =
                  cambio.tipo === "CONFLICTO"
                    ? cambio.alternativas.find((alternativa) => alternativa.origen === elegido)?.valor
                    : cambio.valor_nuevo;
                return (
                  <li key={cambio.identificador}>
                    <label
                      className={`flex cursor-pointer gap-3 rounded-panel border border-borde px-3 py-2.5 ${excluido ? "bg-relleno/40" : ""}`}
                    >
                      <input
                        type="checkbox"
                        checked={!excluido && !(cambio.tipo === "CONFLICTO" && !elegido)}
                        disabled={cambio.tipo === "CONFLICTO" && !elegido}
                        title={cambio.tipo === "CONFLICTO" && !elegido ? "Decida arriba qué valor gana" : undefined}
                        onChange={() =>
                          despachar({ tipo: "alternarExclusion", identificador: cambio.identificador })
                        }
                        className="mt-0.5 shrink-0 disabled:cursor-not-allowed"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-nota">
                          <span className="font-medium">{cambio.clave}</span>
                          <span className="text-tenue">· fila {cambio.fila_excel} · {cambio.columna}</span>
                          <Etiqueta tono={TONO_TIPO[cambio.tipo]}>{NOMBRE_TIPO[cambio.tipo]}</Etiqueta>
                          <MarcaDecidido cambio={cambio} />
                        </span>
                        <span className="mt-1 block text-sm">
                          <span className="text-tenue">{cambio.valor_actual || "vacía"}</span>
                          {" → "}
                          <span className={`font-medium ${excluido ? "line-through" : ""}`}>
                            {cambio.tipo === "CONFLICTO" && !elegido ? (
                              <span className="font-normal text-alerta">por decidir, arriba</span>
                            ) : (
                              nuevo || "vacía"
                            )}
                          </span>
                        </span>
                        {excluido && <span className="pie mt-0.5 block">No se aplicará</span>}
                        {cambio.tipo !== "CONFLICTO" && (
                          <span className="pie mt-0.5 block truncate">de {cambio.origen}</span>
                        )}
                      </span>
                    </label>
                  </li>
                );
              })}
            </ul>

            <div className={`relative hidden sm:block ${MARCO_TABLA}`}>
              <table className={TABLA}>
                <thead>
                  <tr>
                    <th className={`w-10 ${CABECERA_TABLA}`}>
                      <span className="sr-only">Aplicar</span>
                    </th>
                    <th className={CABECERA_TABLA}>Fila</th>
                    <th className={CABECERA_TABLA}>Clave</th>
                    <th className={CABECERA_TABLA}>Columna</th>
                    <th className={CABECERA_TABLA}>Valor actual</th>
                    <th className={CABECERA_TABLA}>Valor nuevo</th>
                    <th className={CABECERA_TABLA}>Origen</th>
                  </tr>
                </thead>
                <tbody>
                  {cambios.map((cambio) => {
                    const excluido = estado.exclusiones.has(cambio.identificador);
                    const esConflicto = cambio.tipo === "CONFLICTO";
                    const elegido = estado.conflictos[cambio.identificador];
                    const alternativaElegida = cambio.alternativas.find(
                      (alternativa) => alternativa.origen === elegido,
                    );
                    return (
                      <tr
                        key={cambio.identificador}
                        className={excluido ? "bg-relleno/40" : "hover:bg-relleno/60"}
                      >
                        <td className={CELDA_TABLA}>
                          <input
                            type="checkbox"
                            // Un conflicto sin decidir no se aplica aunque se
                            // marque: la casilla lo dice en vez de engañar.
                            checked={!excluido && !(cambio.tipo === "CONFLICTO" && !elegido)}
                            disabled={cambio.tipo === "CONFLICTO" && !elegido}
                            title={
                              cambio.tipo === "CONFLICTO" && !elegido
                                ? "Decida arriba qué valor gana"
                                : undefined
                            }
                            aria-label={
                              cambio.tipo === "CONFLICTO" && !elegido
                                ? `Conflicto de la fila ${cambio.fila_excel}, columna ${cambio.columna}: decida arriba qué valor gana`
                                : `Aplicar el cambio de la fila ${cambio.fila_excel}, columna ${cambio.columna}`
                            }
                            onChange={() =>
                              despachar({
                                tipo: "alternarExclusion",
                                identificador: cambio.identificador,
                              })
                            }
                            className="disabled:cursor-not-allowed"
                          />
                        </td>
                        <td className={`${CELDA_TABLA} text-tenue`}>{cambio.fila_excel}</td>
                        <td
                          className={`max-w-[16rem] truncate font-medium ${CELDA_TABLA}`}
                          title={cambio.clave}
                        >
                          {cambio.clave}
                        </td>
                        <td className={CELDA_TABLA}>
                          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                            <span className="font-medium">{cambio.columna}</span>
                            <Etiqueta tono={TONO_TIPO[cambio.tipo]}>{NOMBRE_TIPO[cambio.tipo]}</Etiqueta>
                            <MarcaDecidido cambio={cambio} />
                          </span>
                        </td>
                        <td
                          className={`max-w-[14rem] truncate text-tenue ${CELDA_TABLA}`}
                          title={cambio.valor_actual}
                        >
                          {cambio.valor_actual || <span className="italic">vacía</span>}
                        </td>
                        <td className={`max-w-[18rem] ${CELDA_TABLA}`}>
                          <span className={`block ${excluido ? "line-through" : ""}`}>
                          {esConflicto ? (
                            alternativaElegida ? (
                              <span className="block truncate font-medium" title={alternativaElegida.valor}>
                                {alternativaElegida.valor}
                              </span>
                            ) : (
                              <span className="text-alerta">Por decidir, arriba</span>
                            )
                          ) : (
                            <span className="block truncate font-medium" title={cambio.valor_nuevo}>
                              {cambio.valor_nuevo || <span className="font-normal text-tenue italic">vacía</span>}
                            </span>
                          )}
                          </span>
                          {excluido && <span className="pie block">No se aplicará</span>}
                        </td>
                        <td
                          className={`max-w-[12rem] truncate text-xs text-tenue ${CELDA_TABLA}`}
                          title={esConflicto ? elegido : cambio.origen}
                        >
                          {esConflicto ? (elegido ?? "varios archivos") : cambio.origen}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {total > POR_PAGINA && (
              <div className="mt-3 flex items-center justify-between gap-3 text-sm">
                <Boton
                  tono="secundario"
                  disabled={pagina === 0}
                  onClick={() => setPagina((actual) => Math.max(actual - 1, 0))}
                >
                  Anterior
                </Boton>
                <span className="text-tenue tabular-nums">
                  {pagina * POR_PAGINA + 1}–{Math.min((pagina + 1) * POR_PAGINA, total)} de{" "}
                  {numero(total)}
                </span>
                <Boton
                  tono="secundario"
                  disabled={(pagina + 1) * POR_PAGINA >= total}
                  onClick={() => setPagina((actual) => actual + 1)}
                >
                  Siguiente
                </Boton>
              </div>
            )}
          </div>
        )}
      </Tarjeta>
      )}

      {resumen.total_cambios > 0 && (
      <AccionPrincipal>
        <PistaAccion>
          {conflictosSinResolver > 0
            ? `${plural(conflictosSinResolver, "conflicto sin decidir no se aplicará", "conflictos sin decidir no se aplicarán")}`
            : estado.exclusiones.size > 0
              ? `${plural(estado.exclusiones.size, "cambio desmarcado", "cambios desmarcados")}`
              : "Se aplicarán todos los cambios"}
        </PistaAccion>
        <Boton
          onClick={() => setConfirmarAplicar(true)}
          disabled={aplicables === 0}
          className="shrink-0 whitespace-nowrap"
          icono={<Check size={15} />}
        >
          {aplicables === 0 ? "Aplicar cambios" : `Aplicar ${plural(aplicables, "cambio", "cambios")}`}
        </Boton>
      </AccionPrincipal>
      )}

      <Dialogo
        abierto={confirmarAplicar}
        titulo={`¿Aplicar ${plural(aplicables, "cambio", "cambios")}?`}
        textoConfirmar="Aplicar"
        cargando={aplicando}
        icono={<GitMerge size={20} className="text-acento" />}
        onConfirmar={aplicar}
        onCancelar={() => setConfirmarAplicar(false)}
      >
        <p>
          Se escribirán en la copia de su base que hay en este servidor. El archivo que tiene
          en su equipo no se modifica.
        </p>
        {reemplazadas > 0 && (
          <p className="mt-2 font-medium text-tinta">
            {esMaximo ? "Hasta " : ""}
            {plural(reemplazadas, "celda que ya tiene dato", "celdas que ya tienen dato")}{" "}
            {reemplazadas === 1 ? "se reemplaza" : "se reemplazan"}.
          </p>
        )}
        {vaciadas > 0 && (
          <p className="mt-2 font-medium text-fallo">
            {esMaximo ? "Hasta " : ""}
            {plural(vaciadas, "celda con dato se vaciaría", "celdas con dato se vaciarían")}.
          </p>
        )}
        {conflictosSinResolver > 0 && (
          <p className="mt-2 font-medium text-alerta">
            {plural(
              conflictosSinResolver,
              "conflicto sin decidir quedará como está.",
              "conflictos sin decidir quedarán como están.",
            )}
          </p>
        )}
        <p className="mt-2">Podrá deshacerlo justo después si algo no cuadra.</p>
      </Dialogo>
    </div>
  );
}

/** «Ya decidido»: la celda se aplicó o se descartó en una ronda anterior. */
function MarcaDecidido({ cambio }: { cambio: Cambio }) {
  if (cambio.decidido_en_version == null) return null;
  const texto =
    cambio.decision_anterior === "rechazado"
      ? `Descartado en la actualización ${cambio.decidido_en_version}`
      : `Aplicado en la actualización ${cambio.decidido_en_version}`;
  return (
    <Etiqueta
      tono="acento"
      titulo="Ya lo decidió en una actualización anterior"
    >
      {texto}
    </Etiqueta>
  );
}

/** Los conflictos, fuera de la tabla y uno por uno: es una tarea, no un error.
 *  Cada valor posible es una opción grande con su archivo de origen, en vez de
 *  un botón diminuto dentro de una celda. */
function TarjetaConflictos({
  conflictos,
  total,
  elegidos,
  onElegir,
}: {
  conflictos: Cambio[];
  /** Los que hay en el informe; aquí llegan como mucho `LOTE_MAXIMO`. */
  total: number;
  elegidos: Record<string, string>;
  onElegir: (identificador: string, origen: string) => void;
}) {
  const resueltos = conflictos.filter((cambio) => elegidos[cambio.identificador]).length;
  const terminado = conflictos.length > 0 && resueltos === total;
  // Lo habitual es fiarse más de un área que de otra: se ofrece elegir todo de
  // un archivo de una vez, y después corregir alguno suelto si hace falta.
  const origenes = [
    ...new Set(conflictos.flatMap((cambio) => cambio.alternativas.map((a) => a.origen))),
  ];
  const tomarTodoDe = (origen: string) => {
    for (const cambio of conflictos) {
      if (cambio.alternativas.some((a) => a.origen === origen)) {
        onElegir(cambio.identificador, origen);
      }
    }
  };

  return (
    <section
      aria-labelledby="titulo-conflictos"
      className="rounded-tarjeta bg-superficie p-5"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <span
            className={`mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full ${
              terminado ? "bg-exito-suave text-exito" : "bg-alerta-suave text-alerta"
            }`}
          >
            {terminado ? <CheckCircle2 size={17} /> : <GitMerge size={16} />}
          </span>
          <div>
            <h3 id="titulo-conflictos" className="titular">
              {terminado
                ? "Conflictos resueltos"
                : `Decida ${total === 1 ? "el conflicto" : `los ${numero(total)} conflictos`}`}
            </h3>
            <p className="pie mt-0.5 max-w-xl">
              Dos archivos devueltos proponen valores distintos para la misma celda. Mientras
              no elija uno, esa celda no se toca.
            </p>
          </div>
        </div>
        <p className="cifra text-sm font-medium text-tenue" aria-live="polite">
          {numero(resueltos)} de {numero(total)}
        </p>
      </div>

      {conflictos.length > 0 && total > conflictos.length && (
        <div className="mt-4">
          <Alerta tono="aviso">
            Se muestran {numero(conflictos.length)} de {numero(total)} conflictos; los demás no
            se aplicarán. Para decidirlos, aplique estos cambios, cargue otra vez los mismos
            archivos devueltos y calcule de nuevo.
          </Alerta>
        </div>
      )}

      {conflictos.length === 0 ? (
        <Cargando className="mt-4">Cargando conflictos…</Cargando>
      ) : (
        <>
        {conflictos.length > 1 && origenes.length > 1 && (
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="pie">Elegir en todos:</span>
            {origenes.map((origen) => (
              <Boton
                key={origen}
                tono="sutil"
                onClick={() => tomarTodoDe(origen)}
                className="max-w-full truncate"
                title={`Quedarse con el valor de ${origen} en todos los conflictos donde aparece`}
              >
                Tomar todo de {origen}
              </Boton>
            ))}
          </div>
        )}
        <ul className="mt-4 flex flex-col gap-4">
          {conflictos.map((cambio) => (
            <li key={cambio.identificador}>
              <fieldset>
                <legend className="text-nota text-tenue">
                  Fila {cambio.fila_excel} · <span className="font-medium text-tinta">{cambio.clave}</span> ·{" "}
                  {cambio.columna}
                  {cambio.valor_actual ? ` · ahora «${cambio.valor_actual}»` : " · ahora vacía"}{" "}
                  <MarcaDecidido cambio={cambio} />
                </legend>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {cambio.alternativas.map((alternativa) => (
                    <TarjetaOpcion
                      key={alternativa.origen}
                      grupo={`conflicto-${cambio.identificador}`}
                      elegida={elegidos[cambio.identificador] === alternativa.origen}
                      onElegir={() => onElegir(cambio.identificador, alternativa.origen)}
                      titulo={alternativa.valor || "vacía"}
                    >
                      de {alternativa.origen}
                    </TarjetaOpcion>
                  ))}
                </div>
              </fieldset>
            </li>
          ))}
        </ul>
        </>
      )}
    </section>
  );
}
