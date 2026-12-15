import { ChevronDown, Loader2, Play } from "lucide-react";
import { useEffect, useId, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import { MarcaColumna } from "../componentes/Configuracion";
import OpcionesClave from "../componentes/OpcionesClave";
import { AccionPrincipal } from "../componentes/Pantalla";
import Tarjeta from "../componentes/Tarjeta";
import { useSondeo } from "../componentes/useSondeo";
import {
  type Accion,
  CAMPOS_COMPARAR,
  type EstadoComparar,
  comparables,
  enMarcha,
  puedeComparar,
} from "../estado/comparar";
import { ErrorApi, api, apiComparacion } from "../servicios/api";
import { buscarCampo, porConfirmar } from "../servicios/configuracion";
import { numero, plural } from "../servicios/formato";
import type { PerfilColumna, Ranura } from "../tipos/api";

interface Props {
  estado: EstadoComparar;
  despachar: (accion: Accion) => void;
}

const SELECTOR =
  "mt-1.5 w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2.5 text-sm font-medium";

export default function PasoClave({ estado, despachar }: Props) {
  const [lanzando, setLanzando] = useState(false);
  const [cancelando, setCancelando] = useState(false);
  // Las opciones de la clave empiezan plegadas, salvo que se hubieran cambiado.
  const [opcionesAbiertas, setOpcionesAbiertas] = useState(
    () =>
      !estado.opcionesClave.recortar_espacios ||
      !estado.opcionesClave.ignorar_mayusculas ||
      estado.opcionesClave.ignorar_acentos ||
      estado.opcionesClave.ignorar_ceros_izquierda,
  );

  // Sondeo del progreso mientras la comparación está en marcha.
  const corriendo = enMarcha(estado);
  const sondeo = useSondeo({
    sesion: estado.sesion,
    idTarea: estado.idTarea,
    activo: corriendo,
    consultar: apiComparacion.progreso,
    recoger: apiComparacion.resumen,
    alProgresar: (progreso) => despachar({ tipo: "progreso", valor: progreso }),
    alCompletar: (resumen) => despachar({ tipo: "resumen", valor: resumen }),
    alCancelar: () => despachar({ tipo: "cancelado" }),
    alFallar: (progreso) =>
      despachar({
        tipo: "error",
        valor: progreso.mensaje_error ?? "La comparación terminó con un error.",
      }),
    alPerder: (mensaje) => despachar({ tipo: "tareaPerdida", mensaje }),
    sinContacto: "Se perdió el contacto con la comparación.",
  });

  // Cualquier cambio de tarea (otra lanzada, cancelada, soltada) deja «Cancelar»
  // disponible: si la anterior terminó justo al darle clic, no se arrastra.
  useEffect(() => {
    setCancelando(false);
  }, [estado.idTarea]);

  async function lanzar() {
    setLanzando(true);
    despachar({ tipo: "error", valor: null });
    try {
      const respuesta = await apiComparacion.lanzar(estado.sesion!, {
        columna_clave_original: estado.claveOriginal!,
        columna_clave_nueva: estado.claveNueva!,
        opciones_clave: estado.opcionesClave,
        columnas_excluidas: estado.excluidas,
      });
      despachar({ tipo: "lanzado", idTarea: respuesta.id_tarea });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo lanzar la comparación.",
      });
    } finally {
      setLanzando(false);
    }
  }

  async function cancelar() {
    setCancelando(true);
    try {
      await apiComparacion.cancelar(estado.sesion!, estado.idTarea!);
    } catch (error) {
      setCancelando(false);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cancelar la comparación.",
      });
    }
  }

  if (corriendo) {
    return (
      <div className="flex flex-col gap-4">
        {sondeo.aviso && (
          <AvisoSinRespuesta aviso={sondeo.aviso} onDejarDeEsperar={sondeo.dejarDeEsperar} />
        )}
        <BarraProgreso progreso={estado.progreso} />
        <p className="pie text-center">
          Puede dejar esta pantalla abierta; la comparación se está ejecutando en el servidor.
        </p>
        <AccionPrincipal>
          <Boton tono="secundario" onClick={cancelar} cargando={cancelando}>
            Cancelar la comparación
          </Boton>
        </AccionPrincipal>
      </div>
    );
  }

  if (!estado.columnas) {
    return (
      <p className="flex items-center gap-2 text-sm text-tenue">
        <Loader2 size={15} className="animate-spin" />
        Buscando las columnas comunes…
      </p>
    );
  }

  const columnas = estado.columnas;
  const lista = comparables(estado);
  const marcadas = lista.filter((nombre) => !estado.excluidas.includes(nombre));
  const nombreEnNueva = new Map(columnas.comunes.map((par) => [par.original, par.nueva]));
  const sinConfirmar = porConfirmar(estado.configuracion, CAMPOS_COMPARAR).length;

  return (
    <div className="flex flex-col gap-5">
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <PanelClave estado={estado} despachar={despachar} ranura="a" />
        <PanelClave estado={estado} despachar={despachar} ranura="b" />
      </div>

      <div className="rounded-(--radius-tarjeta) bg-superficie">
        <button
          type="button"
          aria-expanded={opcionesAbiertas}
          onClick={() => setOpcionesAbiertas((abierto) => !abierto)}
          className="pulsable pulsable-suave flex w-full items-center justify-between gap-4 rounded-(--radius-tarjeta) px-5 py-4 text-left"
        >
          <span className="min-w-0">
            <span className="titular block">Opciones de la clave</span>
            <span className="pie mt-0.5 block">
              Qué diferencias se toleran al emparejar las filas por la clave.
            </span>
          </span>
          <ChevronDown
            size={18}
            aria-hidden
            className={`shrink-0 text-tenue transition-transform duration-500 ease-resorte ${opcionesAbiertas ? "rotate-180" : ""}`}
          />
        </button>
        {opcionesAbiertas && (
          <div className="desplegar px-5 pb-4">
            <OpcionesClave
              valores={estado.opcionesClave}
              onCambio={(clave, valor) => despachar({ tipo: "opcionClave", clave, valor })}
            />
          </div>
        )}
      </div>

      <Tarjeta
        titulo="Columnas que se comparan"
        descripcion={`${plural(marcadas.length, "columna marcada", "columnas marcadas")} de ${numero(lista.length)} comunes a las dos versiones.`}
        accion={
          lista.length > 0 ? (
            <button
              type="button"
              onClick={() =>
                despachar({ tipo: marcadas.length > 0 ? "excluirTodas" : "incluirTodas" })
              }
              className="pulsable rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
            >
              {marcadas.length > 0 ? "Desmarcar todas" : "Marcar todas"}
            </button>
          ) : undefined
        }
      >
        {lista.length === 0 ? (
          <p className="pie">
            Las dos versiones no tienen columnas en común, aparte de la clave.
          </p>
        ) : (
          <ul className="grid gap-x-6 gap-y-1 sm:grid-cols-2 lg:grid-cols-3">
            {lista.map((nombre) => {
              const enNueva = nombreEnNueva.get(nombre) ?? nombre;
              return (
                <li key={nombre}>
                  <label className="flex min-h-11 cursor-pointer items-center gap-2.5 text-sm">
                    <input
                      type="checkbox"
                      checked={!estado.excluidas.includes(nombre)}
                      onChange={() => despachar({ tipo: "alternarExcluida", columna: nombre })}
                      className="size-4 shrink-0 accent-(--color-acento)"
                    />
                    <span className="min-w-0 truncate" title={nombre}>
                      {enNueva === nombre ? nombre : `${nombre} → ${enNueva}`}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        )}
        {(columnas.solo_original.length > 0 ||
          columnas.solo_nueva.length > 0 ||
          columnas.chocan.length > 0) && (
          <div className="pie mt-4 flex flex-col gap-1 border-t border-borde pt-3">
            {columnas.solo_original.length > 0 && (
              <p>Sólo en la original (no se comparan): {columnas.solo_original.join(", ")}</p>
            )}
            {columnas.solo_nueva.length > 0 && (
              <p>Sólo en la nueva (no se comparan): {columnas.solo_nueva.join(", ")}</p>
            )}
            {columnas.chocan.length > 0 && (
              <p>Con el nombre repetido, no se comparan: {columnas.chocan.join(", ")}</p>
            )}
          </div>
        )}
      </Tarjeta>

      {estado.progreso?.estado === "error" && (
        <Alerta tono="error" titulo="La comparación no se completó">
          {estado.progreso.mensaje_error}
        </Alerta>
      )}

      {!puedeComparar(estado) && (
        <p role="status" className="pie text-center">
          {!estado.claveOriginal || !estado.claveNueva
            ? "Elija la columna clave de cada versión para comparar."
            : sinConfirmar > 0
              ? `Confirme ${plural(sinConfirmar, "la columna sugerida", "las columnas sugeridas")} para comparar.`
              : "Marque al menos una columna para comparar."}
        </p>
      )}

      <AccionPrincipal>
        <Boton
          onClick={lanzar}
          cargando={lanzando}
          disabled={!puedeComparar(estado)}
          icono={<Play size={15} />}
        >
          Comparar
        </Boton>
      </AccionPrincipal>
    </div>
  );
}

/** La columna clave de una versión, con sus cifras para ver si identifica cada fila. */
function PanelClave({ estado, despachar, ranura }: Props & { ranura: Ranura }) {
  const archivo = estado.archivos[ranura];
  const valor = ranura === "a" ? estado.claveOriginal : estado.claveNueva;
  const campo = ranura === "a" ? "columna_clave_original" : "columna_clave_nueva";
  const id = useId();
  const [perfil, setPerfil] = useState<PerfilColumna | null>(null);

  useEffect(() => {
    if (!estado.sesion || !valor) {
      setPerfil(null);
      return;
    }
    let vigente = true;
    api
      .perfilColumna(estado.sesion, ranura, valor)
      .then((datos) => {
        if (vigente) setPerfil(datos);
      })
      .catch(() => {
        if (vigente) setPerfil(null);
      });
    return () => {
      vigente = false;
    };
  }, [estado.sesion, ranura, valor]);

  if (!archivo) return null;
  const repite = perfil !== null && perfil.unicos < perfil.no_nulos;

  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie p-5">
      <p className="text-[0.8125rem] font-medium text-tenue">
        {ranura === "a" ? "Versión original" : "Versión nueva"}
      </p>
      <p className="titular mt-0.5 truncate" title={archivo.nombre_mostrado}>
        {archivo.nombre_mostrado}
      </p>
      <label htmlFor={id} className="mt-4 block text-[0.8125rem] font-medium text-tenue">
        Columna clave
      </label>
      <select
        id={id}
        value={valor ?? ""}
        onChange={(evento) =>
          despachar({ tipo: "clave", ranura, valor: evento.target.value || null })
        }
        className={SELECTOR}
      >
        <option value="">Seleccione una columna…</option>
        {archivo.columnas.map((columna) => (
          <option key={columna.nombre} value={columna.nombre}>
            {columna.nombre}
          </option>
        ))}
      </select>
      <MarcaColumna
        columna={buscarCampo(estado.configuracion, campo)}
        enUso={estado.configuracion}
        valor={valor}
        onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
      />
      {perfil && (
        <>
          <dl className="mt-4 grid grid-cols-3 gap-3 rounded-xl bg-relleno/60 px-4 py-3">
            <Cifra etiqueta="Con dato" valor={numero(perfil.no_nulos)} />
            <Cifra etiqueta="Distintos" valor={numero(perfil.unicos)} alerta={repite} />
            <Cifra etiqueta="Vacíos" valor={numero(perfil.vacios)} alerta={perfil.vacios > 0} />
          </dl>
          {(repite || perfil.vacios > 0) && (
            <p className="mt-3 text-sm text-alerta">
              {repite
                ? "Esta columna repite valores: esas filas no se podrán comparar."
                : "Hay filas sin clave: esas filas no se podrán comparar."}
            </p>
          )}
        </>
      )}
    </div>
  );
}

function Cifra({
  etiqueta,
  valor,
  alerta = false,
}: {
  etiqueta: string;
  valor: string;
  alerta?: boolean;
}) {
  return (
    <div>
      <dt className="pie">{etiqueta}</dt>
      <dd className={`cifra text-xl font-semibold ${alerta ? "text-alerta" : "text-tinta"}`}>
        {valor}
      </dd>
    </div>
  );
}
