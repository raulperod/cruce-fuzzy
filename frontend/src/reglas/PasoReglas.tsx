import { Check, Loader2, RotateCw, X } from "lucide-react";
import { useEffect } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import { CargarConfiguracion } from "../componentes/Configuracion";
import EditorReglas from "../componentes/EditorReglas";
import Etiqueta from "../componentes/Etiqueta";
import {
  CAMPOS_REGLAS,
  type Accion,
  type EstadoReglas,
  firmaReglas,
  revisionVigente,
} from "../estado/reglas";
import { ErrorApi, apiReglas } from "../servicios/api";
import { claveCampo, porConfirmar } from "../servicios/configuracion";
import type { Regla } from "../tipos/reglas";

interface Props {
  estado: EstadoReglas;
  despachar: (accion: Accion) => void;
  /** Ya pregunta antes de tirar las reglas escritas. */
  onCargarConfiguracion: (archivo: File) => void;
  leyendoConfiguracion: boolean;
}

/** Un error del servidor sobre las reglas mismas (una columna que no existe,
 *  una regla que no vale). Cualquier otra falla es pasajera y se reintenta. */
function esErrorDeReglas(error: unknown): error is ErrorApi {
  return error instanceof ErrorApi && (error.estado === 400 || error.estado === 422);
}

/** Lo que se espera tras la última edición antes de revisar las reglas. */
const ESPERA_REVISION_MS = 600;

export default function PasoReglas({
  estado,
  despachar,
  onCargarConfiguracion,
  leyendoConfiguracion,
}: Props) {
  const { sesion, columnas, reglas, columnasCaptura } = estado;
  const firma = firmaReglas(estado);
  const vigente = revisionVigente(estado);

  // Se revisan solas las reglas, un momento después del último cambio: el
  // servidor dice enseguida qué columna falla y qué se sustituirá. Nunca lleva
  // la contraseña (revisar no la necesita).
  useEffect(() => {
    if (
      !sesion ||
      reglas.length === 0 ||
      vigente ||
      estado.revisionDe === firma ||
      estado.falloRevision
    ) {
      return;
    }
    let activa = true;
    const reloj = window.setTimeout(() => {
      apiReglas
        .revisar(sesion, { reglas, columnas_captura: columnasCaptura, proteger: false })
        .then((respuesta) => {
          if (activa) despachar({ tipo: "revision", firma, valor: respuesta, error: null });
        })
        .catch((error) => {
          if (!activa) return;
          if (esErrorDeReglas(error)) {
            despachar({ tipo: "revision", firma, valor: null, error: error.message });
            return;
          }
          // Una falla de red, del servidor o de la entrada: no se da por revisado.
          despachar({
            tipo: "falloRevision",
            firma,
            mensaje:
              error instanceof ErrorApi
                ? error.message
                : "No se pudieron revisar las reglas.",
          });
        });
    }, ESPERA_REVISION_MS);
    return () => {
      activa = false;
      window.clearTimeout(reloj);
    };
  }, [sesion, reglas, columnasCaptura, vigente, firma, estado.revisionDe, estado.falloRevision, despachar]);

  if (!estado.archivo || !columnas) {
    return (
      <p className="flex items-center gap-2 text-sm text-tenue">
        <Loader2 size={15} className="animate-spin" />
        Leyendo las columnas del archivo…
      </p>
    );
  }

  const enUso = estado.configuracion;
  const sugeridas = porConfirmar(enUso, CAMPOS_REGLAS);
  const revisando =
    reglas.length > 0 && !vigente && !estado.errorRevision && !estado.falloRevision;

  return (
    <div className="flex flex-col gap-5">
      {estado.descartadas.length > 0 && (
        <Alerta
          tono="aviso"
          titulo={
            estado.descartadas.length === 1
              ? "Una regla de la configuración no se aplicó"
              : `${estado.descartadas.length} reglas de la configuración no se aplicaron`
          }
        >
          <ul className={estado.descartadas.length > 1 ? "mt-1 list-disc pl-5" : undefined}>
            {estado.descartadas.map((d, indice) => (
              <li key={indice}>
                La configuración usaba «{d.guardada}»: {d.motivo}.
              </li>
            ))}
          </ul>
        </Alerta>
      )}

      {sugeridas.length > 0 && (
        <Alerta tono="aviso" titulo="Compruebe estas columnas">
          <p>
            La configuración se aplicó a columnas con un nombre parecido. Confirme que son las
            mismas o quite sus reglas.
          </p>
          <ul className="mt-2 flex flex-col gap-2">
            {sugeridas.map((columna) => {
              const clave = claveCampo(columna.campo, columna.indice);
              return (
                <li key={clave} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <Etiqueta tono="alerta" titulo="Elegida por parecido: compruebe que es la correcta">
                    Sugerida ({columna.parecido})
                  </Etiqueta>
                  <span>
                    «{columna.guardada}» → «{columna.columna}»
                  </span>
                  <button
                    type="button"
                    onClick={() => despachar({ tipo: "confirmarSugerencia", clave })}
                    className="pulsable inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
                  >
                    <Check size={13} aria-hidden />
                    Confirmar
                  </button>
                  <button
                    type="button"
                    onClick={() => despachar({ tipo: "descartarSugerencia", clave })}
                    className="pulsable inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[0.8125rem] font-medium text-fallo hover:bg-relleno"
                  >
                    <X size={13} aria-hidden />
                    Quitar sus reglas
                  </button>
                </li>
              );
            })}
          </ul>
        </Alerta>
      )}

      <EditorReglas
        columnas={columnas}
        reglas={reglas}
        columnasCaptura={columnasCaptura}
        onCambiar={(nuevas: Regla[], captura: string[]) =>
          despachar({ tipo: "reglas", reglas: nuevas, columnasCaptura: captura })
        }
        avisos={vigente ? estado.revision?.avisos : undefined}
        error={estado.errorRevision ?? undefined}
      />

      {estado.falloRevision && (
        <Alerta tono="aviso" titulo="No se pudieron revisar las reglas">
          <p>{estado.falloRevision} Sus reglas no se perdieron.</p>
          <div className="mt-2">
            <Boton
              tono="secundario"
              icono={<RotateCw size={14} aria-hidden />}
              onClick={() => despachar({ tipo: "falloRevision", firma, mensaje: null })}
            >
              Volver a intentarlo
            </Boton>
          </div>
        </Alerta>
      )}

      {revisando && (
        <p role="status" className="flex items-center gap-2 text-sm text-tenue">
          <Loader2 size={15} className="animate-spin" />
          Revisando las reglas…
        </p>
      )}

      {!enUso && <CargarConfiguracion onArchivo={onCargarConfiguracion} cargando={leyendoConfiguracion} />}
    </div>
  );
}
