import { ArrowLeft, KeyRound, LogOut } from "lucide-react";
import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import Campo, { CLASE_CAMPO } from "../componentes/Campo";
import EncabezadoPantalla from "../componentes/EncabezadoPantalla";
import Tarjeta from "../componentes/Tarjeta";
import { ErrorApi, apiAcceso } from "../servicios/api";
import type { Persona } from "../tipos/acceso";
import MarcoAcceso from "./MarcoAcceso";

interface Props {
  persona: Persona;
  /** Tras un alta o un restablecimiento: no deja pasar de aquí. */
  obligado: boolean;
  onHecho: () => void;
  /** En la voluntaria, volver sin cambiar nada. */
  onVolver?: () => void;
  /** En la obligada, la única otra salida. Si falla, se dice aquí. */
  onSalir?: () => Promise<void>;
}

/** Actual, nueva y repetirla. Sirve para el cambio obligado (pantalla propia,
 *  sin nada más que hacer) y para el voluntario (desde el menú de la persona).
 *
 *  Una contraseña actual mal escrita se dice aquí y no cierra la entrada: el
 *  servidor responde `CREDENCIALES_INCORRECTAS`, no `NO_AUTENTICADO`. */
export default function CambiarContrasena({
  persona,
  obligado,
  onHecho,
  onVolver,
  onSalir,
}: Props) {
  const [saliendo, setSaliendo] = useState(false);
  const [errorSalir, setErrorSalir] = useState<string | null>(null);
  const formulario = <FormularioContrasena persona={persona} obligado={obligado} onHecho={onHecho} />;

  // La voluntaria es una pantalla más: al abrirse, el foco va a su título. En la
  // obligada lo decide `MarcoAcceso`.
  const encabezado = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    encabezado.current?.focus({ preventScroll: true });
  }, []);

  async function salir() {
    if (!onSalir || saliendo) return;
    setSaliendo(true);
    setErrorSalir(null);
    try {
      await onSalir();
    } catch (fallo) {
      setErrorSalir(
        fallo instanceof ErrorApi ? fallo.message : "No se pudo salir. Vuelva a intentarlo.",
      );
      setSaliendo(false);
    }
  }

  if (obligado) {
    return (
      <MarcoAcceso
        titulo="Cambiar la contraseña"
        descripcion={
          <>
            Hola, {persona.nombre}. La contraseña con la que entró es temporal: antes de seguir,
            elija una que sólo sepa usted.
          </>
        }
        accionCabecera={
          onSalir && (
            <Boton
              tono="sutil"
              onClick={() => void salir()}
              cargando={saliendo}
              icono={<LogOut size={15} />}
              className="shrink-0"
            >
              Salir
            </Boton>
          )
        }
      >
        {errorSalir && (
          <div className="mb-5">
            <Alerta tono="error" titulo="No se pudo salir">
              {errorSalir} Sigue dentro: vuelva a intentarlo dentro de un momento.
            </Alerta>
          </div>
        )}
        {formulario}
      </MarcoAcceso>
    );
  }

  return (
    <div className="mx-auto max-w-sm">
      <EncabezadoPantalla
        titulo="Cambiar la contraseña"
        descripcion="Al cambiarla se cierra su entrada en los demás navegadores donde la tenga abierta. Aquí sigue dentro."
        referencia={encabezado}
      />
      {formulario}
      {onVolver && (
        <Boton
          tono="sutil"
          onClick={onVolver}
          icono={<ArrowLeft size={15} />}
          className="mt-3 w-full"
        >
          Volver sin cambiarla
        </Boton>
      )}
    </div>
  );
}

function FormularioContrasena({
  persona,
  obligado,
  onHecho,
}: {
  persona: Persona;
  obligado: boolean;
  onHecho: () => void;
}) {
  const id = useId();
  const [actual, setActual] = useState("");
  const [nueva, setNueva] = useState("");
  const [repetida, setRepetida] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  /** Lo que se puede saber sin preguntar al servidor; él vuelve a mirarlo. */
  function problema(): string | null {
    if (!actual) {
      return obligado
        ? "Escriba la contraseña temporal con la que entró."
        : "Escriba su contraseña actual.";
    }
    if (nueva.length < persona.limites.longitud_minima_contrasena) {
      return `La contraseña nueva debe tener al menos ${persona.limites.longitud_minima_contrasena} caracteres.`;
    }
    if (nueva.toLowerCase() === persona.usuario.toLowerCase()) {
      return "La contraseña nueva no puede ser igual a su nombre de usuario.";
    }
    if (nueva !== repetida) return "Las dos contraseñas nuevas no coinciden.";
    return null;
  }

  async function cambiar(evento: FormEvent) {
    evento.preventDefault();
    if (enviando) return;
    const motivo = problema();
    if (motivo) {
      setError(motivo);
      return;
    }
    setEnviando(true);
    setError(null);
    try {
      await apiAcceso.cambiarContrasena({ actual, nueva });
      onHecho();
    } catch (fallo) {
      if (!(fallo instanceof ErrorApi)) throw fallo;
      // Si la entrada caducó, el cliente de la API ya lleva a «Entrar».
      if (fallo.codigo === "CREDENCIALES_INCORRECTAS") setActual("");
      setError(fallo.message);
      setEnviando(false);
    }
  }

  return (
    <Tarjeta>
      <form onSubmit={cambiar} noValidate className="flex flex-col gap-4">
        {error && (
          <Alerta tono="error" titulo="No se cambió la contraseña">
            {error}
          </Alerta>
        )}
        {/* Para que el gestor de contraseñas del navegador sepa de quién es. */}
        <input
          type="text"
          name="username"
          autoComplete="username"
          value={persona.usuario}
          readOnly
          hidden
        />
        <Campo
          id={`${id}-actual`}
          etiqueta={obligado ? "Contraseña temporal" : "Contraseña actual"}
        >
          <input
            id={`${id}-actual`}
            type="password"
            autoComplete="current-password"
            autoFocus={obligado}
            maxLength={1024}
            value={actual}
            onChange={(evento) => setActual(evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <Campo
          id={`${id}-nueva`}
          etiqueta="Contraseña nueva"
          ayuda={`Al menos ${persona.limites.longitud_minima_contrasena} caracteres y distinta de su usuario. Una frase corta que recuerde bien sirve.`}
        >
          <input
            id={`${id}-nueva`}
            type="password"
            autoComplete="new-password"
            aria-describedby={`${id}-nueva-ayuda`}
            maxLength={persona.limites.longitud_maxima_contrasena}
            value={nueva}
            onChange={(evento) => setNueva(evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <Campo id={`${id}-repetida`} etiqueta="Repita la contraseña nueva">
          <input
            id={`${id}-repetida`}
            type="password"
            autoComplete="new-password"
            maxLength={persona.limites.longitud_maxima_contrasena}
            value={repetida}
            onChange={(evento) => setRepetida(evento.target.value)}
            className={`block w-full ${CLASE_CAMPO}`}
          />
        </Campo>
        <Boton
          type="submit"
          cargando={enviando}
          icono={<KeyRound size={15} />}
          className="mt-1 w-full"
        >
          Cambiar la contraseña
        </Boton>
      </form>
    </Tarjeta>
  );
}
