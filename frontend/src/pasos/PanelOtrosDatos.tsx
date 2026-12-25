import { Plus, X } from "lucide-react";
import { useRef, useState } from "react";

import Boton from "../componentes/Boton";
import { MarcaColumna } from "../componentes/Configuracion";
import ControlSegmentado from "../componentes/ControlSegmentado";
import type {
  Accion,
  ColumnaElegida,
  EstadoAsistente,
  OtroDatoElegido,
} from "../estado/asistente";
import {
  MAX_OTROS_DATOS,
  MAX_UNIDAS,
  columnasLibres,
  esDeFechas,
  nombresDatos,
  reparto,
} from "../servicios/datosCruce";
import type { Importancia, Ranura } from "../tipos/api";

interface Props {
  estado: EstadoAsistente;
  despachar: (accion: Accion) => void;
}

const LADOS: Record<Ranura, string> = { a: "Archivo A", b: "Archivo B" };

const IMPORTANCIAS: { valor: Importancia; etiqueta: string }[] = [
  { valor: "baja", etiqueta: "Baja" },
  { valor: "media", etiqueta: "Media" },
  { valor: "alta", etiqueta: "Alta" },
];

/** Los datos que se comparan además del principal, y cuánto cuenta cada uno. */
export default function PanelOtrosDatos({ estado, despachar }: Props) {
  const { otrosDatos } = estado;
  const anadir = useRef<HTMLButtonElement>(null);
  // Sólo el que se acaba de añadir se lleva el foco, no los que ya había al llegar.
  const [nuevo, setNuevo] = useState<number | null>(null);
  const cambiar = (valor: OtroDatoElegido[]) => despachar({ tipo: "otrosDatos", valor });
  const partes = reparto(otrosDatos.map((dato) => dato.importancia));

  return (
    <div className="rounded-(--radius-tarjeta) bg-superficie p-5">
      <p className="titular">
        Comparar también <span className="font-normal text-tenue">(opcional)</span>
      </p>
      <p className="pie mt-0.5 max-w-2xl">
        Otros datos que pueden venir escritos distinto, como el domicilio. Ayudan a saber cuál de
        dos personas con el mismo nombre es. Si a una fila le falta alguno, se compara con los
        demás.
      </p>

      {otrosDatos.map((dato, posicion) => {
        const numero = posicion + 2;
        const conDato = (cambio: Partial<OtroDatoElegido>) =>
          cambiar(otrosDatos.map((otro) => (otro.id === dato.id ? { ...otro, ...cambio } : otro)));
        const fechas = (["a", "b"] as const).some((ranura) =>
          dato[ranura].some(({ columna }) =>
            esDeFechas(estado.archivos[ranura]?.columnas.find((c) => c.nombre === columna)),
          ),
        );
        return (
          <fieldset key={dato.id} className="desplegar mt-4 min-w-0 border-t border-borde pt-4">
            <legend className="sr-only">Dato {numero}</legend>
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[0.8125rem] font-medium text-tenue">Importancia</span>
                <ControlSegmentado
                  etiqueta={`Importancia del dato ${numero}`}
                  opciones={IMPORTANCIAS}
                  valor={dato.importancia}
                  onCambio={(importancia) => conDato({ importancia })}
                />
              </div>
              <Boton
                tono="sutil"
                icono={<X size={15} aria-hidden />}
                aria-label={`Quitar el dato ${numero}`}
                onClick={() => {
                  cambiar(otrosDatos.filter((otro) => otro.id !== dato.id));
                  anadir.current?.focus();
                }}
              >
                Quitar
              </Boton>
            </div>
            <div className="mt-3 grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
              {(["a", "b"] as const).map((ranura) => (
                <div key={ranura} className="min-w-0">
                  <SelectorColumna
                    estado={estado}
                    despachar={despachar}
                    ranura={ranura}
                    elegida={dato[ranura][0]}
                    nombre={`Dato ${numero}, del ${LADOS[ranura]}`}
                    enfocar={ranura === "a" && nuevo === dato.id}
                    onCambio={(elegida) =>
                      conDato({ [ranura]: [elegida, ...dato[ranura].slice(1)] })
                    }
                  />
                  <ColumnasUnidas
                    estado={estado}
                    despachar={despachar}
                    ranura={ranura}
                    unidas={dato[ranura].slice(1)}
                    a={`al dato ${numero} del ${LADOS[ranura]}`}
                    onCambio={(unidas) => conDato({ [ranura]: [dato[ranura][0], ...unidas] })}
                  />
                </div>
              ))}
            </div>
            {fechas && (
              <p className="mt-3 text-sm text-alerta">
                Dos fechas distintas se escriben casi igual. Para fechas y claves use la columna
                exacta.
              </p>
            )}
          </fieldset>
        );
      })}

      {otrosDatos.length > 0 && (
        <p role="status" className="mt-4 text-sm font-medium break-words">
          {nombresDatos(estado)
            .map((nombre, indice) => `${nombre || "Sin elegir"} ${partes[indice]} %`)
            .join(" · ")}
        </p>
      )}

      {/* No se desactiva al llegar al tope: perdería el foco. */}
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <Boton
          ref={anadir}
          tono="secundario"
          icono={<Plus size={15} aria-hidden />}
          aria-disabled={otrosDatos.length >= MAX_OTROS_DATOS}
          onClick={() => {
            if (otrosDatos.length >= MAX_OTROS_DATOS) return;
            const id = Math.max(0, ...otrosDatos.map((dato) => dato.id)) + 1;
            setNuevo(id);
            cambiar([
              ...otrosDatos,
              { id, a: [{ columna: "" }], b: [{ columna: "" }], importancia: "media" },
            ]);
          }}
        >
          Comparar otro dato
        </Boton>
        {otrosDatos.length >= MAX_OTROS_DATOS && (
          <span className="pie">Son {MAX_OTROS_DATOS} como mucho, además del principal.</span>
        )}
      </div>
    </div>
  );
}

/** Las columnas que se unen a la primera de un dato, para lo que viene en partes. */
export function ColumnasUnidas({
  estado,
  despachar,
  ranura,
  unidas,
  a,
  onCambio,
}: Props & {
  ranura: Ranura;
  unidas: ColumnaElegida[];
  /** A qué se unen: «al dato principal del Archivo A». */
  a: string;
  onCambio: (unidas: ColumnaElegida[]) => void;
}) {
  const anadir = useRef<HTMLButtonElement>(null);
  const [nueva, setNueva] = useState<number | null>(null);
  return (
    <div className="mt-3 flex flex-col gap-3">
      {unidas.map((elegida, indice) => (
        <div key={indice} className="desplegar flex items-start gap-2">
          <div className="min-w-0 flex-1">
            <SelectorColumna
              estado={estado}
              despachar={despachar}
              ranura={ranura}
              elegida={elegida}
              nombre={`Unida ${indice + 1} ${a}`}
              visible="Unida a la anterior"
              enfocar={nueva === indice}
              onCambio={(otra) => onCambio(unidas.map((suya, i) => (i === indice ? otra : suya)))}
            />
          </div>
          <button
            type="button"
            aria-label={`Dejar de unir ${elegida.columna || "esta columna"} ${a}`}
            onClick={() => {
              setNueva(null);
              onCambio(unidas.filter((_, i) => i !== indice));
              anadir.current?.focus();
            }}
            className="pulsable mt-7 shrink-0 rounded-full bg-relleno p-1.5 text-tenue hover:bg-borde"
          >
            <X size={15} aria-hidden />
          </button>
        </div>
      ))}
      <button
        ref={anadir}
        type="button"
        // En el tope se lee el motivo, que es lo que dice el botón.
        aria-label={unidas.length >= MAX_UNIDAS ? undefined : `Unir otra columna ${a}`}
        aria-disabled={unidas.length >= MAX_UNIDAS}
        title="Para lo que viene en partes: apellido paterno, materno y nombres"
        onClick={() => {
          if (unidas.length >= MAX_UNIDAS) return;
          setNueva(unidas.length);
          onCambio([...unidas, { columna: "" }]);
        }}
        className="pulsable inline-flex items-center gap-1 self-start rounded-md px-2 py-1 text-[0.8125rem] font-medium text-acento hover:bg-relleno aria-disabled:cursor-not-allowed aria-disabled:text-tenue"
      >
        <Plus size={14} aria-hidden />
        {unidas.length >= MAX_UNIDAS ? "Son 4 columnas como mucho" : "Unir otra columna"}
      </button>
    </div>
  );
}

function SelectorColumna({
  estado,
  despachar,
  ranura,
  elegida,
  nombre,
  visible = nombre,
  enfocar,
  onCambio,
}: Props & {
  ranura: Ranura;
  elegida: ColumnaElegida;
  nombre: string;
  /** Lo que se lee en pantalla, si no hace falta decirlo entero. */
  visible?: string;
  enfocar: boolean;
  onCambio: (elegida: ColumnaElegida) => void;
}) {
  const columna = estado.archivos[ranura]?.columnas.find((c) => c.nombre === elegida.columna);
  const deConfiguracion = estado.configuracion?.columnas.find(
    (c) => elegida.clave === `${c.campo}:${c.indice}`,
  );
  return (
    <>
      <label className="block">
        <span aria-hidden className="text-[0.8125rem] font-medium text-tenue">
          {visible}
        </span>
        <select
          aria-label={nombre}
          autoFocus={enfocar}
          value={elegida.columna}
          onChange={(evento) => onCambio({ ...elegida, columna: evento.target.value })}
          className="mt-1.5 w-full rounded-(--radius-control) border border-borde bg-elevada px-3 py-2.5 text-sm font-medium"
        >
          <option value="">Seleccione una columna…</option>
          {columnasLibres(estado, ranura, elegida.columna).map((libre) => (
            <option key={libre.nombre} value={libre.nombre}>
              {libre.nombre}
            </option>
          ))}
        </select>
      </label>
      <MarcaColumna
        columna={deConfiguracion}
        enUso={estado.configuracion}
        valor={elegida.columna}
        onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
      />
      {columna && (
        <p className="pie mt-1.5 line-clamp-2 break-words">
          {columna.ejemplos.length > 0
            ? `Ejemplos: ${columna.ejemplos.slice(0, 3).join(" · ")}`
            : "Esta columna no tiene ningún valor: no se podría comparar."}
        </p>
      )}
    </>
  );
}
