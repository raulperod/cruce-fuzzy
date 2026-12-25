import { useEffect, useId, useState } from "react";

import { CLASE_CAMPO } from "../componentes/Campo";
import { CifraCompacta, GrupoCifras } from "../componentes/Cifra";
import { MarcaColumna } from "../componentes/Configuracion";
import { Cargando } from "../componentes/estados";
import type { Accion, EstadoDuplicados } from "../estado/duplicados";
import { ErrorApi, api } from "../servicios/api";
import { buscarCampo } from "../servicios/configuracion";
import { numero } from "../servicios/formato";
import type { PerfilColumna } from "../tipos/api";

interface Props {
  estado: EstadoDuplicados;
  despachar: (accion: Accion) => void;
}

export default function PasoColumnas({ estado, despachar }: Props) {
  const archivo = estado.archivo;
  const idComparar = useId();
  const idExacta = useId();
  if (!archivo) return null;

  return (
    <div className="grid items-start gap-5 lg:grid-cols-2">
      <div className="rounded-tarjeta bg-superficie p-5">
        <h3 className="titular">
          <label htmlFor={idComparar}>Columna a comparar</label>
        </h3>
        <p className="pie mt-0.5">Se compara por parecido: por ejemplo, el nombre.</p>
        <select
          id={idComparar}
          value={estado.columna ?? ""}
          onChange={(evento) => despachar({ tipo: "columna", valor: evento.target.value || null })}
          className={`mt-1.5 w-full ${CLASE_CAMPO}`}
        >
          <option value="">Seleccione una columna…</option>
          {archivo.columnas.map((columna) => (
            <option key={columna.nombre} value={columna.nombre}>
              {columna.nombre}
            </option>
          ))}
        </select>
        <MarcaColumna
          columna={buscarCampo(estado.configuracion, "columna")}
          enUso={estado.configuracion}
          valor={estado.columna}
          onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
        />
        <Perfil estado={estado} columna={estado.columna} despachar={despachar} />
      </div>

      <div className="rounded-tarjeta bg-superficie p-5">
        <h3 className="titular">
          <label htmlFor={idExacta}>
            Además, que coincida exacta <span className="font-normal text-tenue">(opcional)</span>
          </label>
        </h3>
        <p className="pie mt-0.5">
          Así no se juntan dos personas distintas con el mismo nombre. Las filas sin dato en esta
          columna (vacías, «S/D», «N/A», «00/00/0000»…) no se comparan.
        </p>
        <select
          id={idExacta}
          value={estado.columnaExacta ?? ""}
          onChange={(evento) =>
            despachar({ tipo: "columnaExacta", valor: evento.target.value || null })
          }
          className={`mt-1.5 w-full ${CLASE_CAMPO}`}
        >
          <option value="">Ninguna</option>
          {archivo.columnas
            .filter((columna) => columna.nombre !== estado.columna)
            .map((columna) => (
              <option key={columna.nombre} value={columna.nombre}>
                {columna.nombre}
              </option>
            ))}
        </select>
        <MarcaColumna
          columna={buscarCampo(estado.configuracion, "columna_exacta")}
          enUso={estado.configuracion}
          valor={estado.columnaExacta}
          onConfirmar={(clave) => despachar({ tipo: "confirmarSugerencia", clave })}
          onSeguirSinElla={() => despachar({ tipo: "columnaExacta", valor: null })}
        />
        {estado.columnaExacta ? (
          <Perfil estado={estado} columna={estado.columnaExacta} despachar={despachar} />
        ) : (
          <p className="pie mt-4">
            Si tiene una columna como la fecha de nacimiento, úsela para no juntar homónimos.
          </p>
        )}
      </div>
    </div>
  );
}

/** Cifras y valores de ejemplo de la columna elegida, para comprobar que es
 *  la que se quería. */
function Perfil({
  estado,
  columna,
  despachar,
}: Props & {
  columna: string | null;
}) {
  const [perfil, setPerfil] = useState<PerfilColumna | null>(null);
  const [cargando, setCargando] = useState(false);

  useEffect(() => {
    if (!estado.sesion || !columna) {
      setPerfil(null);
      return;
    }
    let vigente = true;
    setCargando(true);
    api
      .perfilColumna(estado.sesion, "a", columna)
      .then((datos) => {
        if (vigente) setPerfil(datos);
      })
      .catch((error) => {
        if (vigente) {
          despachar({
            tipo: "error",
            valor: error instanceof ErrorApi ? error.message : "No se pudo analizar la columna.",
          });
        }
      })
      .finally(() => {
        if (vigente) setCargando(false);
      });
    return () => {
      vigente = false;
    };
  }, [estado.sesion, columna, despachar]);

  if (!columna) {
    return (
      <p className="mt-4 text-sm text-tenue">
        Al elegir una columna se mostrarán aquí sus valores de ejemplo.
      </p>
    );
  }
  if (cargando && !perfil) return <Cargando className="mt-4">Analizando la columna…</Cargando>;
  if (!perfil) return null;

  return (
    <div aria-busy={cargando} className={`mt-4 ${cargando ? "recargando" : ""}`}>
      <GrupoCifras>
        <CifraCompacta etiqueta="Con dato" valor={numero(perfil.no_nulos)} />
        <CifraCompacta etiqueta="Distintos" valor={numero(perfil.unicos)} />
        <CifraCompacta
          etiqueta="Vacíos"
          valor={numero(perfil.vacios)}
          tono={perfil.vacios > 0 ? "alerta" : "neutro"}
        />
      </GrupoCifras>
      <p className="pie mt-4 font-medium">Ejemplos</p>
      <ul className="mt-1.5 flex flex-wrap gap-1.5">
        {perfil.ejemplos.slice(0, 6).map((ejemplo, indice) => (
          <li
            key={`${ejemplo}-${indice}`}
            className="max-w-full truncate rounded-control bg-relleno px-2 py-1 text-xs text-tinta"
            title={ejemplo}
          >
            {ejemplo}
          </li>
        ))}
      </ul>
      {perfil.vacios > 0 && (
        <p className="pie mt-3">
          Las filas vacías en esta columna no se comparan: se cuentan aparte, como «sin dato».
        </p>
      )}
    </div>
  );
}
