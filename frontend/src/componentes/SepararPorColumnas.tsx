import { AlertTriangle, ChevronDown, ChevronRight, Folder, Split, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { CAMPO_COLUMNAS_REGLAS, reglasDeConfiguracion } from "../estado/reglas";
import { problemaContrasena } from "../reglas/PasoResultadoReglas";
import { ErrorApi, api, apiConsolidacion } from "../servicios/api";
import { numero } from "../servicios/formato";
import type { InfoColumna, Progreso } from "../tipos/api";
import type { GrupoSalida, RespuestaSeparar } from "../tipos/consolidacion";
import type { OpcionesReglas, Regla } from "../tipos/reglas";
import Alerta from "./Alerta";
import AvisoSinRespuesta from "./AvisoSinRespuesta";
import BarraProgreso from "./BarraProgreso";
import Boton from "./Boton";
import { AccionPrincipal } from "./Pantalla";
import { buscarCampo, claveCampo, hoy, porConfirmar, propuesta } from "../servicios/configuracion";
import type { ConfiguracionEnUso } from "../tipos/configuracion";
import { GuardarConfiguracion, MarcaColumna } from "./Configuracion";
import EditorReglas from "./EditorReglas";
import Interruptor from "./Interruptor";
import { CLASE_CAMPO, Campo } from "./reglas/campos";
import { useAvisarEnMarcha, useSondeo } from "./useSondeo";

// Espejo de MAX_GRUPOS_SEPARAR del servidor: por encima, se rechaza.
const MAX_GRUPOS = 200;

interface Props {
  /** Columnas del archivo cargado como base en la sesión. */
  columnas: InfoColumna[];
  /** Filas del archivo, para avisar de una columna que es casi una clave. */
  filas: number;
  asegurarSesion: () => Promise<string>;
  /** Cómo mostrar una falla; `null` lo borra al volver a intentarlo. */
  onError: (mensaje: string | null) => void;
  /** Cuando separar es lo único que hay que hacer en la pantalla, su botón va
   *  a la barra de acciones del asistente como acción principal. */
  enBarra?: boolean;
  /** Configuración guardada en uso (sólo en el asistente de separar): de ella
   *  salen las columnas iniciales y las marcas de sugerida o ausente. */
  configuracion?: ConfiguracionEnUso | null;
  onConfirmar?: (clave: string) => void;
  /** Ofrecer «Guardar configuración» con las columnas elegidas. */
  guardable?: boolean;
  /** Avisa de si hay una separación en marcha, para que el asistente bloquee
   *  la barra de pasos mientras tanto (salir la dejaría huérfana). */
  onEnMarcha?: (enMarcha: boolean) => void;
  /** Otra tarea del mismo paso está en marcha: no se puede lanzar ésta. */
  bloqueado?: boolean;
}

/** Reparte el archivo base de la sesión en un .xlsx por cada valor de una o
 *  dos columnas, dentro de un .zip. Lo usan el paso 4 de la consolidación (con
 *  la base ya actualizada) y el asistente de sólo separar. El servidor lo hace
 *  como tarea en segundo plano, así que aquí se sondea el progreso. */
export default function SepararPorColumnas({
  columnas,
  filas,
  asegurarSesion,
  onError,
  enBarra = false,
  configuracion = null,
  onConfirmar,
  guardable = false,
  onEnMarcha,
  bloqueado = false,
}: Props) {
  // Lo que propone la configuración se usa sólo como punto de partida: el
  // asistente vuelve a montar el componente cuando cambia.
  const inicial1 = propuesta(buscarCampo(configuracion, "columnas", 0)) ?? "";
  const inicial2 = propuesta(buscarCampo(configuracion, "columnas", 1)) ?? "";
  const [columna1, setColumna1] = useState(inicial1);
  const [mostrarColumna2, setMostrarColumna2] = useState(
    Boolean(buscarCampo(configuracion, "columnas", 1)),
  );
  const [columna2, setColumna2] = useState(inicial2);
  const sugeridasReglas = porConfirmar(configuracion, [CAMPO_COLUMNAS_REGLAS]);
  const sinConfirmar = porConfirmar(configuracion, ["columnas", CAMPO_COLUMNAS_REGLAS]).length;

  // Reglas de captura para cada archivo (opcionales). Lo que propone la
  // configuración guardada es sólo el punto de partida, como las columnas.
  const guardadaReglas = configuracion?.archivo.separar?.reglas;
  const deConfiguracion = useMemo(
    () =>
      guardadaReglas && configuracion
        ? reglasDeConfiguracion(
            guardadaReglas,
            configuracion.columnas,
            columnas.map((c) => c.nombre),
          )
        : null,
    // Se calcula una vez: el asistente rehace el componente si la resolución cambia.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  const [reglas, setReglas] = useState<Regla[]>(deConfiguracion?.reglas ?? []);
  const [columnasCaptura, setColumnasCaptura] = useState<string[]>(
    deConfiguracion?.columnasCaptura ?? [],
  );
  const [seccionAbierta, setSeccionAbierta] = useState(
    Boolean(
      deConfiguracion &&
        (deConfiguracion.reglas.length > 0 || deConfiguracion.columnasCaptura.length > 0),
    ),
  );
  const [proteger, setProteger] = useState(Boolean(guardadaReglas?.proteger));
  // La contraseña vive SÓLO aquí: ni en el estado del asistente, ni en
  // `sessionStorage`, ni en la configuración guardada. Se borra al lanzar.
  const [contrasena, setContrasena] = useState("");
  const [repeticion, setRepeticion] = useState("");
  const [errorReglas, setErrorReglas] = useState<string | undefined>(undefined);
  // Sin ninguna regla no se mandan las opciones (el servidor exige al menos una):
  // las columnas de captura y la protección sólo cuentan junto a una regla.
  const hayReglas = reglas.length > 0;
  const protegiendo = hayReglas && proteger;
  const problema = protegiendo ? problemaContrasena(contrasena, repeticion) : null;
  const mostrarProblema = problema !== null && (contrasena.length > 0 || repeticion.length > 0);
  const [sesion, setSesion] = useState<string | null>(null);
  const [idTarea, setIdTarea] = useState<string | null>(null);
  const [progreso, setProgreso] = useState<Progreso | null>(null);
  const [resultado, setResultado] = useState<RespuestaSeparar | null>(null);
  const [previa, setPrevia] = useState<GrupoSalida[] | null>(null);
  const separando = Boolean(idTarea) && !resultado && progreso?.estado !== "error";

  // Se avisa antes de dar clic, no después: una columna con casi un valor por
  // fila (un folio) daría cientos de archivos de una fila, y una con un solo
  // valor, un único archivo igual al original.
  const unicos = (nombre: string) => columnas.find((c) => c.nombre === nombre)?.unicos ?? 0;
  const valores1 = columna1 ? unicos(columna1) : 0;
  const estimados = mostrarColumna2 && columna2 ? valores1 * unicos(columna2) : valores1;
  let bloqueo: string | null = null;
  let aviso: string | null = null;
  const vacia1 = columnas.find((c) => c.nombre === columna1)?.no_nulos === 0;
  if (columna1 && vacia1) {
    bloqueo = `«${columna1}» está vacía en todas las filas: no hay nada por lo que repartir.`;
  } else if (columna1 && valores1 <= 1) {
    bloqueo = `«${columna1}» tiene el mismo valor en todas las filas: saldría un solo archivo igual al original.`;
  } else if (columna1 && valores1 > MAX_GRUPOS) {
    bloqueo = `«${columna1}» tiene ${numero(valores1)} valores distintos y el máximo es ${MAX_GRUPOS}. Elija una columna que agrupe, como un área o un estatus.`;
  } else if (columna1 && filas > 0 && valores1 >= 5 && valores1 > filas * 0.5) {
    aviso = `«${columna1}» tiene un valor distinto en casi cada fila (${numero(valores1)} de ${numero(filas)}): saldría casi un archivo por fila. Suele pasar con las columnas que identifican registros; para repartir, elija una que agrupe, como un área o un estatus.`;
  } else if (mostrarColumna2 && columna2 && estimados > MAX_GRUPOS) {
    aviso = `La combinación puede dar hasta ${numero(estimados)} archivos; si pasa de ${MAX_GRUPOS}, se avisará y no se generará.`;
  }
  const botonSeparar = (
    <Boton
      tono={enBarra ? "primario" : "secundario"}
      onClick={separar}
      cargando={separando}
      icono={<Split size={15} />}
      disabled={
        !columna1 ||
        (mostrarColumna2 && !columna2) ||
        separando ||
        bloqueado ||
        bloqueo !== null ||
        sinConfirmar > 0 ||
        problema !== null
      }
    >
      Separar y descargar
    </Boton>
  );

  // Lo que saldría, antes de generar nada: los nombres y las filas de cada
  // archivo. Así se ve si la columna reparte como se esperaba sin descargar.
  const elegidasPrevia =
    columna1 && !(mostrarColumna2 && !columna2) && bloqueo === null
      ? mostrarColumna2
        ? `${columna1}\u0000${columna2}`
        : columna1
      : "";
  // La vista previa valida también las reglas (sin contraseña: no la necesita),
  // así que un error de reglas se ve al editarlas, no sólo al dar clic en el botón.
  const reglasPrevia = hayReglas ? JSON.stringify([reglas, columnasCaptura]) : "";
  useEffect(() => {
    setPrevia(null);
    if (!elegidasPrevia) return;
    let vigente = true;
    const columnasElegidas = elegidasPrevia.split("\u0000");
    const opciones: OpcionesReglas | undefined = reglasPrevia
      ? { reglas, columnas_captura: columnasCaptura, proteger: false }
      : undefined;
    // Con reglas se espera un poco: cada cambio del editor lanzaría una petición.
    const espera = setTimeout(
      () => {
        asegurarSesion()
          .then((identificador) =>
            apiConsolidacion.previaSeparar(identificador, columnasElegidas, opciones),
          )
          .then((respuesta) => {
            if (!vigente) return;
            setPrevia(respuesta.grupos.map((g) => ({ ...g, nombre_archivo: "" })));
            setErrorReglas(undefined);
          })
          .catch((error) => {
            // Sin vista previa se puede separar igual: el error, si lo hay, se
            // verá al dar clic en «Separar y descargar». Sólo el de las reglas se
            // enseña ya, junto a ellas, porque dice qué columna corregir.
            if (vigente && opciones && error instanceof ErrorApi) {
              setErrorReglas(
                error.codigo === "CONFIGURACION_INVALIDA" ? error.message : undefined,
              );
            }
          });
      },
      reglasPrevia ? 500 : 0,
    );
    return () => {
      vigente = false;
      clearTimeout(espera);
    };
    // `reglas` y `columnasCaptura` entran por `reglasPrevia`.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [elegidasPrevia, reglasPrevia, asegurarSesion]);

  // Sondeo del progreso mientras la separación está en marcha.
  const sondeo = useSondeo({
    sesion,
    idTarea,
    activo: separando,
    consultar: apiConsolidacion.progresoSeparar,
    recoger: apiConsolidacion.resultadoSeparar,
    alProgresar: setProgreso,
    alCompletar: (salida) => {
      setResultado(salida);
      api.descargar(sesion!, salida);
    },
    alFallar: (estado) => onError(estado.mensaje_error ?? "No se pudo separar el archivo."),
    alPerder: (mensaje) => {
      setIdTarea(null);
      setProgreso(null);
      onError(mensaje);
    },
    sinContacto: "Se perdió el contacto con la separación.",
  });
  useAvisarEnMarcha(separando, onEnMarcha);

  async function separar() {
    setResultado(null);
    setProgreso(null);
    setIdTarea(null);
    onError(null);
    setErrorReglas(undefined);
    if (problema !== null) return;
    try {
      const identificador = await asegurarSesion();
      const elegidas = mostrarColumna2 && columna2 ? [columna1, columna2] : [columna1];
      // Sin reglas la solicitud es la de siempre: no lleva el campo.
      const opciones: OpcionesReglas | undefined = hayReglas
        ? {
            reglas,
            columnas_captura: columnasCaptura,
            proteger: protegiendo,
            contrasena: protegiendo ? contrasena : null,
          }
        : undefined;
      const respuesta = await apiConsolidacion.lanzarSepararPorColumna(
        identificador,
        elegidas,
        opciones,
      );
      // El servidor la aceptó: ya no se necesita en pantalla.
      setContrasena("");
      setRepeticion("");
      setSesion(identificador);
      setIdTarea(respuesta.id_tarea);
    } catch (error) {
      if (error instanceof ErrorApi && error.codigo === "CONFIGURACION_INVALIDA" && hayReglas) {
        // El mensaje nombra la columna: se enseña junto a las reglas.
        setSeccionAbierta(true);
        setErrorReglas(error.message);
        return;
      }
      onError(error instanceof ErrorApi ? error.message : "No se pudo separar el archivo.");
    }
  }

  /** Las columnas, separadas en las que sirven para repartir y las que no:
   *  un folio (un valor por fila) o una columna vacía no deben ofrecerse como
   *  una opción más. Las que el servidor rechazaría ni se pueden elegir. */
  function opciones(excluida: string) {
    const rotulo = (columna: InfoColumna) =>
      `${columna.nombre} (${
        columna.no_nulos === 0
          ? "vacía"
          : `${numero(columna.unicos)}${columna.unicos_exactos ? "" : " aprox."} ${columna.unicos === 1 ? "valor" : "valores"}`
      })`;
    const disponibles = columnas.filter((columna) => columna.nombre !== excluida);
    const imposible = (columna: InfoColumna) =>
      columna.no_nulos === 0 || columna.unicos <= 1 || columna.unicos > MAX_GRUPOS;
    const casiClave = (columna: InfoColumna) =>
      !imposible(columna) && filas > 0 && columna.unicos >= 5 && columna.unicos > filas * 0.5;
    const buenas = disponibles.filter((columna) => !imposible(columna) && !casiClave(columna));
    const otras = disponibles.filter((columna) => imposible(columna) || casiClave(columna));
    return (
      <>
        {buenas.map((columna) => (
          <option key={columna.nombre} value={columna.nombre}>
            {rotulo(columna)}
          </option>
        ))}
        {otras.length > 0 && (
          <optgroup label="No sirven para repartir">
            {otras.map((columna) => (
              <option key={columna.nombre} value={columna.nombre} disabled={imposible(columna)}>
                {rotulo(columna)}
                {casiClave(columna) ? " · casi un valor por fila" : ""}
              </option>
            ))}
          </optgroup>
        )}
      </>
    );
  }

  const enEdicion = separando || bloqueado;
  const seccionReglas = (
    <div className="mt-4">
      <button
        type="button"
        onClick={() => setSeccionAbierta((abierta) => !abierta)}
        aria-expanded={seccionAbierta}
        aria-controls="separar-reglas"
        className="pulsable -ml-2 inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[0.8125rem] font-medium text-acento hover:bg-relleno"
      >
        {seccionAbierta ? (
          <ChevronDown size={14} aria-hidden />
        ) : (
          <ChevronRight size={14} aria-hidden />
        )}
        Reglas para cada archivo (opcional)
        {hayReglas && !seccionAbierta ? " · con reglas" : ""}
      </button>
      {seccionAbierta && (
        <div id="separar-reglas" className="desplegar mt-2 flex flex-col gap-4">
          <p className="pie">
            Cada archivo sale con estas reglas de captura como validaciones de Excel. Sin reglas,
            se reparte como siempre.
          </p>
          {sugeridasReglas.map((sugerida) => (
            <MarcaColumna
              key={`${sugerida.campo}:${sugerida.indice}`}
              columna={sugerida}
              enUso={configuracion}
              onConfirmar={(clave) => onConfirmar?.(clave)}
            />
          ))}
          {deConfiguracion && deConfiguracion.descartadas.length > 0 && (
            <Alerta tono="aviso" titulo="Reglas de la configuración que no se aplicaron">
              <ul className="list-disc space-y-1 pl-4">
                {deConfiguracion.descartadas.map((descartada, indice) => (
                  <li key={indice}>
                    «{descartada.guardada}»: {descartada.motivo}
                  </li>
                ))}
              </ul>
            </Alerta>
          )}
          <EditorReglas
            columnas={columnas.map((c) => c.nombre)}
            reglas={reglas}
            columnasCaptura={columnasCaptura}
            onCambiar={(nuevasReglas, nuevasCaptura) => {
              setReglas(nuevasReglas);
              setColumnasCaptura(nuevasCaptura);
              setResultado(null);
              setErrorReglas(undefined);
            }}
            error={errorReglas}
            desactivado={enEdicion}
          />
          {!hayReglas && columnasCaptura.length > 0 && (
            <p className="pie">
              Agregue al menos una regla para proteger o marcar columnas de captura: sin reglas, el
              archivo se reparte como siempre.
            </p>
          )}
          {hayReglas && (
            <div>
              <Interruptor
                etiqueta="Proteger la hoja con una contraseña"
                ayuda="Sólo se podrán escribir las columnas con reglas y las de captura; el resto queda bloqueado."
                activo={proteger}
                disabled={enEdicion}
                onCambio={(activo) => {
                  if (!activo) {
                    setContrasena("");
                    setRepeticion("");
                  }
                  setProteger(activo);
                }}
              />
              {protegiendo && (
                <div className="mt-2 flex flex-col gap-3">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <Campo etiqueta="Contraseña">
                      <input
                        type="password"
                        autoComplete="new-password"
                        value={contrasena}
                        disabled={enEdicion}
                        onChange={(evento) => setContrasena(evento.target.value)}
                        className={CLASE_CAMPO}
                      />
                    </Campo>
                    <Campo etiqueta="Escríbala otra vez">
                      <input
                        type="password"
                        autoComplete="new-password"
                        value={repeticion}
                        disabled={enEdicion}
                        onChange={(evento) => setRepeticion(evento.target.value)}
                        className={CLASE_CAMPO}
                      />
                    </Campo>
                  </div>
                  {mostrarProblema && (
                    <p role="alert" className="text-sm text-fallo">
                      {problema}
                    </p>
                  )}
                </div>
              )}
              <div className="mt-2">
                <Alerta tono="aviso">La protección evita errores, no guarda secretos.</Alerta>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );

  return (
    <>
      <div className="flex flex-wrap items-end gap-3">
        <label className="block">
          <span className="flex min-h-5 items-center text-[0.8125rem] font-medium text-tenue">
            {mostrarColumna2 ? "Columna (carpetas)" : "Columna"}
          </span>
          <select
            value={columna1}
            onChange={(evento) => {
              setColumna1(evento.target.value);
              setResultado(null);
              onConfirmar?.(claveCampo("columnas", 0));
            }}
            disabled={separando || bloqueado}
            className="mt-1.5 w-56 rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm"
          >
            <option value="">Seleccione una columna…</option>
            {opciones(columna2)}
          </select>
          <MarcaColumna
            columna={buscarCampo(configuracion, "columnas", 0)}
            enUso={configuracion}
            valor={columna1}
            onConfirmar={(clave) => onConfirmar?.(clave)}
          />
        </label>

        {mostrarColumna2 ? (
          <label className="block">
            <span className="flex min-h-5 items-center gap-1.5 text-[0.8125rem] font-medium text-tenue">
              Columna (archivos)
              <button
                type="button"
                onClick={() => {
                  setMostrarColumna2(false);
                  setColumna2("");
                  setResultado(null);
                  // Quitarla también decide sobre lo que se hubiera sugerido.
                  onConfirmar?.(claveCampo("columnas", 1));
                }}
                disabled={separando || bloqueado}
                aria-label="Quitar la segunda columna"
                title="Quitar la segunda columna"
                className="pulsable -my-1 rounded-full p-1 text-tenue hover:bg-relleno hover:text-fallo"
              >
                <X size={14} />
              </button>
            </span>
            <select
              value={columna2}
              onChange={(evento) => {
                setColumna2(evento.target.value);
                setResultado(null);
                onConfirmar?.(claveCampo("columnas", 1));
              }}
              disabled={separando || bloqueado}
              className="mt-1.5 w-56 rounded-(--radius-control) border border-borde bg-elevada px-3 py-2 text-sm"
            >
              <option value="">Seleccione una columna…</option>
              {opciones(columna1)}
            </select>
            <MarcaColumna
              columna={buscarCampo(configuracion, "columnas", 1)}
              enUso={configuracion}
              valor={columna2}
              onConfirmar={(clave) => onConfirmar?.(clave)}
            />
          </label>
        ) : (
          <button
            type="button"
            onClick={() => setMostrarColumna2(true)}
            disabled={separando || bloqueado || !columna1}
            className="pulsable mb-1 rounded-md px-2 py-1.5 text-[0.8125rem] font-medium text-acento hover:bg-relleno disabled:cursor-not-allowed disabled:text-tenue disabled:hover:bg-transparent"
          >
            + Agregar segunda columna (para carpetas)
          </button>
        )}

        {enBarra ? <AccionPrincipal>{botonSeparar}</AccionPrincipal> : botonSeparar}
      </div>

      {sinConfirmar > 0 && (
        <p role="status" className="desplegar pie mt-3 text-alerta">
          Confirme {sinConfirmar === 1 ? "la columna sugerida" : "las columnas sugeridas"} para
          separar.
        </p>
      )}

      {seccionReglas}

      {guardable && columna1 && !(mostrarColumna2 && !columna2) && (
        <div className="mt-4 flex flex-wrap items-center gap-x-3">
          <p className="pie mr-auto">¿Repartirá así otros archivos?</p>
          <GuardarConfiguracion
            nombreSugerido={`Separar por ${columna1}${mostrarColumna2 && columna2 ? ` y ${columna2}` : ""}`}
            construir={(nombre) => ({
              formato: "crucefuzzy-configuracion",
              version: 1,
              tarea: "separar",
              nombre,
              guardada: hoy(),
              separar: {
                columnas: mostrarColumna2 && columna2 ? [columna1, columna2] : [columna1],
                // Nunca la contraseña: sólo la casilla de proteger.
                ...(hayReglas
                  ? {
                      reglas: {
                        reglas,
                        columnas_captura: columnasCaptura,
                        proteger: protegiendo,
                      },
                    }
                  : {}),
              },
            })}
          />
        </div>
      )}

      {!bloqueo && previa && !resultado && <PreviaGrupos grupos={previa} />}
      {(bloqueo ?? aviso) && (
        <p
          role="status"
          className={`desplegar mt-3 flex items-start gap-2 text-[0.8125rem] ${bloqueo ? "text-fallo" : "text-alerta"}`}
        >
          <AlertTriangle size={15} aria-hidden className="mt-0.5 shrink-0" />
          {bloqueo ?? aviso}
        </p>
      )}
      <p className="pie mt-3">
        {mostrarColumna2
          ? "Se crea una carpeta por cada valor de la primera columna, y dentro un archivo por cada valor de la segunda."
          : "Cada archivo generado tiene sólo las filas con ese valor."}{" "}
        Las filas sin valor van juntas en «(vacío)». No sirve para columnas con muchos valores
        distintos, como un folio.
      </p>

      {separando && (
        <div className="mt-4 flex flex-col gap-4">
          {sondeo.aviso && (
            <AvisoSinRespuesta aviso={sondeo.aviso} onDejarDeEsperar={sondeo.dejarDeEsperar} />
          )}
          <BarraProgreso progreso={progreso} etiquetaProcesadas="Archivos generados" />
        </div>
      )}

      {resultado && (
        <div className="desplegar mt-5 border-t border-borde pt-4">
          <p className="text-sm text-tinta">
            Se generaron <strong>{numero(resultado.grupos.length)}</strong>{" "}
            {resultado.grupos.length === 1 ? "archivo" : "archivos"} en{" "}
            <strong>{resultado.nombre_archivo}</strong>.{" "}
            {/* El servidor borra el .zip al servirlo: volver a descargar es
                volver a generarlo, con las mismas columnas. */}
            <button
              type="button"
              onClick={separar}
              disabled={problema !== null}
              className="font-medium text-acento underline-offset-2 hover:underline disabled:cursor-not-allowed disabled:text-tenue disabled:no-underline"
            >
              ¿No se descargó? Volver a descargar
            </button>
            {protegiendo && problema !== null && (
              <span className="pie block">
                Para volver a generarlo, escriba otra vez la contraseña de la hoja.
              </span>
            )}
          </p>
          <div className="mt-3 flex flex-col gap-3 text-[0.8125rem]">
            {agruparPorCarpeta(resultado.grupos).map(({ carpeta, archivos }) => (
              <div key={carpeta ?? "_sin_carpeta"}>
                {carpeta && (
                  <p className="mb-1 flex items-center gap-1.5 font-semibold text-tinta">
                    <Folder size={14} className="shrink-0 fill-acento/15 text-acento" />
                    <span className="truncate">{carpeta}</span>
                  </p>
                )}
                <ul className={`flex flex-col gap-1 ${carpeta ? "ml-5" : ""}`}>
                  {archivos.map((grupo) => (
                    <li key={grupo.nombre_archivo} className="flex justify-between gap-3">
                      <span className="truncate text-tinta">
                        {grupo.ruta[grupo.ruta.length - 1]}
                      </span>
                      <span className="shrink-0 tabular-nums text-tenue">
                        {numero(grupo.filas)} {grupo.filas === 1 ? "fila" : "filas"}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  );
}

/** Con dos columnas, agrupa los archivos por su carpeta (el valor de la
 *  primera), en el orden en que llegan. Con una, una sola lista sin carpeta. */
function agruparPorCarpeta(
  grupos: GrupoSalida[],
): { carpeta: string | null; archivos: GrupoSalida[] }[] {
  if (grupos.length === 0 || grupos[0].ruta.length === 1) {
    return [{ carpeta: null, archivos: grupos }];
  }
  const carpetas: { carpeta: string; archivos: GrupoSalida[] }[] = [];
  const indicePorCarpeta = new Map<string, number>();
  for (const grupo of grupos) {
    const valorCarpeta = grupo.ruta[0];
    const indice = indicePorCarpeta.get(valorCarpeta);
    if (indice === undefined) {
      indicePorCarpeta.set(valorCarpeta, carpetas.length);
      carpetas.push({ carpeta: valorCarpeta, archivos: [grupo] });
    } else {
      carpetas[indice].archivos.push(grupo);
    }
  }
  return carpetas;
}

/** Los archivos que saldrán, antes de generarlos: con dos columnas, agrupados
 *  por carpeta. Se enseñan los primeros y se dice cuántos más hay. */
function PreviaGrupos({ grupos }: { grupos: GrupoSalida[] }) {
  const MOSTRAR = 8;
  const carpetas = agruparPorCarpeta(grupos);
  const conCarpetas = carpetas[0]?.carpeta !== null;
  const visibles = conCarpetas ? carpetas.slice(0, MOSTRAR) : carpetas;
  return (
    <div className="desplegar mt-4 rounded-xl bg-relleno/50 px-4 py-3">
      <p className="text-[0.8125rem] font-medium text-tinta">
        Saldrán {numero(grupos.length)} {grupos.length === 1 ? "archivo" : "archivos"}
        {conCarpetas &&
          ` en ${numero(carpetas.length)} ${carpetas.length === 1 ? "carpeta" : "carpetas"}`}
        :
      </p>
      <ul className="mt-2 flex flex-col gap-1 text-[0.8125rem]">
        {visibles.map(({ carpeta, archivos }) =>
          conCarpetas ? (
            <li key={carpeta} className="flex justify-between gap-3">
              <span className="flex min-w-0 items-center gap-1.5 text-tinta">
                <Folder size={13} aria-hidden className="shrink-0 text-acento" />
                <span className="truncate">{carpeta}</span>
              </span>
              <span className="shrink-0 tabular-nums text-tenue">
                {numero(archivos.length)} {archivos.length === 1 ? "archivo" : "archivos"}
              </span>
            </li>
          ) : (
            archivos.slice(0, MOSTRAR).map((grupo) => (
              <li key={grupo.ruta.join("/")} className="flex justify-between gap-3">
                <span className="truncate text-tinta">{grupo.ruta[0]}</span>
                <span className="shrink-0 tabular-nums text-tenue">
                  {numero(grupo.filas)} {grupo.filas === 1 ? "fila" : "filas"}
                </span>
              </li>
            ))
          ),
        )}
      </ul>
      {(conCarpetas ? carpetas.length : grupos.length) > MOSTRAR && (
        <p className="pie mt-1.5">
          y {numero((conCarpetas ? carpetas.length : grupos.length) - MOSTRAR)} más
        </p>
      )}
    </div>
  );
}
