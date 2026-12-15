import { ArrowLeftRight, Loader2 } from "lucide-react";
import { useEffect, useState } from "react";

import Alerta from "../componentes/Alerta";
import type { Accion, EstadoAsistente } from "../estado/asistente";
import { ErrorApi, api } from "../servicios/api";
import { numero } from "../servicios/formato";
import type { PerfilColumna, Ranura } from "../tipos/api";
import { MarcaColumna } from "../componentes/Configuracion";
import { buscarCampo } from "../servicios/configuracion";

interface Props {
  estado: EstadoAsistente;
  despachar: (accion: Accion) => void;
}

const ETIQUETAS: Record<Ranura, string> = { a: "Archivo A", b: "Archivo B" };

/** Palabras de un nombre de columna, sin acentos ni signos: «NOMBRE COMPLETO»
 *  y «Nombre» comparten «nombre». */
function palabras(nombre: string): Set<string> {
  return new Set(
    nombre
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .filter((palabra) => palabra.length > 2),
  );
}

/** La pareja de columnas de texto cuyos nombres más se parecen, si alguna
 *  comparte al menos una palabra. Es sólo una propuesta: se ve y se cambia. */
function proponerPareja(estado: EstadoAsistente): [string, string] | null {
  const deTexto = (ranura: Ranura) =>
    (estado.archivos[ranura]?.columnas ?? []).filter((columna) => columna.tipo === "String");
  let mejor: [string, string] | null = null;
  let mejorPuntuacion = 0;
  for (const a of deTexto("a")) {
    const palabrasA = palabras(a.nombre);
    for (const b of deTexto("b")) {
      const palabrasB = palabras(b.nombre);
      const comunes = [...palabrasA].filter((palabra) => palabrasB.has(palabra)).length;
      const puntuacion = comunes / Math.max(palabrasA.size, palabrasB.size, 1);
      if (puntuacion > mejorPuntuacion) {
        mejorPuntuacion = puntuacion;
        mejor = [a.nombre, b.nombre];
      }
    }
  }
  return mejor;
}

export default function Paso2Columnas({ estado, despachar }: Props) {
  // Al llegar sin nada elegido se propone la pareja más probable (por ejemplo
  // NOMBRE ↔ NOMBRE COMPLETO) y se dice que es una propuesta.
  // Con una configuración en uso no se propone nada por cuenta propia: lo que
  // falte lo dice su aviso («no está en este archivo») y lo elige la persona.
  const [propuesta] = useState(() =>
    estado.configuracion || estado.columnas.a || estado.columnas.b
      ? null
      : proponerPareja(estado),
  );
  useEffect(() => {
    if (!propuesta) return;
    despachar({ tipo: "columna", ranura: "a", valor: propuesta[0] });
    despachar({ tipo: "columna", ranura: "b", valor: propuesta[1] });
  }, [propuesta, despachar]);

  return (
    <div className="flex flex-col gap-5">
      <Alerta tono="info">
        {propuesta
          ? `Se propone comparar «${propuesta[0]}» con «${propuesta[1]}» porque sus nombres se parecen. Revise los ejemplos y cámbielas si no son las que quiere.`
          : "Se compararán los valores de estas dos columnas. Revise los ejemplos para confirmar que eligió las correctas."}
      </Alerta>

      <div className="grid items-start gap-5 lg:grid-cols-[1fr_auto_1fr]">
        <PanelColumna ranura="a" estado={estado} despachar={despachar} />
        <div className="hidden self-center text-tenue lg:block">
          <ArrowLeftRight size={16} />
        </div>
        <PanelColumna ranura="b" estado={estado} despachar={despachar} />
      </div>
    </div>
  );
}

function PanelColumna({
  ranura,
  estado,
  despachar,
}: Props & { ranura: Ranura }) {
  const archivo = estado.archivos[ranura];
  const seleccionada = estado.columnas[ranura];
  const [perfil, setPerfil] = useState<PerfilColumna | null>(null);
  const [cargando, setCargando] = useState(false);

  useEffect(() => {
    if (!estado.sesion || !seleccionada) {
      setPerfil(null);
      return;
    }
    let vigente = true;
    setCargando(true);
    api
      .perfilColumna(estado.sesion, ranura, seleccionada)
      .then((datos) => {
        if (vigente) setPerfil(datos);
      })
      .catch((error) => {
        if (vigente) {
          despachar({
            tipo: "error",
            valor:
              error instanceof ErrorApi ? error.message : "No se pudo analizar la columna.",
          });
        }
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [estado.sesion, ranura, seleccionada, despachar]);

  if (!archivo) return null;

  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie p-5">
      <p className="text-[0.8125rem] font-medium text-tenue">
        {ETIQUETAS[ranura]}
      </p>
      <p className="titular mt-0.5 truncate" title={archivo.nombre_mostrado}>
        {archivo.nombre_mostrado}
      </p>

      <label className="mt-4 block">
        <span className="text-[0.8125rem] font-medium text-tenue">Columna a comparar</span>
        <select
          value={seleccionada ?? ""}
          onChange={(evento) =>
            despachar({ tipo: "columna", ranura, valor: evento.target.value || null })
          }
          className="mt-1.5 w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2.5 text-sm font-medium"
        >
          <option value="">Seleccione una columna…</option>
          {archivo.columnas.map((columna) => (
            <option key={columna.nombre} value={columna.nombre}>
              {columna.nombre}
            </option>
          ))}
        </select>
        <MarcaColumna
          columna={buscarCampo(estado.configuracion, `columna_${ranura}`)}
          enUso={estado.configuracion}
          valor={seleccionada}
          onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
        />
      </label>

      <div className="mt-4 min-h-[8.5rem]">
        {cargando && (
          <p className="flex items-center gap-2 text-sm text-tenue">
            <Loader2 size={15} className="animate-spin" />
            Analizando la columna…
          </p>
        )}

        {!cargando && !seleccionada && (
          <p className="text-sm text-tenue">
            Al elegir una columna se mostrarán aquí sus valores de ejemplo.
          </p>
        )}

        {!cargando && perfil && (
          <>
            <dl className="grid grid-cols-3 gap-3 rounded-xl bg-relleno/60 px-4 py-3">
              <Cifra etiqueta="Con dato" valor={numero(perfil.no_nulos)} />
              <Cifra etiqueta="Distintos" valor={numero(perfil.unicos)} />
              <Cifra
                etiqueta="Vacíos"
                valor={numero(perfil.vacios)}
                alerta={perfil.vacios > 0}
              />
            </dl>

            <p className="pie mt-4 font-medium">Ejemplos</p>
            <ul className="mt-1.5 flex flex-wrap gap-1.5">
              {perfil.ejemplos.slice(0, 6).map((ejemplo, indice) => (
                <li
                  key={`${ejemplo}-${indice}`}
                  className="max-w-full truncate rounded-md bg-relleno px-2 py-1 text-xs text-tinta"
                  title={ejemplo}
                >
                  {ejemplo}
                </li>
              ))}
            </ul>

            {perfil.no_nulos === 0 && (
              <p className="mt-3 text-sm text-fallo">
                Esta columna no tiene ningún valor: no se podrá cruzar.
              </p>
            )}
          </>
        )}
      </div>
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
      <dd
        className={`cifra text-xl font-semibold ${alerta ? "text-alerta" : "text-tinta"}`}
      >
        {valor}
      </dd>
    </div>
  );
}
