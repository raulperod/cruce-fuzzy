import { Check, Copy, KeyRound, RefreshCw, UserPlus, Users } from "lucide-react";
import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

import Alerta from "../componentes/Alerta";
import AvisoError from "../componentes/AvisoError";
import Boton from "../componentes/Boton";
import Campo, { CLASE_CAMPO } from "../componentes/Campo";
import EncabezadoPantalla from "../componentes/EncabezadoPantalla";
import { Cargando } from "../componentes/estados";
import { CABECERA_TABLA, CELDA_TABLA, MARCO_TABLA, TABLA } from "../componentes/tabla";
import Dialogo, { CLASE_DIALOGO } from "../componentes/Dialogo";
import Etiqueta from "../componentes/Etiqueta";
import Tarjeta from "../componentes/Tarjeta";
import { ErrorApi, apiUsuarios } from "../servicios/api";
import {
  REGLA_USUARIO,
  type ContrasenaTemporalRespuesta,
  type Papel,
  type Persona,
  type UsuarioListado,
} from "../tipos/acceso";

type TipoAccion =
  | "restablecer"
  | "desbloquear"
  | "desactivar"
  | "reactivar"
  | "hacer-administrador"
  | "quitar-administrador";

interface Accion {
  tipo: TipoAccion;
  fila: UsuarioListado;
}

interface Props {
  persona: Persona;
  onVolver: () => void;
  /** Se cambió algo de la propia cuenta (el papel): hay que volver a
   *  preguntar quién está dentro. `perdido`: el servidor dijo que ya no es
   *  administrador (otra persona le quitó el papel). */
  onCambioPropio: (perdido: boolean) => void;
}

const HORA = new Intl.DateTimeFormat("es-MX", { hour: "2-digit", minute: "2-digit" });
const FECHA_Y_HORA = new Intl.DateTimeFormat("es-MX", {
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
});

function esAdministradorActivo(fila: UsuarioListado): boolean {
  return fila.papel === "administrador" && fila.activo;
}

/** Altas, bajas y contraseñas de las personas que usan la aplicación. Sólo
 *  para administradores (el servidor lo vuelve a comprobar en cada petición).
 *
 *  Lo que dejaría la aplicación sin administradores se ve desactivado y con su
 *  motivo escrito al lado, en vez de dejar que el servidor lo rechace. */
export default function PantallaUsuarios({ persona, onVolver, onCambioPropio }: Props) {
  const [filas, setFilas] = useState<UsuarioListado[] | null>(null);
  // Aparte: volver a cargar la lista no debe borrar el aviso de una acción que falló.
  const [errorLista, setErrorLista] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hecho, setHecho] = useState<string | null>(null);
  const [accion, setAccion] = useState<Accion | null>(null);
  const [aplicando, setAplicando] = useState(false);
  const [temporal, setTemporal] = useState<
    (ContrasenaTemporalRespuesta & { motivo: "alta" | "restablecer" }) | null
  >(null);
  const encabezado = useRef<HTMLHeadingElement>(null);

  // Por referencia: el padre pinta funciones nuevas en cada vuelta.
  const avisarCambio = useRef(onCambioPropio);
  useEffect(() => {
    avisarCambio.current = onCambioPropio;
  });

  /** Un 403 «sólo para administradores»: otra persona le quitó el papel. */
  const papelPerdido = useCallback((fallo: ErrorApi): boolean => {
    if (fallo.codigo !== "ACCESO_DENEGADO") return false;
    avisarCambio.current(true);
    return true;
  }, []);

  const cargar = useCallback(async () => {
    try {
      setFilas(await apiUsuarios.listar());
      setErrorLista(null);
    } catch (fallo) {
      if (!(fallo instanceof ErrorApi)) throw fallo;
      if (papelPerdido(fallo)) return;
      setErrorLista(fallo.message);
    }
  }, [papelPerdido]);

  useEffect(() => {
    void cargar();
    encabezado.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, [cargar]);

  const administradoresActivos = (filas ?? []).filter(esAdministradorActivo).length;

  async function confirmar() {
    if (!accion) return;
    const { tipo, fila } = accion;
    setAplicando(true);
    setError(null);
    setHecho(null);
    try {
      if (tipo === "restablecer") {
        const respuesta = await apiUsuarios.restablecer(fila.usuario);
        setTemporal({ ...respuesta, motivo: "restablecer" });
      } else if (tipo === "desbloquear") {
        await apiUsuarios.desbloquear(fila.usuario);
      } else {
        const cambios =
          tipo === "desactivar"
            ? { activo: false }
            : tipo === "reactivar"
              ? { activo: true }
              : { papel: (tipo === "hacer-administrador" ? "administrador" : "usuario") as Papel };
        await apiUsuarios.modificar(fila.usuario, cambios);
      }
      setAccion(null);
      if (fila.usuario === persona.usuario) {
        // Se quitó a sí misma el papel: esta pantalla ya no es suya.
        onCambioPropio(false);
        return;
      }
      if (tipo !== "restablecer") setHecho(textoHecho(tipo, fila.nombre));
      await cargar();
    } catch (fallo) {
      if (!(fallo instanceof ErrorApi)) throw fallo;
      setAccion(null);
      if (papelPerdido(fallo)) return;
      setError(fallo.message);
      void cargar();
    } finally {
      setAplicando(false);
    }
  }

  return (
    <div>
      <EncabezadoPantalla
        titulo="Usuarios"
        descripcion="Quién puede entrar en la aplicación. Cada persona ve sólo su propio trabajo. Dar de baja a alguien no borra su cuenta: la desactiva, y se puede reactivar."
        onVolver={onVolver}
        referencia={encabezado}
        acciones={
          <Boton
            tono="secundario"
            onClick={() => {
              setError(null);
              setHecho(null);
              void cargar();
            }}
            icono={<RefreshCw size={14} />}
          >
            Actualizar
          </Boton>
        }
      />

      {(error ?? errorLista) && (
        <AvisoError titulo="No se pudo completar" mensaje={(error ?? errorLista) as string} />
      )}
      {hecho && (
        <div className="desplegar mb-5">
          <Alerta tono="exito" anunciar>
            {hecho}
          </Alerta>
        </div>
      )}

      <div className="grid gap-5 2xl:grid-cols-[minmax(0,1fr)_20rem] 2xl:items-start">
        <Tarjeta
          titulo="Personas"
          descripcion={filas ? `${filas.length} en total` : undefined}
        >
          {filas === null ? (
            errorLista ? (
              <p className="pie">No se pudo cargar la lista.</p>
            ) : (
              <Cargando>Cargando…</Cargando>
            )
          ) : (
            <ListaUsuarios
              filas={filas}
              persona={persona}
              administradoresActivos={administradoresActivos}
              onAccion={(tipo, fila) => {
                setError(null);
                setHecho(null);
                setAccion({ tipo, fila });
              }}
            />
          )}
        </Tarjeta>

        <FormularioAlta
          onPapelPerdido={papelPerdido}
          onCreada={(respuesta) => {
            setError(null);
            setHecho(null);
            setTemporal({ ...respuesta, motivo: "alta" });
            void cargar();
          }}
        />
      </div>

      <Dialogo
        abierto={accion !== null}
        destructivo={accion ? DESTRUCTIVAS.has(accion.tipo) : false}
        cargando={aplicando}
        icono={accion ? ICONOS[accion.tipo] : undefined}
        titulo={accion ? tituloAccion(accion) : ""}
        textoConfirmar={accion ? CONFIRMAR[accion.tipo] : ""}
        onConfirmar={() => void confirmar()}
        onCancelar={() => setAccion(null)}
      >
        {accion && explicacionAccion(accion, accion.fila.usuario === persona.usuario)}
      </Dialogo>

      <DialogoTemporal temporal={temporal} onCerrar={() => setTemporal(null)} />
    </div>
  );
}

const DESTRUCTIVAS = new Set<TipoAccion>(["restablecer", "desactivar", "quitar-administrador"]);

const ICONOS: Record<TipoAccion, ReactNode> = {
  restablecer: <KeyRound size={20} className="text-fallo" />,
  desbloquear: <KeyRound size={20} className="text-acento" />,
  desactivar: <Users size={20} className="text-fallo" />,
  reactivar: <Users size={20} className="text-acento" />,
  "hacer-administrador": <Users size={20} className="text-acento" />,
  "quitar-administrador": <Users size={20} className="text-fallo" />,
};

const CONFIRMAR: Record<TipoAccion, string> = {
  restablecer: "Restablecer",
  desbloquear: "Desbloquear",
  desactivar: "Desactivar",
  reactivar: "Reactivar",
  "hacer-administrador": "Hacer administrador",
  "quitar-administrador": "Quitar",
};

function tituloAccion({ tipo, fila }: Accion): string {
  const quien = fila.nombre;
  switch (tipo) {
    case "restablecer":
      return `¿Restablecer la contraseña de ${quien}?`;
    case "desbloquear":
      return `¿Desbloquear la cuenta de ${quien}?`;
    case "desactivar":
      return `¿Desactivar a ${quien}?`;
    case "reactivar":
      return `¿Reactivar a ${quien}?`;
    case "hacer-administrador":
      return `¿Hacer administrador a ${quien}?`;
    case "quitar-administrador":
      return `¿Quitar el papel de administrador a ${quien}?`;
  }
}

function explicacionAccion({ tipo }: Accion, esUsted: boolean): string {
  switch (tipo) {
    case "restablecer":
      return "Se le pone una contraseña temporal, que verá a continuación una sola vez, y se cierra su entrada en todos los navegadores. Al entrar con ella tendrá que elegir una nueva.";
    case "desbloquear":
      return "Podrá volver a intentar entrar ahora mismo, sin esperar a que pase el bloqueo.";
    case "desactivar":
      return "No podrá entrar hasta que alguien la reactive. Si está dentro ahora, sale al momento y se borran del servidor los archivos de sus tareas en curso. Su cuenta no se borra.";
    case "reactivar":
      return "Podrá volver a entrar con la contraseña que tenía.";
    case "hacer-administrador":
      return "Podrá dar de alta y de baja a otras personas y restablecer sus contraseñas.";
    case "quitar-administrador":
      return esUsted
        ? "Es su propia cuenta: seguirá pudiendo usar la aplicación, pero dejará de ver esta pantalla."
        : "Seguirá pudiendo usar la aplicación, pero ya no administrará usuarios.";
  }
}

/** Lo que se anuncia al terminar. Restablecer no: ya abre su propio diálogo. */
function textoHecho(tipo: Exclude<TipoAccion, "restablecer">, nombre: string): string {
  switch (tipo) {
    case "desbloquear":
      return `Se desbloqueó la cuenta de ${nombre}.`;
    case "desactivar":
      return `Se desactivó a ${nombre}.`;
    case "reactivar":
      return `Se reactivó a ${nombre}.`;
    case "hacer-administrador":
      return `Se hizo administrador a ${nombre}.`;
    case "quitar-administrador":
      return `Se quitó el papel de administrador a ${nombre}.`;
  }
}

function estadoDe(fila: UsuarioListado): { texto: string; tono: "exito" | "alerta" | "neutro" } {
  if (!fila.activo) return { texto: "Desactivado", tono: "neutro" };
  if (fila.bloqueado_hasta) {
    return {
      texto: `Bloqueado hasta las ${HORA.format(new Date(fila.bloqueado_hasta))}`,
      tono: "alerta",
    };
  }
  return { texto: "Activo", tono: "exito" };
}

function ListaUsuarios({
  filas,
  persona,
  administradoresActivos,
  onAccion,
}: {
  filas: UsuarioListado[];
  persona: Persona;
  administradoresActivos: number;
  onAccion: (tipo: TipoAccion, fila: UsuarioListado) => void;
}) {
  return (
    // Una tabla de verdad para el lector de pantalla; en el celular cada fila se
    // apila como una ficha en vez de obligar a desplazar de lado.
    <div className={MARCO_TABLA}>
    <table className={`${TABLA} max-md:block`}>
      <thead className="max-md:sr-only">
        <tr>
          <th scope="col" className={CABECERA_TABLA}>
            Persona
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Tipo de cuenta
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Estado
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            Último acceso
          </th>
          <th scope="col" className={CABECERA_TABLA}>
            <span className="sr-only">Acciones</span>
          </th>
        </tr>
      </thead>
      <tbody className="max-md:block">
        {filas.map((fila) => {
          const esUsted = fila.usuario === persona.usuario;
          const unicoAdministrador = esAdministradorActivo(fila) && administradoresActivos <= 1;
          const estado = estadoDe(fila);
          return (
            <tr
              key={fila.usuario}
              className="max-md:block max-md:border-t max-md:border-borde max-md:py-3 max-md:first:border-t-0"
            >
              <td className={`${CELDA_TABLA} max-md:block max-md:py-0 max-md:border-0`}>
                <span className="font-medium">{fila.nombre}</span>
                {esUsted && (
                  <span className="ml-2">
                    <Etiqueta tono="acento">Usted</Etiqueta>
                  </span>
                )}
                <span className="pie block font-mono">{fila.usuario}</span>
              </td>
              <td className={`${CELDA_TABLA} max-md:inline-block max-md:py-1 max-md:border-0`}>
                {fila.papel === "administrador" ? "Administrador" : "Usuario"}
              </td>
              <td className={`${CELDA_TABLA} max-md:inline-block max-md:py-1 max-md:border-0`}>
                <Etiqueta tono={estado.tono}>{estado.texto}</Etiqueta>
              </td>
              <td className={`${CELDA_TABLA} pie max-md:block max-md:py-0 max-md:border-0`}>
                <span className="md:hidden">Último acceso: </span>
                {fila.ultimo_acceso ? FECHA_Y_HORA.format(new Date(fila.ultimo_acceso)) : "Nunca"}
              </td>
              <td className={`${CELDA_TABLA} max-md:block max-md:pt-2 max-md:border-0`}>
                <AccionesFila
                  fila={fila}
                  esUsted={esUsted}
                  unicoAdministrador={unicoAdministrador}
                  onAccion={onAccion}
                />
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
    </div>
  );
}

function AccionesFila({
  fila,
  esUsted,
  unicoAdministrador,
  onAccion,
}: {
  fila: UsuarioListado;
  esUsted: boolean;
  unicoAdministrador: boolean;
  onAccion: (tipo: TipoAccion, fila: UsuarioListado) => void;
}) {
  const id = useId();
  const motivos: string[] = [];
  if (unicoAdministrador) {
    motivos.push(
      "Es la única cuenta de administrador activa. Antes de desactivarla o quitarle el papel, haga administradora a otra persona.",
    );
  }
  // Restablecer la propia contraseña cerraría esta entrada antes de poder
  // leer la temporal; desactivarse a sí mismo, igual. Para lo suyo está el menú.
  if (esUsted) {
    motivos.push(
      "Su propia contraseña se cambia desde su menú, con «Cambiar la contraseña», y su cuenta no se puede desactivar desde aquí.",
    );
  }
  const descrita = motivos.length > 0 ? `${id}-motivo` : undefined;

  return (
    <div className="flex flex-col items-start gap-1.5">
      <div className="flex flex-wrap gap-1.5">
        {fila.bloqueado_hasta && (
          <Boton tono="secundario" tamano="compacto" onClick={() => onAccion("desbloquear", fila)}>
            Desbloquear
          </Boton>
        )}
        <Boton
          tono="secundario"
          tamano="compacto"
          disabled={esUsted}
          aria-describedby={esUsted ? descrita : undefined}
          onClick={() => onAccion("restablecer", fila)}
        >
          Restablecer contraseña
        </Boton>
        {fila.papel === "administrador" ? (
          <Boton
            tono="secundario"
            tamano="compacto"
            disabled={unicoAdministrador}
            aria-describedby={unicoAdministrador ? descrita : undefined}
            onClick={() => onAccion("quitar-administrador", fila)}
          >
            Quitar administrador
          </Boton>
        ) : (
          <Boton
            tono="secundario"
            tamano="compacto"
            onClick={() => onAccion("hacer-administrador", fila)}
          >
            Hacer administrador
          </Boton>
        )}
        {fila.activo ? (
          <Boton
            tono="peligro"
            tamano="compacto"
            disabled={unicoAdministrador || esUsted}
            aria-describedby={unicoAdministrador || esUsted ? descrita : undefined}
            onClick={() => onAccion("desactivar", fila)}
          >
            Desactivar
          </Boton>
        ) : (
          <Boton tono="secundario" tamano="compacto" onClick={() => onAccion("reactivar", fila)}>
            Reactivar
          </Boton>
        )}
      </div>
      {motivos.length > 0 && (
        <p id={descrita} className="pie max-w-[26rem] text-pretty">
          {motivos.join(" ")}
        </p>
      )}
    </div>
  );
}

function FormularioAlta({
  onCreada,
  onPapelPerdido,
}: {
  onCreada: (respuesta: ContrasenaTemporalRespuesta) => void;
  onPapelPerdido: (fallo: ErrorApi) => boolean;
}) {
  const id = useId();
  const [usuario, setUsuario] = useState("");
  const [nombre, setNombre] = useState("");
  const [papel, setPapel] = useState<Papel>("usuario");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  async function darDeAlta(evento: FormEvent) {
    evento.preventDefault();
    if (enviando) return;
    if (!usuario.trim() || !nombre.trim()) {
      setError("Escriba el usuario y el nombre de la persona.");
      return;
    }
    setEnviando(true);
    setError(null);
    try {
      // Sin contraseña: el servidor propone una temporal y la devuelve una vez.
      const respuesta = await apiUsuarios.darDeAlta({
        usuario: usuario.trim(),
        nombre: nombre.trim(),
        papel,
      });
      setUsuario("");
      setNombre("");
      setPapel("usuario");
      onCreada(respuesta);
    } catch (fallo) {
      if (!(fallo instanceof ErrorApi)) throw fallo;
      if (onPapelPerdido(fallo)) return;
      setError(fallo.message);
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Tarjeta
      titulo="Dar de alta"
      descripcion="Se le asigna una contraseña temporal que tendrá que cambiar al entrar."
    >
      <form onSubmit={darDeAlta} noValidate className="flex flex-col gap-4">
        {error && (
          <Alerta tono="error" titulo="No se dio de alta">
            {error}
          </Alerta>
        )}
        <Campo id={`${id}-usuario`} etiqueta="Usuario" ayuda={REGLA_USUARIO}>
          <input
            id={`${id}-usuario`}
            autoComplete="off"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            aria-describedby={`${id}-usuario-ayuda`}
            maxLength={40}
            value={usuario}
            onChange={(evento) => setUsuario(evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <Campo id={`${id}-nombre`} etiqueta="Nombre para mostrar">
          <input
            id={`${id}-nombre`}
            autoComplete="off"
            maxLength={80}
            value={nombre}
            onChange={(evento) => setNombre(evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <Campo id={`${id}-papel`} etiqueta="Tipo de cuenta">
          <select
            id={`${id}-papel`}
            value={papel}
            onChange={(evento) => setPapel(evento.target.value as Papel)}
            className={`block w-full ${CLASE_CAMPO}`}
          >
            <option value="usuario">Usuario: usa la aplicación</option>
            <option value="administrador">Administrador: además, administra usuarios</option>
          </select>
        </Campo>
        <Boton
          type="submit"
          cargando={enviando}
          icono={<UserPlus size={15} />}
          className="w-full"
        >
          Dar de alta
        </Boton>
      </form>
    </Tarjeta>
  );
}

/** La contraseña temporal, mostrada una sola vez con «Copiar». No se cierra
 *  con Esc ni con un clic fuera: perderla por un descuido obligaría a
 *  restablecerla otra vez. */
function DialogoTemporal({
  temporal,
  onCerrar,
}: {
  temporal: (ContrasenaTemporalRespuesta & { motivo: "alta" | "restablecer" }) | null;
  onCerrar: () => void;
}) {
  const dialogo = useRef<HTMLDialogElement>(null);
  const caja = useRef<HTMLInputElement>(null);
  const idTitulo = useId();
  const idMensaje = useId();
  const [copiada, setCopiada] = useState<"si" | "no" | null>(null);
  const abierto = temporal !== null;
  // Lo que hay que mostrar ahora mismo, para el evento `close` (que llega
  // fuera del ciclo de React).
  const vigente = useRef(temporal);
  vigente.current = temporal;

  useEffect(() => {
    const elemento = dialogo.current;
    if (!elemento) return;
    if (abierto && !elemento.open) {
      setCopiada(null);
      elemento.showModal();
      elemento.querySelector<HTMLElement>("[data-enfoque]")?.focus();
    }
    if (!abierto && elemento.open) elemento.close();
  }, [abierto]);

  async function copiar() {
    if (!temporal) return;
    try {
      // Sólo existe en un contexto seguro (HTTPS o localhost).
      await navigator.clipboard.writeText(temporal.contrasena_temporal);
      setCopiada("si");
      return;
    } catch {
      // Sin portapapeles moderno (HTTP en la red interna): el de siempre.
    }
    caja.current?.select();
    let hecho = false;
    try {
      hecho = document.execCommand("copy");
    } catch {
      hecho = false;
    }
    setCopiada(hecho ? "si" : "no");
  }

  return (
    <dialog
      ref={dialogo}
      aria-labelledby={idTitulo}
      aria-describedby={idMensaje}
      onCancel={(evento) => evento.preventDefault()}
      onClose={() => {
        // Chrome cierra el diálogo con un segundo Esc aunque se cancele el
        // primero. Si la temporal sigue sin confirmarse con «Listo», se vuelve
        // a abrir: perderla así obligaría a restablecerla de nuevo.
        const elemento = dialogo.current;
        if (vigente.current && elemento && !elemento.open) elemento.showModal();
      }}
      className={`${CLASE_DIALOGO} not-open:transition-none w-[min(24rem,calc(100vw-2rem))]`}
    >
      {temporal && (
        <div className="px-5 pt-5 pb-4 text-center">
          <div className="mx-auto mb-3 flex size-11 items-center justify-center rounded-full bg-relleno">
            <KeyRound size={20} className="text-acento" />
          </div>
          <h2 id={idTitulo} className="titular text-balance">
            {temporal.motivo === "alta"
              ? "Cuenta creada"
              : "Contraseña restablecida"}
          </h2>
          <div
            id={idMensaje}
            className="mt-1.5 text-nota leading-relaxed text-pretty text-tenue"
          >
            Contraseña temporal de <span className="font-mono text-tinta">{temporal.usuario}</span>.
            Désela en persona o por un medio seguro.{" "}
            <strong className="font-semibold text-tinta">
              Sólo se muestra ahora: al cerrar este aviso ya no se podrá ver.
            </strong>{" "}
            Al entrar con ella tendrá que elegir una nueva.
          </div>
          <input
            ref={caja}
            readOnly
            aria-label="Contraseña temporal"
            value={temporal.contrasena_temporal}
            onFocus={(evento) => evento.target.select()}
            className="mt-4 block w-full rounded-control border border-borde bg-superficie px-3 py-2.5 text-center font-mono text-lg tracking-wider"
          />
          <p role="status" className="pie mt-2 min-h-[1.25em]">
            {copiada === "si" && "Copiada al portapapeles."}
            {copiada === "no" && "No se pudo copiar sola: ya está seleccionada, cópiela con Ctrl+C."}
          </p>
          <div className="mt-3 grid grid-cols-2 gap-2.5">
            <Boton
              tono="secundario"
              onClick={() => void copiar()}
              icono={copiada === "si" ? <Check size={15} /> : <Copy size={15} />}
              data-enfoque=""
              className="w-full justify-center"
            >
              Copiar
            </Boton>
            <Boton onClick={onCerrar} className="w-full justify-center">
              Listo
            </Boton>
          </div>
        </div>
      )}
    </dialog>
  );
}
