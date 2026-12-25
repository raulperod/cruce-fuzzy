import { Combine } from "lucide-react";
import { useEffect, useState } from "react";

import Alerta from "../componentes/Alerta";
import AvisoSinRespuesta from "../componentes/AvisoSinRespuesta";
import BarraProgreso from "../componentes/BarraProgreso";
import Boton from "../componentes/Boton";
import Etiqueta from "../componentes/Etiqueta";
import Interruptor from "../componentes/Interruptor";
import { AccionPrincipal } from "../componentes/Pantalla";
import { CABECERA_TABLA, CELDA_TABLA, MARCO_TABLA, TABLA } from "../componentes/tabla";
import Tarjeta from "../componentes/Tarjeta";
import { useSondeo } from "../componentes/useSondeo";
import { Cargando } from "../componentes/estados";
import { type Accion, type EstadoUnir, enMarcha } from "../estado/unir";
import { ErrorApi, apiUnion } from "../servicios/api";
import { plural } from "../servicios/formato";

interface Props {
  estado: EstadoUnir;
  despachar: (accion: Accion) => void;
}

export default function PasoColumnasUnir({ estado, despachar }: Props) {
  const [lanzando, setLanzando] = useState(false);
  const [cancelando, setCancelando] = useState(false);

  // Sondeo del progreso mientras la unión está en marcha.
  const corriendo = enMarcha(estado);
  const sondeo = useSondeo({
    sesion: estado.sesion,
    idTarea: estado.idTarea,
    activo: corriendo,
    consultar: apiUnion.progreso,
    recoger: apiUnion.resumen,
    alProgresar: (progreso) => despachar({ tipo: "progreso", valor: progreso }),
    alCompletar: (resumen) => despachar({ tipo: "resumen", valor: resumen }),
    alCancelar: () => despachar({ tipo: "cancelado" }),
    alFallar: (progreso) =>
      despachar({ tipo: "error", valor: progreso.mensaje_error ?? "La unión terminó con un error." }),
    alPerder: (mensaje) => despachar({ tipo: "tareaPerdida", mensaje }),
    sinContacto: "Se perdió el contacto con la unión.",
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
      const respuesta = await apiUnion.lanzar(estado.sesion!, estado.conOrigen);
      despachar({ tipo: "lanzado", idTarea: respuesta.id_tarea });
    } catch (error) {
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo lanzar la unión.",
      });
    } finally {
      setLanzando(false);
    }
  }

  async function cancelar() {
    setCancelando(true);
    try {
      await apiUnion.cancelar(estado.sesion!, estado.idTarea!);
    } catch (error) {
      setCancelando(false);
      despachar({
        tipo: "error",
        valor: error instanceof ErrorApi ? error.message : "No se pudo cancelar la unión.",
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
          Puede dejar esta pantalla abierta; la unión se está haciendo en el servidor.
        </p>
        <AccionPrincipal>
          <Boton tono="secundario" onClick={cancelar} cargando={cancelando}>
            Cancelar la unión
          </Boton>
        </AccionPrincipal>
      </div>
    );
  }

  const plan = estado.plan;
  if (!plan) {
    return <Cargando>Preparando el plan de columnas…</Cargando>;
  }
  const incompletas = plan.columnas.filter((c) => !c.en_todos).length;

  return (
    <div className="flex flex-col gap-5">
      <Tarjeta
        titulo="Columnas del archivo unido"
        descripcion={
          incompletas
            ? `${plural(plan.columnas.length, "columna", "columnas")}; ${plural(incompletas, "no está", "no están")} en todos los archivos y sus celdas quedarán vacías donde falte.`
            : `${plural(plan.columnas.length, "columna", "columnas")}, en todos los archivos.`
        }
      >
        <div className={MARCO_TABLA}>
          <table className={TABLA}>
            <thead>
              <tr>
                <th scope="col" className={CABECERA_TABLA}>
                  Columna
                </th>
                <th scope="col" className={CABECERA_TABLA}>
                  Dónde está
                </th>
              </tr>
            </thead>
            <tbody>
              {plan.columnas.map((columna) => (
                <tr key={columna.nombre}>
                  <td className={`${CELDA_TABLA} font-medium`}>{columna.nombre}</td>
                  <td className={CELDA_TABLA}>
                    <span className="flex flex-wrap items-center gap-1.5">
                      {columna.en_todos ? (
                        <Etiqueta tono="exito">En todos</Etiqueta>
                      ) : (
                        <Etiqueta tono="alerta">
                          Falta en {plural(columna.faltan_en.length, "archivo", "archivos")}
                        </Etiqueta>
                      )}
                      {columna.convertida_a_texto && (
                        <Etiqueta tono="neutro">Se unirá como texto</Etiqueta>
                      )}
                    </span>
                    {!columna.en_todos && (
                      <span className="pie mt-1 block [overflow-wrap:anywhere]">
                        Falta en: {columna.faltan_en.join(", ")}
                      </span>
                    )}
                    {columna.convertida_a_texto && (
                      <span className="pie mt-1 block [overflow-wrap:anywhere]">
                        Porque {columna.motivo}.
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Tarjeta>

      {plan.chocan.map((choque) => (
        <Alerta key={choque.archivo} tono="aviso">
          En {choque.archivo}, {choque.columnas.join(" y ")} se llaman igual salvo mayúsculas,
          acentos o espacios: se unen como columnas distintas.
        </Alerta>
      ))}

      <div className="rounded-tarjeta bg-superficie px-5">
        <Interruptor
          etiqueta="Agregar la columna ARCHIVO con el nombre de cada archivo"
          ayuda="Así se sabe de qué parte viene cada fila."
          activo={estado.conOrigen}
          onCambio={(valor) => despachar({ tipo: "conOrigen", valor })}
        />
      </div>

      {estado.progreso?.estado === "error" && (
        <Alerta tono="error" titulo="La unión no se completó">
          {estado.progreso.mensaje_error}
        </Alerta>
      )}

      <AccionPrincipal>
        <Boton onClick={lanzar} cargando={lanzando} icono={<Combine size={15} />}>
          Unir los archivos
        </Boton>
      </AccionPrincipal>
    </div>
  );
}
