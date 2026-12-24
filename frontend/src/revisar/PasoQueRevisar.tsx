import { Loader2, Play, RotateCw } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import { GuardarConfiguracion, MarcaColumna } from "../componentes/Configuracion";
import Etiqueta from "../componentes/Etiqueta";
import { AccionPrincipal } from "../componentes/Pantalla";
import Tarjeta from "../componentes/Tarjeta";
import { useSondeo } from "../componentes/useSondeo";
import {
  type Accion,
  type ColumnaElegida,
  type DatoComparado,
  type EstadoRevisar,
  comparacionIncompleta,
  construirConfiguracion,
  enMarcha,
  nombreConfiguracion,
  pideAlgo,
  puedeRevisar,
  rangoAlReves,
} from "../estado/revisar";
import { ErrorApi, apiRevision } from "../servicios/api";
import { buscarCampo } from "../servicios/configuracion";
import { plural } from "../servicios/formato";
import type { OpcionesRevision, SolicitudRevision, TipoRevision } from "../tipos/revision";

interface Props {
  estado: EstadoRevisar;
  despachar: (accion: Accion) => void;
  solicitud: SolicitudRevision;
}

const REVISIONES: { valor: TipoRevision; etiqueta: string }[] = [
  { valor: "curp", etiqueta: "CURP" },
  { valor: "rfc", etiqueta: "RFC" },
  { valor: "fecha", etiqueta: "Fecha" },
  { valor: "correo", etiqueta: "Correo" },
  { valor: "telefono", etiqueta: "Teléfono" },
  { valor: "cp", etiqueta: "Código postal" },
];

const COMPARADOS: { dato: DatoComparado; etiqueta: string; ayuda?: string }[] = [
  { dato: "nacimiento", etiqueta: "Fecha de nacimiento" },
  { dato: "sexo", etiqueta: "Sexo" },
  { dato: "rfc", etiqueta: "RFC" },
  {
    dato: "nombre",
    etiqueta: "Nombre",
    ayuda: "Si los apellidos van en la misma columna, elija sólo ésta.",
  },
  {
    dato: "paterno",
    etiqueta: "Primer apellido",
    ayuda: "O la columna con los dos apellidos juntos.",
  },
  { dato: "materno", etiqueta: "Segundo apellido" },
];

const SELECTOR =
  "w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm font-medium";

export default function PasoQueRevisar({ estado, despachar, solicitud }: Props) {
  const [lanzando, setLanzando] = useState(false);
  const [cancelando, setCancelando] = useState(false);

  const corriendo = enMarcha(estado);
  const sondeo = useSondeo({
    sesion: estado.sesion,
    idTarea: estado.idTarea,
    activo: corriendo,
    consultar: apiRevision.progreso,
    recoger: apiRevision.resumen,
    alProgresar: (progreso) => despachar({ tipo: "progreso", valor: progreso }),
    alCompletar: (resumen) => despachar({ tipo: "resumen", valor: resumen }),
    alCancelar: () => despachar({ tipo: "cancelado" }),
    alFallar: (progreso) =>
      despachar({
        tipo: "error",
        valor: progreso.mensaje_error ?? "La revisión terminó con un error.",
      }),
    alPerder: (mensaje) => despachar({ tipo: "tareaPerdida", mensaje }),
    sinContacto: "Se perdió el contacto con la revisión.",
  });

  // Cualquier cambio de tarea deja «Cancelar» disponible: si la anterior terminó
  // justo al darle clic, no se arrastra.
  useEffect(() => {
    setCancelando(false);
  }, [estado.idTarea]);

  // Dos clics en el mismo ciclo lanzarían dos revisiones: el estado de React no
  // cambia hasta el siguiente dibujo.
  const ocupada = useRef(false);
  async function lanzar() {
    if (ocupada.current) return;
    ocupada.current = true;
    setLanzando(true);
    despachar({ tipo: "error", valor: null });
    try {
      const respuesta = await apiRevision.lanzar(estado.sesion!, solicitud);
      despachar({ tipo: "lanzado", idTarea: respuesta.id_tarea });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo lanzar la revisión.",
      });
    } finally {
      ocupada.current = false;
      setLanzando(false);
    }
  }

  async function cancelar() {
    setCancelando(true);
    try {
      await apiRevision.cancelar(estado.sesion!, estado.idTarea!);
      // El sondeo verá la tarea cancelada y devolverá lo elegido.
    } catch (error) {
      setCancelando(false);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cancelar la revisión.",
      });
    }
  }

  if (!estado.archivo || !estado.propuestas) {
    return (
      <p className="flex items-center gap-2 text-sm text-tenue">
        <Loader2 size={15} className="animate-spin" />
        Leyendo las columnas del archivo…
      </p>
    );
  }

  if (corriendo) {
    return (
      <div className="flex flex-col gap-4">
        {sondeo.aviso && (
          <AvisoSinRespuesta aviso={sondeo.aviso} onDejarDeEsperar={sondeo.dejarDeEsperar} />
        )}
        <BarraProgreso
          progreso={estado.progreso}
          etiquetaProcesadas={
            estado.progreso?.fase === "comparando" ? "Filas comparadas" : "Columnas revisadas"
          }
        />
        <p className="pie text-center">
          Puede dejar esta pantalla abierta; la revisión se está ejecutando en el servidor.
        </p>
        <AccionPrincipal>
          <Boton tono="secundario" onClick={cancelar} cargando={cancelando}>
            Cancelar la revisión
          </Boton>
        </AccionPrincipal>
      </div>
    );
  }

  const ejemplos = new Map(estado.propuestas.columnas.map((c) => [c.nombre, c.ejemplos]));
  const cuantas = solicitud.columnas.length;

  return (
    <div className="flex flex-col gap-5">
      {estado.descartadas.length > 0 && (
        <Alerta
          tono="aviso"
          titulo={
            estado.descartadas.length === 1
              ? "Una columna de la configuración no se aplicó"
              : `${estado.descartadas.length} columnas de la configuración no se aplicaron`
          }
        >
          <ul className={estado.descartadas.length > 1 ? "mt-1 list-disc pl-5" : undefined}>
            {estado.descartadas.map((d) => (
              <li key={d.clave}>
                La configuración usaba «{d.guardada}»: {d.motivo}.
              </li>
            ))}
          </ul>
        </Alerta>
      )}

      {estado.progreso?.estado === "error" && (
        <Alerta tono="error" titulo="La revisión no se completó">
          {estado.progreso.mensaje_error}
        </Alerta>
      )}

      {/* Un cambio mientras se lanza se vería elegido sin haberse revisado. */}
      <fieldset disabled={lanzando} className="contents">
        <Tarjeta
          titulo="Columnas"
          descripcion={
            cuantas === 0
              ? "Elija qué revisar en cada columna."
              : `Se revisarán ${plural(cuantas, "columna", "columnas")}. Compruebe lo propuesto y cambie lo que haga falta.`
          }
          className="overflow-hidden"
        >
          <ul className="-mx-5 -mt-1 -mb-5 divide-y divide-borde">
            {estado.columnas.map((columna) => (
              <FilaColumna
                key={columna.nombre}
                columna={columna}
                ejemplos={ejemplos.get(columna.nombre) ?? []}
                estado={estado}
                despachar={despachar}
              />
            ))}
          </ul>
        </Tarjeta>

        <ComparacionCurp estado={estado} despachar={despachar} />
      </fieldset>

      <p className="pie text-center text-balance">
        Sólo se señala lo que está mal escrito o no cuadra: no se consulta a RENAPO ni al SAT, así
        que una clave bien formada puede no existir. Su archivo no se cambia.
      </p>

      {puedeRevisar(estado) && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <p className="pie mr-auto">¿Lo repetirá con otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido={nombreConfiguracion(estado)}
            construir={(nombre) => construirConfiguracion(estado, nombre)}
          />
        </div>
      )}

      <AccionPrincipal>
        <Boton
          tono={estado.resumen ? "secundario" : undefined}
          onClick={lanzar}
          cargando={lanzando}
          disabled={lanzando || !puedeRevisar(estado)}
          icono={estado.progreso?.estado === "error" ? <RotateCw size={15} /> : <Play size={15} />}
        >
          {estado.resumen ? "Revisar de nuevo" : "Revisar el archivo"}
        </Boton>
      </AccionPrincipal>
    </div>
  );
}

function FilaColumna({
  columna,
  ejemplos,
  estado,
  despachar,
}: {
  columna: ColumnaElegida;
  ejemplos: string[];
  estado: EstadoRevisar;
  despachar: (accion: Accion) => void;
}) {
  const id = useId();
  const { nombre } = columna;
  const cambiar = (cambio: Partial<OpcionesRevision>) =>
    despachar({ tipo: "columna", nombre, cambio });
  const sugerida = estado.configuracion?.columnas.find(
    (c) => c.campo === "columnas" && c.estado === "sugerida" && c.columna === nombre,
  );
  const alReves = rangoAlReves(columna);

  return (
    <li className={pideAlgo(columna) ? "bg-acento-suave/35" : undefined}>
      <fieldset className="grid items-center gap-x-6 gap-y-2.5 px-5 py-3 sm:grid-cols-[minmax(0,1fr)_11rem_auto]">
        <legend className="sr-only">Qué revisar en {nombre}</legend>
        <div className="min-w-0">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm font-medium">
            <span className="min-w-0 truncate" title={nombre}>
              {nombre}
            </span>
            {columna.propuesta && (
              <Etiqueta tono="acento" titulo="Lo eligió la aplicación: compruébelo">
                Propuesta
              </Etiqueta>
            )}
          </p>
          <p className="pie truncate" title={ejemplos.join(" · ")}>
            {ejemplos.length > 0 ? ejemplos.join(" · ") : "Sin datos"}
          </p>
        </div>
        <select
          aria-label={`Revisión de ${nombre}`}
          value={columna.revision ?? ""}
          onChange={(evento) =>
            cambiar({ revision: (evento.target.value || null) as TipoRevision | null })
          }
          className={SELECTOR}
        >
          <option value="">Ninguna revisión</option>
          {REVISIONES.map((revision) => (
            <option key={revision.valor} value={revision.valor}>
              {revision.etiqueta}
            </option>
          ))}
        </select>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          <Marca
            etiqueta="Obligatoria"
            marcada={columna.obligatoria}
            onCambio={(valor) => cambiar({ obligatoria: valor })}
          />
          <Marca
            etiqueta="Sin repetir"
            marcada={columna.sin_repetir}
            onCambio={(valor) => cambiar({ sin_repetir: valor })}
          />
        </div>

        {columna.revision === "fecha" && (
          <div className="flex flex-wrap items-end gap-x-5 gap-y-2.5 sm:col-span-3">
            <Dia
              id={`${id}-desde`}
              etiqueta="Desde el día"
              valor={columna.desde}
              alReves={alReves}
              describe={`${id}-rango`}
              onCambio={(valor) => cambiar({ desde: valor })}
            />
            <Dia
              id={`${id}-hasta`}
              etiqueta="Hasta el día (incluido)"
              valor={columna.hasta}
              alReves={alReves}
              describe={`${id}-rango`}
              onCambio={(valor) => cambiar({ hasta: valor })}
            />
            <span className="pb-2">
              <Marca
                etiqueta="Permitir fechas futuras"
                marcada={columna.permitir_futuras}
                onCambio={(valor) => cambiar({ permitir_futuras: valor })}
              />
            </span>
            {alReves && (
              <p id={`${id}-rango`} className="pie basis-full text-alerta">
                La fecha inicial es posterior a la final.
              </p>
            )}
          </div>
        )}

        {sugerida && (
          <div className="sm:col-span-3">
            <MarcaColumna
              columna={sugerida}
              enUso={estado.configuracion}
              onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
            />
          </div>
        )}
      </fieldset>
    </li>
  );
}

function Marca({
  etiqueta,
  marcada,
  onCambio,
}: {
  etiqueta: string;
  marcada: boolean;
  onCambio: (valor: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-sm">
      <input
        type="checkbox"
        checked={marcada}
        onChange={(evento) => onCambio(evento.target.checked)}
      />
      {etiqueta}
    </label>
  );
}

function Dia({
  id,
  etiqueta,
  valor,
  alReves,
  describe,
  onCambio,
}: {
  id: string;
  etiqueta: string;
  valor: string | null;
  alReves: boolean;
  describe: string;
  onCambio: (valor: string | null) => void;
}) {
  return (
    <div>
      <label htmlFor={id} className="pie block">
        {etiqueta}
      </label>
      <input
        id={id}
        type="date"
        value={valor ?? ""}
        aria-invalid={alReves || undefined}
        aria-describedby={alReves ? describe : undefined}
        onChange={(evento) => onCambio(evento.target.value || null)}
        className="mt-1 rounded-(--radius-control) border border-borde bg-elevada px-3 py-1.5 text-sm"
      />
    </div>
  );
}

/** Con qué columnas de la misma fila se compara la CURP. */
function ComparacionCurp({
  estado,
  despachar,
}: {
  estado: EstadoRevisar;
  despachar: (accion: Accion) => void;
}) {
  const { comparacion } = estado;
  const visibles = COMPARADOS.filter(
    ({ dato }) =>
      (dato !== "paterno" || comparacion.nombre) && (dato !== "materno" || comparacion.paterno),
  );
  return (
    <Tarjeta
      titulo="La CURP contra sus datos"
      descripcion="La CURP lleva la fecha de nacimiento, el sexo y letras del nombre: se comprueba que coincidan con las otras columnas de la misma fila."
      accion={
        estado.comparacionPropuesta ? (
          <Etiqueta tono="acento" titulo="Lo eligió la aplicación: compruébelo">
            Propuesta
          </Etiqueta>
        ) : undefined
      }
    >
      <div className="grid gap-x-6 gap-y-4 sm:grid-cols-2 lg:grid-cols-3">
        <SelectorComparado
          dato="curp"
          etiqueta="Columna de la CURP"
          ninguna="No comparar"
          estado={estado}
          despachar={despachar}
        />
        {comparacion.curp &&
          visibles.map(({ dato, etiqueta, ayuda }) => (
            <SelectorComparado
              key={dato}
              dato={dato}
              etiqueta={etiqueta}
              ayuda={ayuda}
              ninguna="Ninguna"
              estado={estado}
              despachar={despachar}
            />
          ))}
      </div>
      {comparacionIncompleta(comparacion) && (
        <p className="pie mt-3 text-alerta">
          Elija al menos una columna con la que comparar la CURP, o «No comparar».
        </p>
      )}
    </Tarjeta>
  );
}

function SelectorComparado({
  dato,
  etiqueta,
  ayuda,
  ninguna,
  estado,
  despachar,
}: {
  dato: DatoComparado;
  etiqueta: string;
  ayuda?: string;
  ninguna: string;
  estado: EstadoRevisar;
  despachar: (accion: Accion) => void;
}) {
  const id = useId();
  const valor = estado.comparacion[dato];
  const usadas = new Set(Object.values(estado.comparacion));
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1.5 block text-sm font-medium">
        {etiqueta}
      </label>
      <select
        id={id}
        value={valor ?? ""}
        aria-describedby={ayuda ? `${id}-ayuda` : undefined}
        onChange={(evento) =>
          despachar({ tipo: "comparar", dato, valor: evento.target.value || null })
        }
        className={SELECTOR}
      >
        <option value="">{ninguna}</option>
        {estado.columnas
          .filter(({ nombre }) => nombre === valor || !usadas.has(nombre))
          .map(({ nombre }) => (
            <option key={nombre} value={nombre}>
              {nombre}
            </option>
          ))}
      </select>
      {ayuda && (
        <p id={`${id}-ayuda`} className="pie mt-1">
          {ayuda}
        </p>
      )}
      <MarcaColumna
        columna={buscarCampo(estado.configuracion, `comparacion.${dato}`)}
        enUso={estado.configuracion}
        valor={valor}
        onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
      />
    </div>
  );
}
