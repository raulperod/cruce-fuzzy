import { Download, RotateCw } from "lucide-react";
import { useState } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import { GuardarConfiguracion } from "../componentes/Configuracion";
import EsperaGeneracion from "../componentes/EsperaGeneracion";
import Interruptor from "../componentes/Interruptor";
import { AccionPrincipal, PistaAccion } from "../componentes/Pantalla";
import Tarjeta from "../componentes/Tarjeta";
import { useGeneracion } from "../componentes/useGeneracion";
import { useAvisarEnMarcha } from "../componentes/useSondeo";
import Campo, { CLASE_CAMPO } from "../componentes/Campo";
import {
  type Accion,
  type EstadoReglas,
  construirConfiguracion,
  revisionVigente,
} from "../estado/reglas";
import { describirColumnas } from "./describirReglas";
import { apiReglas } from "../servicios/api";
import { plural } from "../servicios/formato";

interface Props {
  estado: EstadoReglas;
  despachar: (accion: Accion) => void;
  /** Avisa de si se está preparando la descarga, para que el asistente
   *  bloquee la barra de pasos mientras tanto (salir la dejaría huérfana). */
  onEnMarcha?: (enMarcha: boolean) => void;
}

/** El mismo límite que `OpcionesReglas.contrasena` del servidor. */
export const MAX_CONTRASENA = 255;

/** Por qué todavía no vale la contraseña, o `null` si vale. Se llama sólo con
 *  la protección activada. */
export function problemaContrasena(contrasena: string, repeticion: string): string | null {
  if (contrasena.length === 0) return "Escriba la contraseña de la hoja.";
  if (contrasena.length > MAX_CONTRASENA) {
    return `La contraseña admite como máximo ${MAX_CONTRASENA} caracteres.`;
  }
  if (repeticion.length === 0) return "Escriba la contraseña otra vez para confirmarla.";
  if (contrasena !== repeticion) return "Las dos contraseñas no coinciden.";
  return null;
}

export default function PasoResultadoReglas({ estado, despachar, onEnMarcha }: Props) {
  // La contraseña vive SÓLO aquí: ni en el reductor, ni en `sessionStorage`, ni
  // en la configuración guardada. Al cambiar de paso este componente se
  // desmonta y se pierde, y al recargar la pestaña tampoco vuelve.
  const [contrasena, setContrasena] = useState("");
  const [repeticion, setRepeticion] = useState("");

  const generacion = useGeneracion<"descarga">({
    consultar: apiReglas.progresoGenerar,
    recoger: apiReglas.resultadoGenerar,
    alDescargar: () => despachar({ tipo: "descargado" }),
    alFallar: (mensaje) => despachar({ tipo: "error", valor: mensaje }),
    mensajeFallo: "No se pudo generar el archivo con las reglas.",
    sinContacto: "Se perdió el contacto con la preparación del archivo.",
  });
  const generando = generacion.enMarcha;
  useAvisarEnMarcha(generando, onEnMarcha);

  const revision = revisionVigente(estado) ? estado.revision : null;
  const dependencias = estado.reglas.filter((regla) => regla.clase === "dependencia").length;

  const problema = estado.proteger ? problemaContrasena(contrasena, repeticion) : null;
  // Se explica la falla cuando ya se escribió algo: antes sería un reproche.
  const mostrarProblema = problema !== null && (contrasena.length > 0 || repeticion.length > 0);

  function cambiarProteger(activo: boolean) {
    if (!activo) {
      setContrasena("");
      setRepeticion("");
    }
    despachar({ tipo: "proteger", valor: activo });
  }

  function descargar() {
    if (!revision || problema !== null) return;
    despachar({ tipo: "error", valor: null });
    const proteger = estado.proteger;
    // La contraseña sale sólo en esta petición; se borra de los campos en
    // cuanto el servidor la aceptó, para que no se quede en pantalla.
    void generacion.generar("descarga", estado.sesion!, async (sesion) => {
      const respuesta = await apiReglas.generar(sesion, {
        reglas: estado.reglas,
        columnas_captura: estado.columnasCaptura,
        proteger,
        contrasena: proteger ? contrasena : null,
      });
      setContrasena("");
      setRepeticion("");
      return respuesta;
    });
  }

  return (
    <div className="flex flex-col gap-5">
      {revision ? (
        <Alerta
          tono="info"
          titulo={[
            plural(revision.columnas_con_reglas, "columna con reglas", "columnas con reglas"),
            dependencias > 0 && plural(dependencias, "dependencia", "dependencias"),
          ]
            .filter(Boolean)
            .join(", ")}
        >
          {revision.sustituidas > 0
            ? `${plural(revision.sustituidas, "validación del original se sustituye", "validaciones del original se sustituyen")} por las nuevas. `
            : ""}
          El archivo que subió no se toca: se descarga una copia con las reglas
          {estado.saleSinFormato ? ", como .xlsx con sólo los datos." : " y todo lo demás igual."}
        </Alerta>
      ) : (
        <Alerta tono="aviso">
          Falta revisar las reglas: vuelva al paso anterior y compruebe que no hay errores.
        </Alerta>
      )}

      {revision && revision.avisos.length > 0 && (
        <Alerta tono="aviso" titulo="Antes de descargar">
          <ul className="list-disc space-y-1 pl-4">
            {revision.avisos.map((aviso, indice) => (
              <li key={indice}>{aviso}</li>
            ))}
          </ul>
        </Alerta>
      )}

      {revision && (
        <Tarjeta titulo="Qué reglas se ponen">
          <ul className="-my-2 divide-y divide-borde text-sm">
            {describirColumnas(estado.columnas ?? [], estado.reglas, estado.columnasCaptura).map(
              ({ columna, lleva }) => (
                <li key={columna} className="py-2 [overflow-wrap:anywhere]">
                  <span className="font-medium">{columna}:</span> {lleva.join("; ")}
                </li>
              ),
            )}
          </ul>
        </Tarjeta>
      )}

      <Tarjeta titulo="Proteger la hoja">
        <Interruptor
          etiqueta="Proteger la hoja con una contraseña"
          ayuda="Sólo se podrán escribir las columnas con reglas y las de captura; el resto queda bloqueado."
          activo={estado.proteger}
          disabled={generando}
          onCambio={cambiarProteger}
        />
        {estado.proteger && (
          <div className="mt-2 flex flex-col gap-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <Campo etiqueta="Contraseña">
                <input
                  type="password"
                  autoComplete="new-password"
                  value={contrasena}
                  disabled={generando}
                  onChange={(evento) => setContrasena(evento.target.value)}
                  className={`${CLASE_CAMPO} w-full`}
                />
              </Campo>
              <Campo etiqueta="Escríbala otra vez">
                <input
                  type="password"
                  autoComplete="new-password"
                  value={repeticion}
                  disabled={generando}
                  onChange={(evento) => setRepeticion(evento.target.value)}
                  className={`${CLASE_CAMPO} w-full`}
                />
              </Campo>
            </div>
            {mostrarProblema && (
              <p role="alert" className="text-sm text-fallo">
                {problema}
              </p>
            )}
            <p className="pie">
              La contraseña sólo evita cambios por descuido; los datos se pueden leer. Anótela: aquí
              no se guarda.
            </p>
          </div>
        )}
      </Tarjeta>

      {estado.descargado && (
        <p className="pie text-center text-balance">
          Ya lo descargó. El archivo se borró del servidor al entregarlo: si lo necesita otra
          vez, vuelva a generarlo.
        </p>
      )}

      {revision && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-tarjeta bg-superficie p-5">
          <p className="pie mr-auto">¿Pondrá las mismas reglas en otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido="Reglas de captura"
            construir={(nombre) => construirConfiguracion(estado, nombre)}
          />
        </div>
      )}

      <EsperaGeneracion generacion={generacion} />

      <AccionPrincipal>
        {/* Si ya se escribió algo, el motivo se ve junto a los campos. */}
        {problema !== null && !mostrarProblema && <PistaAccion>{problema}</PistaAccion>}
        <Boton
          onClick={descargar}
          cargando={generando}
          disabled={!revision || problema !== null}
          icono={estado.descargado ? <RotateCw size={15} /> : <Download size={15} />}
        >
          {estado.descargado ? "Descargar de nuevo" : "Descargar el archivo con reglas"}
        </Boton>
      </AccionPrincipal>
    </div>
  );
}
