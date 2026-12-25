import { Download, RefreshCw, ShieldAlert, ShieldCheck } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import Campo, { CLASE_CAMPO } from "../componentes/Campo";
import EncabezadoPantalla from "../componentes/EncabezadoPantalla";
import { Cargando, Vacio } from "../componentes/estados";
import Etiqueta from "../componentes/Etiqueta";
import { CABECERA_TABLA, CELDA_TABLA, MARCO_TABLA, TABLA } from "../componentes/tabla";
import Tarjeta from "../componentes/Tarjeta";
import { ErrorApi, apiActividad, apiUsuarios } from "../servicios/api";
import { bytes, numero, plural } from "../servicios/formato";
import type { Persona } from "../tipos/acceso";
import {
  AUTORES_ESPECIALES,
  CAMPOS_CUENTA,
  ETIQUETAS_DETALLE,
  FASES,
  FILTROS_VACIOS,
  FORMATOS,
  MOTIVOS,
  RANURAS,
  RESULTADOS_ACTIVIDAD,
  TIPOS_ACTIVIDAD,
  TRABAJOS_ACTIVIDAD,
  textoTipo,
  textoTrabajo,
  type ApunteActividad,
  type FiltrosActividad,
  type GrupoActividad,
  type IntegridadActividad,
  type TipoActividad,
  type ZonaServidor,
} from "../tipos/actividad";

interface Props {
  onVolver: () => void;
  /** Un 403 «sólo para administradores»: otra persona le quitó el papel. */
  onPapelPerdido: () => void;
  persona: Persona;
  /** Con los que se abre, viniendo de «Estado del servidor». */
  filtrosIniciales?: Partial<FiltrosActividad>;
}

// La hora de cada apunte llega en UTC y se muestra en la de este equipo.
const FECHA = new Intl.DateTimeFormat("es-MX", {
  day: "numeric",
  month: "short",
  year: "numeric",
});
const HORA = new Intl.DateTimeFormat("es-MX", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});
const FECHA_Y_HORA = new Intl.DateTimeFormat("es-MX", {
  day: "numeric",
  month: "long",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

/** Los tipos agrupados para el filtro, en el orden en que se declararon. */
const GRUPOS_TIPO: { grupo: GrupoActividad; tipos: TipoActividad[] }[] = (() => {
  const grupos = new Map<GrupoActividad, TipoActividad[]>();
  for (const [tipo, { grupo }] of Object.entries(TIPOS_ACTIVIDAD) as [
    TipoActividad,
    { grupo: GrupoActividad },
  ][]) {
    grupos.set(grupo, [...(grupos.get(grupo) ?? []), tipo]);
  }
  return [...grupos].map(([grupo, tipos]) => ({ grupo, tipos }));
})();

/** Quién hizo qué y cuándo. Sólo para administradores (el servidor lo vuelve a
 *  comprobar en cada petición). Consultar no se apunta; descargar el CSV sí.
 *
 *  Arriba, si la cadena de apuntes sigue intacta: si alguien cambió la base
 *  fuera de la aplicación, se dice en rojo y qué hacer. */
export default function PantallaActividad({
  onVolver,
  onPapelPerdido,
  persona,
  filtrosIniciales,
}: Props) {
  const encabezado = useRef<HTMLHeadingElement>(null);
  const [filtros, setFiltros] = useState<FiltrosActividad>({
    ...FILTROS_VACIOS,
    ...filtrosIniciales,
  });
  const [apuntes, setApuntes] = useState<ApunteActividad[] | null>(null);
  const [siguiente, setSiguiente] = useState<number | null>(null);
  const [zona, setZona] = useState<ZonaServidor | null>(null);
  // Qué se está cargando: la primera página (un filtro nuevo, «Actualizar») o la
  // siguiente («Cargar más»). Con la primera, la tabla de antes se atenúa: sus
  // filas son de otros filtros.
  const [cargando, setCargando] = useState<"primera" | "siguiente" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [integridad, setIntegridad] = useState<IntegridadActividad | null>(null);
  const [errorIntegridad, setErrorIntegridad] = useState<string | null>(null);
  const [comprobando, setComprobando] = useState(false);
  const [personas, setPersonas] = useState<Map<string, string>>(new Map());
  const [descargando, setDescargando] = useState(false);
  const [errorDescarga, setErrorDescarga] = useState<string | null>(null);
  // Cada consulta lleva su número: la respuesta de una consulta que ya no es la
  // vigente (se cambió un filtro mientras tanto) no pisa la de la nueva.
  const consultaVigente = useRef(0);

  const avisarPapel = useRef(onPapelPerdido);
  useEffect(() => {
    avisarPapel.current = onPapelPerdido;
  });

  /** Devuelve el mensaje que mostrar, o `null` si el papel se perdió. Una falla
   *  que no viene de la API (un error de la propia página) no se relanza: quien
   *  llama lo hace con `void` y quedaría sin capturar. */
  const mensajeDe = useCallback((fallo: unknown): string | null => {
    if (!(fallo instanceof ErrorApi)) {
      console.error(fallo);
      return "Algo falló en esta pantalla. Vuelva a intentarlo; si se repite, recargue la página.";
    }
    if (fallo.codigo === "ACCESO_DENEGADO") {
      avisarPapel.current();
      return null;
    }
    return fallo.message;
  }, []);

  const fechasAlReves =
    filtros.desde !== "" && filtros.hasta !== "" && filtros.desde > filtros.hasta;

  const consultar = useCallback(
    async (deFiltros: FiltrosActividad, antesDe: number | null) => {
      const numeroConsulta = ++consultaVigente.current;
      setCargando(antesDe === null ? "primera" : "siguiente");
      try {
        const pagina = await apiActividad.listar(deFiltros, antesDe);
        if (numeroConsulta !== consultaVigente.current) return;
        setApuntes((antes) =>
          antesDe === null ? pagina.apuntes : [...(antes ?? []), ...pagina.apuntes],
        );
        setSiguiente(pagina.siguiente);
        setZona(pagina.zona);
        setError(null);
      } catch (fallo) {
        if (numeroConsulta !== consultaVigente.current) return;
        if (antesDe === null) {
          // Las filas que había son de los filtros de antes: no se dejan bajo los nuevos.
          setApuntes(null);
          setSiguiente(null);
        }
        const mensaje = mensajeDe(fallo);
        if (mensaje !== null) setError(mensaje);
      } finally {
        if (numeroConsulta === consultaVigente.current) setCargando(null);
      }
    },
    [mensajeDe],
  );

  const comprobar = useCallback(async () => {
    setComprobando(true);
    try {
      setIntegridad(await apiActividad.integridad());
      setErrorIntegridad(null);
    } catch (fallo) {
      const mensaje = mensajeDe(fallo);
      if (mensaje !== null) setErrorIntegridad(mensaje);
    } finally {
      setComprobando(false);
    }
  }, [mensajeDe]);

  useEffect(() => {
    encabezado.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
    void comprobar();
    // Para el filtro por persona y para leer los nombres del detalle. Si falla,
    // la tabla funciona igual con los nombres que trae cada apunte.
    apiUsuarios
      .listar()
      .then((filas) => setPersonas(new Map(filas.map((fila) => [fila.usuario, fila.nombre]))))
      .catch((fallo: unknown) => {
        if (fallo instanceof ErrorApi && fallo.codigo === "ACCESO_DENEGADO") {
          avisarPapel.current();
        }
      });
  }, [comprobar]);

  // Cada cambio de filtro vuelve a la primera página.
  useEffect(() => {
    if (fechasAlReves) {
      consultaVigente.current++;
      setCargando(null);
      return;
    }
    void consultar(filtros, null);
  }, [filtros, fechasAlReves, consultar]);

  function cambiar(clave: keyof FiltrosActividad, valor: string) {
    setFiltros((antes) => ({ ...antes, [clave]: valor }));
  }

  async function descargar() {
    setDescargando(true);
    setErrorDescarga(null);
    try {
      await apiActividad.descargarCsv(filtros);
    } catch (fallo) {
      const mensaje = mensajeDe(fallo);
      if (mensaje !== null) setErrorDescarga(mensaje);
    } finally {
      setDescargando(false);
    }
  }

  const hayFiltros = Object.values(filtros).some((valor) => valor !== "");

  return (
    <div>
      <EncabezadoPantalla
        titulo="Actividad"
        descripcion="Quién entró, qué archivos subió y descargó y qué trabajos lanzó. Se guarda dos años y nadie lo puede borrar ni cambiar desde la aplicación. Consultarlo no queda apuntado; descargarlo, sí."
        onVolver={onVolver}
        referencia={encabezado}
        acciones={
          <Boton
            tono="secundario"
            onClick={() => {
              if (!fechasAlReves) void consultar(filtros, null);
              void comprobar();
            }}
            icono={<RefreshCw size={14} />}
          >
            Actualizar
          </Boton>
        }
      />

      <EstadoIntegridad
        integridad={integridad}
        error={errorIntegridad}
        comprobando={comprobando}
        onComprobar={() => void comprobar()}
      />

      <Tarjeta titulo="Filtros" className="mb-5">
        <Filtros
          filtros={filtros}
          personas={personas}
          actual={persona.usuario}
          zona={zona}
          fechasAlReves={fechasAlReves}
          onCambiar={cambiar}
          onQuitar={hayFiltros ? () => setFiltros(FILTROS_VACIOS) : undefined}
        />
      </Tarjeta>

      <Tarjeta
        titulo="Apuntes"
        descripcion={
          apuntes === null || fechasAlReves
            ? undefined
            : `${plural(apuntes.length, "apunte cargado", "apuntes cargados")}${
                siguiente !== null ? " (hay más)" : ""
              }, del más reciente al más antiguo. Horas de este equipo.`
        }
        accion={
          <Boton
            tono="secundario"
            cargando={descargando}
            disabled={fechasAlReves}
            onClick={() => void descargar()}
            icono={<Download size={14} />}
          >
            Descargar CSV
          </Boton>
        }
      >
        {errorDescarga && (
          <div className="desplegar mb-4">
            <Alerta tono="error" titulo="No se descargó el registro">
              {errorDescarga}
            </Alerta>
          </div>
        )}
        {error && (
          <div className="desplegar mb-4">
            <Alerta tono="error" titulo="No se pudo cargar el registro">
              {error}
            </Alerta>
          </div>
        )}
        {fechasAlReves ? (
          <Vacio>Corrija las fechas para ver los apuntes.</Vacio>
        ) : apuntes === null ? (
          error ? (
            <p className="pie">No se pudo cargar el registro.</p>
          ) : (
            <Cargando>Cargando…</Cargando>
          )
        ) : apuntes.length === 0 ? (
          <Vacio>
            {hayFiltros ? "No hay apuntes con estos filtros." : "Todavía no hay apuntes."}
          </Vacio>
        ) : (
          <div
            aria-busy={cargando === "primera" || undefined}
            className={
              cargando === "primera" ? "recargando" : ""
            }
          >
            {cargando === "primera" && <p className="sr-only">Cargando…</p>}
            <TablaApuntes apuntes={apuntes} personas={personas} />
            {siguiente !== null && (
              <div className="mt-4 flex justify-center">
                <Boton
                  tono="secundario"
                  cargando={cargando === "siguiente"}
                  // Mientras se recarga la primera página, la siguiente de antes ya no
                  // vale: tampoco por teclado (la atenuación sólo frena el mouse).
                  disabled={cargando === "primera"}
                  onClick={() => void consultar(filtros, siguiente)}
                >
                  Cargar más
                </Boton>
              </div>
            )}
          </div>
        )}
      </Tarjeta>
    </div>
  );
}

function EstadoIntegridad({
  integridad,
  error,
  comprobando,
  onComprobar,
}: {
  integridad: IntegridadActividad | null;
  error: string | null;
  comprobando: boolean;
  onComprobar: () => void;
}) {
  let contenido: ReactNode;
  if (error && !integridad) {
    contenido = (
      <Alerta tono="aviso" titulo="No se pudo comprobar el registro">
        {error}
      </Alerta>
    );
  } else if (!integridad) {
    contenido = (
      <p className="pie flex items-center gap-2" aria-busy="true">
        <ShieldCheck size={15} aria-hidden /> Comprobando que el registro esté intacto…
      </p>
    );
  } else if (!integridad.integra) {
    const { apunte } = integridad;
    contenido = (
      <Alerta
        tono="error"
        titulo={`Atención: el registro se modificó fuera de la aplicación${
          apunte !== null ? ` desde el apunte #${apunte}` : ""
        }`}
      >
        <span className="block">{integridad.problema}</span>
        {apunte !== null && (
          // El número es el primero que falta o el que no cuadra: si se borró, no está
          // en la tabla y buscarlo confundiría.
          <span className="mt-1.5 block">
            Si el apunte #{apunte} no aparece en la lista, es uno de los que faltan.
          </span>
        )}
        <span className="mt-1.5 block">
          <strong className="font-semibold">Qué hacer:</strong> avise a quien instaló el
          servidor y no borre ni sustituya las copias de seguridad: son las que permiten saber
          qué se cambió. La aplicación sigue apuntando con normalidad.
        </span>
      </Alerta>
    );
  } else {
    contenido = (
      <div className="flex flex-col gap-3">
        <Alerta
          tono="exito"
          titulo={
            integridad.desde
              ? `Registro íntegro desde el ${FECHA_Y_HORA.format(new Date(integridad.desde))}`
              : "Registro íntegro"
          }
          anunciar={false}
        >
          {integridad.comprobados === 0
            ? "Todavía no hay apuntes."
            : integridad.comprobados === 1
              ? "Se comprobó 1 apunte: no se cambió, borró ni intercaló fuera de la aplicación."
              : `Se comprobaron ${plural(integridad.comprobados, "apunte", "apuntes")}: ninguno se cambió, borró ni intercaló fuera de la aplicación.`}
        </Alerta>
        {integridad.aviso && (
          <Alerta tono="aviso" titulo="Conviene saberlo">
            {integridad.aviso}
          </Alerta>
        )}
      </div>
    );
  }

  // Una comprobación que falla después de otra buena no deja el resultado de
  // antes como si fuera de ahora: se dice que no se pudo volver a comprobar y lo
  // de antes queda debajo, atenuado, como lo último que se supo. Salvo si lo de
  // antes era una manipulación: esa alerta roja no se atenúa (no deja de ser cierta
  // porque ahora no se pueda comprobar).
  const sinRecomprobar = error !== null && integridad !== null;
  const atenuar = sinRecomprobar && integridad.integra;

  return (
    <section aria-label="Estado del registro" className="mb-5">
      <div className="flex flex-wrap items-start gap-3">
        <span aria-hidden className="mt-3 text-tenue max-sm:hidden">
          {integridad && !integridad.integra ? (
            <ShieldAlert size={18} className="text-fallo" />
          ) : (
            <ShieldCheck size={18} />
          )}
        </span>
        <div className="flex min-w-0 flex-1 basis-full flex-col gap-3 sm:basis-0">
          {sinRecomprobar && (
            <Alerta tono="aviso" titulo="No se pudo volver a comprobar el registro">
              {error} Lo de debajo es el resultado de la comprobación anterior, no de ahora.
            </Alerta>
          )}
          <div className={atenuar ? "opacity-60" : undefined}>{contenido}</div>
        </div>
        <Boton
          tono="sutil"
          cargando={comprobando}
          onClick={onComprobar}
          className="mt-1 shrink-0 self-start"
        >
          Comprobar
        </Boton>
      </div>
    </section>
  );
}

function Filtros({
  filtros,
  personas,
  actual,
  zona,
  fechasAlReves,
  onCambiar,
  onQuitar,
}: {
  filtros: FiltrosActividad;
  personas: Map<string, string>;
  actual: string;
  zona: ZonaServidor | null;
  fechasAlReves: boolean;
  onCambiar: (clave: keyof FiltrosActividad, valor: string) => void;
  onQuitar?: () => void;
}) {
  const id = useId();
  const ordenadas = [...personas].sort(([, a], [, b]) => a.localeCompare(b, "es"));
  // Un filtro por una cuenta que no está en la lista (se cargó antes, o ya no
  // existe) se sigue viendo elegido.
  const fuera =
    filtros.usuario !== "" &&
    !personas.has(filtros.usuario) &&
    !(filtros.usuario in AUTORES_ESPECIALES);

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Campo id={`${id}-persona`} etiqueta="Persona">
          <select
            id={`${id}-persona`}
            value={filtros.usuario}
            onChange={(evento) => onCambiar("usuario", evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          >
            <option value="">Todas</option>
            {ordenadas.map(([usuario, nombre]) => (
              <option key={usuario} value={usuario}>
                {nombre} ({usuario}){usuario === actual ? " · usted" : ""}
              </option>
            ))}
            {fuera && <option value={filtros.usuario}>{filtros.usuario}</option>}
            <optgroup label="Sin persona">
              {Object.entries(AUTORES_ESPECIALES).map(([usuario, texto]) => (
                <option key={usuario} value={usuario}>
                  {texto}
                </option>
              ))}
            </optgroup>
          </select>
        </Campo>
        <Campo id={`${id}-tipo`} etiqueta="Acción">
          <select
            id={`${id}-tipo`}
            value={filtros.tipo}
            onChange={(evento) => onCambiar("tipo", evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          >
            <option value="">Todas</option>
            {GRUPOS_TIPO.map(({ grupo, tipos }) => (
              <optgroup key={grupo} label={grupo}>
                {tipos.map((tipo) => (
                  <option key={tipo} value={tipo}>
                    {TIPOS_ACTIVIDAD[tipo].texto}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </Campo>
        <Campo id={`${id}-trabajo`} etiqueta="Tarea">
          <select
            id={`${id}-trabajo`}
            value={filtros.trabajo}
            onChange={(evento) => onCambiar("trabajo", evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          >
            <option value="">Todas</option>
            {Object.entries(TRABAJOS_ACTIVIDAD).map(([trabajo, texto]) => (
              <option key={trabajo} value={trabajo}>
                {texto}
              </option>
            ))}
          </select>
        </Campo>
        <Campo id={`${id}-desde`} etiqueta="Desde el día">
          <input
            id={`${id}-desde`}
            type="date"
            value={filtros.desde}
            max={filtros.hasta || undefined}
            aria-describedby={`${id}-zona`}
            aria-invalid={fechasAlReves || undefined}
            onChange={(evento) => onCambiar("desde", evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <Campo id={`${id}-hasta`} etiqueta="Hasta el día (incluido)">
          <input
            id={`${id}-hasta`}
            type="date"
            value={filtros.hasta}
            min={filtros.desde || undefined}
            aria-describedby={`${id}-zona`}
            aria-invalid={fechasAlReves || undefined}
            onChange={(evento) => onCambiar("hasta", evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <div className="flex items-end">
          {onQuitar && (
            <Boton tono="sutil" onClick={onQuitar}>
              Quitar los filtros
            </Boton>
          )}
        </div>
      </div>
      {fechasAlReves && (
        <Alerta tono="aviso" titulo="Las fechas están al revés">
          El día «desde» es posterior al día «hasta». Cambie una de las dos.
        </Alerta>
      )}
      <p id={`${id}-zona`} className="pie">
        {zona
          ? `Los días se cuentan en la hora del servidor (${
              zona.nombre ? `${zona.nombre}, ` : ""
            }UTC${zona.desplazamiento}). Las horas de la tabla son las de este equipo.`
          : "Los días se cuentan en la hora del servidor. Las horas de la tabla son las de este equipo."}
      </p>
    </div>
  );
}

function TablaApuntes({
  apuntes,
  personas,
}: {
  apuntes: ApunteActividad[];
  personas: Map<string, string>;
}) {
  return (
    // Como la de «Usuarios»: tabla de verdad para el lector de pantalla y, en el
    // celular, cada fila apilada como una ficha.
    <div className={MARCO_TABLA}>
    <table className={`${TABLA} max-md:block`}>
      <thead className="max-md:sr-only">
        <tr>
          <th scope="col" className={CABECERA_TABLA}>
            Fecha y hora
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Persona
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Equipo
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Acción
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Tarea
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Archivos
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Resultado
          </th>
        </tr>
      </thead>
      <tbody className="max-md:block">
        {apuntes.map((apunte) => (
          <FilaApunte key={apunte.id} apunte={apunte} personas={personas} />
        ))}
      </tbody>
    </table>
    </div>
  );
}

function FilaApunte({
  apunte,
  personas,
}: {
  apunte: ApunteActividad;
  personas: Map<string, string>;
}) {
  const momento = new Date(apunte.fecha);
  const archivos = archivosDe(apunte.detalle);
  const detalles = describir(apunte, personas);
  const resultado = RESULTADOS_ACTIVIDAD[apunte.resultado];
  return (
    <tr className="max-md:block max-md:border-t max-md:border-borde max-md:py-3 max-md:first:border-t-0">
      <td className={`${CELDA_TABLA} whitespace-nowrap tabular-nums max-md:block max-md:border-0 max-md:py-0`}>
        <time dateTime={apunte.fecha}>
          <span className="block">{FECHA.format(momento)}</span>
          <span className="pie block">{HORA.format(momento)}</span>
        </time>
        <span className="pie block font-mono" title="Número del apunte">
          <span className="sr-only">Apunte </span>#{apunte.id}
        </span>
      </td>
      <td className={`${CELDA_TABLA} max-md:block max-md:border-0 max-md:py-1`}>
        <EtiquetaMovil>Persona</EtiquetaMovil>
        <Autor usuario={apunte.usuario} nombre={apunte.nombre} />
      </td>
      <td className={`${CELDA_TABLA} pie font-mono max-md:block max-md:py-0 max-md:border-0`}>
        <span className="font-sans md:hidden">Equipo: </span>
        {apunte.ip || "—"}
      </td>
      <td className={`${CELDA_TABLA} max-md:block max-md:border-0 max-md:py-1`}>
        <EtiquetaMovil>Acción</EtiquetaMovil>
        <span className="block">{textoTipo(apunte.tipo)}</span>
        {detalles.length > 0 && (
          <span className="pie block text-pretty">{detalles.join(" · ")}</span>
        )}
      </td>
      <td
        className={`${CELDA_TABLA} max-md:border-0 max-md:py-1 ${
          apunte.trabajo ? "max-md:inline-block" : "max-md:hidden"
        }`}
      >
        <span className="pie md:hidden">Tarea: </span>
        {apunte.trabajo ? textoTrabajo(apunte.trabajo) : <span className="text-tenue">—</span>}
      </td>
      <td className={`${CELDA_TABLA} max-md:block max-md:py-1 max-md:border-0`}>
        {archivos.length === 0 ? (
          <span className="text-tenue max-md:hidden">—</span>
        ) : (
          <>
            <EtiquetaMovil>{archivos.length === 1 ? "Archivo" : "Archivos"}</EtiquetaMovil>
            <ul className="flex flex-col gap-0.5">
              {archivos.map((archivo, indice) => (
                <li key={indice} className="max-w-[16rem] truncate" title={archivo}>
                  {archivo}
                </li>
              ))}
            </ul>
          </>
        )}
      </td>
      <td className={`${CELDA_TABLA} max-md:inline-block max-md:py-1 max-md:border-0`}>
        <Etiqueta tono={resultado.tono}>{resultado.texto}</Etiqueta>
      </td>
    </tr>
  );
}

/** El nombre de la columna encima del valor, sólo en el celular: allí la cabecera
 *  de la tabla no se ve y cada fila es una ficha. En escritorio no existe (la
 *  cabecera ya lo dice). */
function EtiquetaMovil({ children }: { children: ReactNode }) {
  return <span className="pie block md:hidden">{children}</span>;
}

function Autor({ usuario, nombre }: { usuario: string; nombre: string }) {
  if (usuario === "") {
    // Un intento con un nombre que no existe: no se guarda lo tecleado.
    return <span className="text-tenue">Una cuenta que no existe</span>;
  }
  const especial = AUTORES_ESPECIALES[usuario];
  if (especial) return <span className="text-tenue">{especial}</span>;
  return (
    <>
      <span className="block font-medium">{nombre || usuario}</span>
      {nombre ? (
        <span className="pie block font-mono">{usuario}</span>
      ) : (
        <span className="pie block">ya no existe</span>
      )}
    </>
  );
}

function textos(valor: unknown): string[] {
  if (Array.isArray(valor)) return valor.map((elemento) => String(elemento));
  if (typeof valor === "string" && valor !== "") return [valor];
  return [];
}

function cuenta(valor: unknown): number {
  return typeof valor === "number" ? valor : 0;
}

/** Los nombres de archivo del apunte, cada uno con su papel si no es obvio. */
function archivosDe(detalle: Record<string, unknown>): string[] {
  const lista: string[] = [];
  for (const archivo of textos(detalle.base)) lista.push(`Base: ${archivo}`);
  lista.push(...textos(detalle.archivo));
  lista.push(...textos(detalle.archivos));
  const masArchivos = cuenta(detalle.archivos_mas);
  if (masArchivos > 0) lista.push(`y ${plural(masArchivos, "archivo", "archivos")} más`);
  for (const devuelto of textos(detalle.devueltos)) lista.push(`Devuelto: ${devuelto}`);
  const masDevueltos = cuenta(detalle.devueltos_mas);
  if (masDevueltos > 0) lista.push(`y ${plural(masDevueltos, "devuelto", "devueltos")} más`);
  return lista;
}

const CLAVES_YA_MOSTRADAS = new Set([
  "archivo",
  "archivos",
  "archivos_mas",
  "base",
  "devueltos",
  "devueltos_mas",
]);

const ORDEN_CLAVES = [
  "ranura",
  "sobre",
  "cambios",
  "dueno",
  "fase",
  "motivo",
  "minutos",
  "filas",
  "columnas",
  "bytes",
  "algoritmo",
  "umbral",
  "formato",
];

/** Lo que no está en `ORDEN_CLAVES` va detrás, en el orden en que llegó. */
function posicionClave(clave: string): number {
  const posicion = ORDEN_CLAVES.indexOf(clave);
  return posicion === -1 ? ORDEN_CLAVES.length : posicion;
}

function quien(usuario: string, personas: Map<string, string>): string {
  if (AUTORES_ESPECIALES[usuario]) return AUTORES_ESPECIALES[usuario];
  const nombre = personas.get(usuario);
  return nombre ? `${nombre} (${usuario})` : usuario;
}

function diaLegible(valor: unknown): string {
  const texto = String(valor);
  // Un día suelto («2026-11-04») es del servidor: se muestra tal cual, sin
  // pasarlo por la zona de este equipo, que podría cambiarlo de día.
  if (/^\d{4}-\d{2}-\d{2}$/.test(texto)) {
    const [anio, mes, dia] = texto.split("-").map(Number);
    return FECHA.format(new Date(anio, mes - 1, dia));
  }
  const fecha = new Date(texto);
  return Number.isNaN(fecha.getTime()) ? texto : FECHA_Y_HORA.format(fecha);
}

/** El detalle del apunte en frases cortas («1,500 filas», «sobre Ana (ana)»).
 *  Nunca el JSON en bruto: una clave desconocida sale con su nombre. */
function describir(apunte: ApunteActividad, personas: Map<string, string>): string[] {
  const { detalle, tipo } = apunte;
  const partes: string[] = [];
  // El servidor guarda las claves por orden alfabético; se leen mejor en éste.
  const claves = Object.entries(detalle).sort(
    ([a], [b]) => posicionClave(a) - posicionClave(b),
  );
  for (const [clave, valor] of claves) {
    if (CLAVES_YA_MOSTRADAS.has(clave) || valor === null || valor === "") continue;
    if (tipo === "ACTIVIDAD_EXPORTADA" && ["usuario", "tipo", "trabajo"].includes(clave)) {
      continue; // van juntos más abajo, como «con los filtros…»
    }
    switch (clave) {
      case "sobre":
        partes.push(`sobre ${quien(String(valor), personas)}`);
        break;
      case "dueno":
        partes.push(`de ${quien(String(valor), personas)}`);
        break;
      case "cambios":
        if (Array.isArray(valor)) {
          if (valor.length === 0) break;
          const campos = valor.map((campo) => CAMPOS_CUENTA[String(campo)] ?? String(campo));
          partes.push(`cambió: ${campos.join(", ")}`);
        } else {
          partes.push(plural(cuenta(valor), "cambio", "cambios"));
        }
        break;
      case "bytes":
        partes.push(bytes(cuenta(valor)));
        break;
      case "ranura":
        partes.push(`como ${RANURAS[String(valor)] ?? String(valor)}`);
        break;
      case "fase":
        partes.push(FASES[String(valor)] ?? String(valor));
        break;
      case "motivo":
        partes.push(MOTIVOS[String(valor)] ?? `motivo: ${String(valor)}`);
        break;
      case "minutos":
        partes.push(`bloqueada ${plural(cuenta(valor), "minuto", "minutos")}`);
        break;
      case "confianza":
        // Con 0 (una entrada normal) no se dice nada.
        if (cuenta(valor) === 1) partes.push("en un navegador de confianza");
        break;
      case "borrados":
        partes.push(plural(cuenta(valor), "apunte borrado", "apuntes borrados"));
        break;
      case "desde":
        partes.push(`desde el ${diaLegible(valor)}`);
        break;
      case "hasta":
        partes.push(`hasta el ${diaLegible(valor)}`);
        break;
      case "umbral":
        partes.push(`umbral ${numero(cuenta(valor))}`);
        break;
      case "formato":
        partes.push(`${ETIQUETAS_DETALLE[clave]} ${FORMATOS[String(valor)] ?? String(valor)}`);
        break;
      case "algoritmo":
        partes.push(`${ETIQUETAS_DETALLE[clave]} ${String(valor)}`);
        break;
      default:
        if (typeof valor === "number") {
          partes.push(`${numero(valor)} ${ETIQUETAS_DETALLE[clave] ?? clave}`);
        } else {
          partes.push(`${ETIQUETAS_DETALLE[clave] ?? clave}: ${textos(valor).join(", ")}`);
        }
    }
  }
  if (tipo === "ACTIVIDAD_EXPORTADA") {
    const filtros: string[] = [];
    if (typeof detalle.usuario === "string") filtros.push(quien(detalle.usuario, personas));
    if (typeof detalle.tipo === "string") filtros.push(`«${textoTipo(detalle.tipo)}»`);
    if (typeof detalle.trabajo === "string") filtros.push(textoTrabajo(detalle.trabajo));
    if (filtros.length > 0) partes.unshift(`filtros: ${filtros.join(", ")}`);
    else if (!("desde" in detalle) && !("hasta" in detalle)) partes.unshift("sin filtros");
  }
  return partes;
}
