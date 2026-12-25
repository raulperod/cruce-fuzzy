import { ArrowLeft, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import Etiqueta from "../componentes/Etiqueta";
import Tarjeta from "../componentes/Tarjeta";
import { ErrorApi, apiEstado } from "../servicios/api";
import { bytes, momentoLegible, plural, tiempoLargo } from "../servicios/formato";
import { MOTIVOS, textoTrabajo, type FiltrosActividad } from "../tipos/actividad";
import type { EspacioServidor, EstadoServidor } from "../tipos/estado";

interface Props {
  onVolver: () => void;
  /** Un 403 «sólo para administradores»: otra persona le quitó el papel. */
  onPapelPerdido: () => void;
  onVerActividad: (filtros: Partial<FiltrosActividad>) => void;
  /** Cada estado que llega, para la marca del menú. */
  onEstado: (estado: EstadoServidor) => void;
}

const CADA_MS = 10_000;
// Cada consulta renueva la entrada: sin este tope, una pantalla olvidada la mantendría
// abierta para siempre.
const SIN_USO_MS = 10 * 60_000;

const HORA = new Intl.DateTimeFormat("es-MX", {
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

/** Cómo está el servidor: el equipo, las copias, los trabajos y las fallas. Sólo para
 *  administradores (el servidor lo vuelve a comprobar en cada petición). */
export default function PantallaEstado({
  onVolver,
  onPapelPerdido,
  onVerActividad,
  onEstado,
}: Props) {
  const encabezado = useRef<HTMLHeadingElement>(null);
  const [estado, setEstado] = useState<EstadoServidor | null>(null);
  const [momento, setMomento] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);
  const [pausada, setPausada] = useState(false);
  const pidiendo = useRef(false);
  const abierta = useRef(false);
  const ultimoUso = useRef(Date.now());
  const avisar = useRef({ onPapelPerdido, onEstado });
  useEffect(() => {
    avisar.current = { onPapelPerdido, onEstado };
  });

  const consultar = useCallback(async () => {
    if (pidiendo.current) return;
    pidiendo.current = true;
    try {
      const nuevo = await apiEstado.leer();
      if (!abierta.current) return;
      setEstado(nuevo);
      setMomento(new Date());
      setError(null);
      // Aquí y no al primer uso: quitar el texto mientras se aprieta mueve «Actualizar»
      // de debajo del dedo, y el clic se pierde.
      setPausada(Date.now() - ultimoUso.current >= SIN_USO_MS);
      avisar.current.onEstado(nuevo);
    } catch (fallo) {
      // Al salir de la pantalla: cerraría la que se abrió después.
      if (!abierta.current) return;
      if (fallo instanceof ErrorApi && fallo.codigo === "ACCESO_DENEGADO") {
        avisar.current.onPapelPerdido();
      } else if (fallo instanceof ErrorApi) {
        setError(fallo.message);
      } else {
        console.error(fallo);
        setError("Algo falló en esta pantalla. Recargue la página.");
      }
    } finally {
      pidiendo.current = false;
    }
  }, []);

  useEffect(() => {
    abierta.current = true;
    encabezado.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
    void consultar();
    const usar = () => {
      ultimoUso.current = Date.now();
    };
    const reloj = setInterval(() => {
      if (Date.now() - ultimoUso.current >= SIN_USO_MS) setPausada(true);
      else if (document.visibilityState === "visible") void consultar();
    }, CADA_MS);
    const usos = ["pointerdown", "pointermove", "keydown", "wheel"] as const;
    for (const uso of usos) window.addEventListener(uso, usar, { passive: true });
    return () => {
      abierta.current = false;
      clearInterval(reloj);
      for (const uso of usos) window.removeEventListener(uso, usar);
    };
  }, [consultar]);

  return (
    <div>
      <header className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h2 ref={encabezado} tabIndex={-1} className="titulo-grande revelar outline-none">
            Estado del servidor
          </h2>
          <p className="mt-1.5 max-w-2xl text-[0.9375rem] leading-relaxed text-tenue">
            Cómo está el equipo donde corre la aplicación y qué está haciendo. Sólo informa: desde
            aquí no se cambia nada.
          </p>
        </div>
        <Boton tono="secundario" onClick={onVolver} icono={<ArrowLeft size={15} />}>
          Volver
        </Boton>
      </header>

      <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="pie">
          {momento ? `Actualizado a las ${HORA.format(momento)}` : "Cargando…"}
          {pausada && " · Dejó de actualizarse sola porque nadie usaba esta pantalla."}
        </p>
        <Boton
          tono="sutil"
          cargando={cargando}
          onClick={() => {
            setCargando(true);
            void consultar().finally(() => setCargando(false));
          }}
          icono={<RefreshCw size={14} />}
        >
          Actualizar
        </Boton>
      </div>

      {error && (
        <div className="desplegar mb-5">
          <Alerta tono="error" titulo="No se pudo leer el estado del servidor">
            {error}
            {estado && " Lo de abajo es lo último que se supo."}
          </Alerta>
        </div>
      )}

      {estado && (
        <div className="flex flex-col gap-5">
          {estado.avisos.length === 0 ? (
            <Alerta tono="exito" titulo="Todo en orden">
              No hay nada que atender.
            </Alerta>
          ) : (
            estado.avisos.map((aviso) => (
              <Alerta key={aviso.codigo} tono="aviso" titulo={aviso.titulo}>
                {aviso.que_hacer}
              </Alerta>
            ))
          )}
          <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
            <Equipo equipo={estado.equipo} />
            <Tarjeta titulo="Copias de la base de usuarios">
              <Datos>
                <Dato nombre="Última copia diaria">
                  {estado.copias.ultima
                    ? momentoLegible(estado.copias.ultima)
                    : estado.copias.cuantas === 0
                      ? "Ninguna"
                      : "Su fecha está en el futuro"}
                </Dato>
                <Dato nombre="Copias diarias guardadas">
                  {estado.copias.cuantas === 0
                    ? "Ninguna"
                    : `${estado.copias.cuantas} (${bytes(estado.copias.ocupan)})`}
                </Dato>
              </Datos>
            </Tarjeta>
          </div>
          <Trabajos estado={estado} />
          <Fallas estado={estado} onVerActividad={onVerActividad} />
        </div>
      )}
    </div>
  );
}

function Datos({ children }: { children: ReactNode }) {
  return <dl className="flex flex-col divide-y divide-borde text-sm">{children}</dl>;
}

function Dato({ nombre, children }: { nombre: string; children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0">
      <dt className="text-tenue">{nombre}</dt>
      <dd className="font-medium tabular-nums">{children}</dd>
    </div>
  );
}

const SIN_DATO = <span className="font-normal text-tenue">No disponible en este equipo</span>;

function espacio(valor: EspacioServidor | null): ReactNode {
  if (!valor) return SIN_DATO;
  const parte = Math.floor((100 * valor.libre) / Math.max(valor.total, 1));
  return `${bytes(valor.libre)} de ${bytes(valor.total)} (${parte} %)`;
}

function Equipo({ equipo }: { equipo: EstadoServidor["equipo"] }) {
  return (
    <Tarjeta titulo="Equipo">
      <Datos>
        <Dato nombre="Disco libre">{espacio(equipo.disco)}</Dato>
        <Dato nombre="Memoria disponible">{espacio(equipo.memoria)}</Dato>
        <Dato nombre="Temperatura del procesador">
          {equipo.temperatura === null ? SIN_DATO : `${equipo.temperatura.toFixed(1)} °C`}
        </Dato>
        <Dato nombre="Encendido desde hace">
          {equipo.segundos_encendido === null ? SIN_DATO : tiempoLargo(equipo.segundos_encendido)}
        </Dato>
        <Dato nombre="Versión instalada">
          {equipo.version ?? <span className="font-normal text-tenue">Sin empaquetar</span>}
        </Dato>
      </Datos>
    </Tarjeta>
  );
}

function Trabajos({ estado: { trabajos, sesiones } }: { estado: EstadoServidor }) {
  return (
    <Tarjeta
      titulo="Trabajos"
      descripcion={
        sesiones === 0
          ? "Nadie tiene una tarea abierta."
          : `${plural(sesiones, "tarea abierta", "tareas abiertas")} en total, con o sin trabajo en marcha.`
      }
    >
      {trabajos.length === 0 ? (
        <p className="pie">No hay ningún trabajo en marcha ni esperando.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-borde text-sm">
          {trabajos.map((trabajo, indice) => (
            <li
              key={indice}
              className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2 first:pt-0 last:pb-0"
            >
              <span className="min-w-0 break-words">
                <span className="font-medium">{trabajo.nombre || "Cuenta borrada"}</span>
                {" · "}
                {textoTrabajo(trabajo.trabajo)}
              </span>
              <span className="flex items-center gap-2 text-tenue tabular-nums">
                {trabajo.en_cola
                  ? `espera desde hace ${tiempoLargo(trabajo.segundos)}`
                  : `${tiempoLargo(trabajo.segundos)} · ${Math.floor(trabajo.porcentaje)} %`}
                <Etiqueta tono={trabajo.en_cola ? "neutro" : "acento"}>
                  {trabajo.en_cola ? "En cola" : "En marcha"}
                </Etiqueta>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Tarjeta>
  );
}

function Fallas({
  estado: { fallas, desde },
  onVerActividad,
}: {
  estado: EstadoServidor;
  onVerActividad: Props["onVerActividad"];
}) {
  return (
    <Tarjeta
      titulo="Trabajos que fallaron"
      descripcion="En los últimos 7 días. Muchas fallas son de los archivos, no del servidor."
      accion={
        fallas.length > 0 && (
          <Boton
            tono="sutil"
            onClick={() => onVerActividad({ tipo: "TRABAJO_TERMINADO", desde })}
          >
            Ver en Actividad
          </Boton>
        )
      }
    >
      {fallas.length === 0 ? (
        <p className="pie">No falló ninguno.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-borde text-sm">
          {fallas.map((falla) => (
            <li
              key={`${falla.trabajo}:${falla.motivo}`}
              className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2 first:pt-0 last:pb-0"
            >
              <span className="min-w-0 break-words">
                <span className="font-medium">{textoTrabajo(falla.trabajo)}</span>
                {": "}
                {MOTIVOS[falla.motivo] ?? (falla.motivo || "sin motivo apuntado")}
              </span>
              <span className="text-tenue tabular-nums">
                {falla.cuantas === 1 ? "1 vez" : `${falla.cuantas} veces`}
                {falla.ultima && `, la última ${momentoLegible(falla.ultima)}`}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Tarjeta>
  );
}
