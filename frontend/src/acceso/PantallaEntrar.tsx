import { LogIn } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";

import Alerta from "../componentes/Alerta";
import Boton from "../componentes/Boton";
import Campo, { CLASE_CAMPO } from "../componentes/Campo";
import Tarjeta from "../componentes/Tarjeta";
import { ErrorApi, apiAcceso } from "../servicios/api";
import type { YoRespuesta } from "../tipos/acceso";
import MarcoAcceso from "./MarcoAcceso";

/** Por qué se está en «Entrar»: decide el aviso de arriba.
 *
 *  `salio-caducada`: dio clic en «Salir» con la entrada ya caducada; el servidor no
 *  supo de quién era la petición y no borró nada. `salio-otra`: salió desde
 *  otra pestaña de este navegador (comparten la entrada). */
export type MotivoEntrar = "inicio" | "caducada" | "salio" | "salio-caducada" | "salio-otra";

const NO_SE_GUARDO_LA_ENTRADA =
  "La contraseña es correcta, pero el navegador no guardó la entrada. Avise a quien administra " +
  "la aplicación: falta configurar la conexión segura (HTTPS).";

/** Tras entrar, ¿el navegador guardó la cookie? Con `CRUCE_COOKIE_SEGURA=true`
 *  y la aplicación servida por HTTP, el navegador la descarta en silencio:
 *  «Entrar» parecería funcionar y la siguiente petición diría «Su entrada
 *  caducó». Se pregunta `/yo` en seguida para decirlo aquí, con su motivo.
 *  Sólo un 401 `NO_AUTENTICADO` cuenta como «no la guardó»: si la pregunta
 *  falla por otra cosa, se sigue y la aplicación lo tratará como siempre. */
async function cookieGuardada(): Promise<boolean> {
  try {
    await apiAcceso.yo();
    return true;
  } catch (fallo) {
    return !(fallo instanceof ErrorApi && fallo.codigo === "NO_AUTENTICADO");
  }
}

interface Props {
  motivo: MotivoEntrar;
  /** Quien estaba dentro, para no hacerle escribir su usuario otra vez. */
  usuarioSugerido?: string | null;
  /** Lo que tardan en borrarse solos los archivos (de los `limites` de quien
   *  estaba dentro); sólo lo usa el aviso de `salio-caducada`. */
  minutosSesion?: number | null;
  onEntrar: (yo: YoRespuesta) => void;
  /** El servidor dice que no hay administrador (503): otra pantalla. */
  onSinAdministrador: (mensaje: string) => void;
}

/** Usuario, contraseña y «Entrar». Los mensajes de error son los del servidor:
 *  «Usuario o contraseña incorrectos» (el mismo para cualquier motivo, a
 *  propósito) o el bloqueo con los minutos que quedan. */
export default function PantallaEntrar({
  motivo,
  usuarioSugerido,
  minutosSesion,
  onEntrar,
  onSinAdministrador,
}: Props) {
  const id = useId();
  const [usuario, setUsuario] = useState(usuarioSugerido ?? "");
  const [contrasena, setContrasena] = useState("");
  const [confiar, setConfiar] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [rechazada, setRechazada] = useState(false);
  const cajaContrasena = useRef<HTMLInputElement>(null);

  async function entrar(evento: FormEvent) {
    evento.preventDefault();
    if (enviando) return;
    if (!usuario.trim() || !contrasena) {
      setError("Escriba su usuario y su contraseña.");
      return;
    }
    setEnviando(true);
    setError(null);
    setRechazada(false);
    try {
      const yo = await apiAcceso.entrar({ usuario: usuario.trim(), contrasena, confiar });
      if (!(await cookieGuardada())) {
        setContrasena("");
        setError(NO_SE_GUARDO_LA_ENTRADA);
        cajaContrasena.current?.focus();
        setEnviando(false);
        return;
      }
      onEntrar(yo);
    } catch (fallo) {
      if (!(fallo instanceof ErrorApi)) throw fallo;
      if (fallo.codigo === "SIN_ADMINISTRADOR") {
        onSinAdministrador(fallo.message);
        return;
      }
      // La contraseña no se deja escrita tras una falla: se vuelve a teclear.
      setContrasena("");
      setError(fallo.message);
      setRechazada(fallo.codigo === "CREDENCIALES_INCORRECTAS");
      setEnviando(false);
      cajaContrasena.current?.focus();
    }
  }

  return (
    <MarcoAcceso
      titulo="Entrar"
      descripcion="Escriba el usuario y la contraseña que le dio la persona que administra la aplicación."
    >
      {motivo === "caducada" && (
        <div className="mb-5">
          <Alerta tono="aviso" titulo="Su entrada caducó; vuelva a entrar">
            Pasó un rato sin usar la aplicación. Al entrar de nuevo seguirá donde estaba, si sus
            archivos siguen en el servidor.
          </Alerta>
        </div>
      )}
      {motivo === "salio-caducada" && (
        <div className="mb-5">
          <Alerta tono="aviso" titulo="Su entrada ya había caducado">
            Sus archivos se borrarán solos del servidor{" "}
            {minutosSesion ? `en ${minutosSesion} minutos como mucho` : "en unos minutos"}. Si
            quiere borrarlos ahora, entre y dé clic en «Salir».
          </Alerta>
        </div>
      )}
      {motivo === "salio-otra" && (
        <div className="mb-5">
          <Alerta tono="info" titulo="Salió desde otra pestaña">
            La entrada es la misma en todas las pestañas de este navegador. Para seguir, vuelva a
            entrar.
          </Alerta>
        </div>
      )}
      {motivo === "salio" && (
        <div className="mb-5">
          <Alerta tono="exito" titulo="Salió de la aplicación">
            Sus archivos se borraron del servidor. Lo que ya descargó sigue en su equipo.
          </Alerta>
        </div>
      )}
      <Tarjeta>
        <form onSubmit={entrar} noValidate className="flex flex-col gap-4">
          {error && (
            <Alerta tono="error" titulo="No se pudo entrar">
              {error}
            </Alerta>
          )}
          <Campo id={`${id}-usuario`} etiqueta="Usuario">
            <input
              id={`${id}-usuario`}
              name="username"
              autoComplete="username"
              autoCapitalize="none"
              autoCorrect="off"
              spellCheck={false}
              // Si viene sugerido, lo que falta es la contraseña.
              autoFocus={!usuarioSugerido}
              maxLength={200}
              value={usuario}
              onChange={(evento) => setUsuario(evento.target.value)}
              className={`block w-full ${CLASE_CAMPO}`}
            />
          </Campo>
          <Campo id={`${id}-contrasena`} etiqueta="Contraseña">
            <input
              id={`${id}-contrasena`}
              name="password"
              type="password"
              autoComplete="current-password"
              autoFocus={Boolean(usuarioSugerido)}
              maxLength={1024}
              ref={cajaContrasena}
              aria-invalid={rechazada || undefined}
              value={contrasena}
              onChange={(evento) => {
                setContrasena(evento.target.value);
                setRechazada(false);
              }}
              className={`block w-full ${CLASE_CAMPO}`}
            />
          </Campo>
          {/* Sin el número de días: antes de entrar no hay `limites` (`yo` da
              401). Lo dice el servidor y lo muestra el registro de actividad. */}
          <label className="flex cursor-pointer items-start gap-3 text-sm">
            <input
              type="checkbox"
              checked={confiar}
              onChange={(evento) => setConfiar(evento.target.checked)}
              className="mt-0.5"
            />
            <span>
              Confiar en este navegador
              <span className="pie block">
                No volverá a pedir la contraseña aquí durante varios días, aunque cierre el
                navegador. No lo marque en una computadora compartida; «Salir» lo quita.
              </span>
            </span>
          </label>
          <Boton
            type="submit"
            cargando={enviando}
            icono={<LogIn size={15} />}
            className="mt-1 w-full"
          >
            Entrar
          </Boton>
        </form>
      </Tarjeta>
      <p className="pie mt-4 text-center text-pretty">
        ¿Olvidó la contraseña o se bloqueó la cuenta? Pida a un administrador que la restablezca.
      </p>
    </MarcoAcceso>
  );
}

/** Lo que se ve si la aplicación todavía no tiene administrador (503). */
export function PantallaSinAdministrador({
  mensaje,
  onReintentar,
}: {
  mensaje: string;
  onReintentar: () => void;
}) {
  return (
    <MarcoAcceso titulo="Todavía no se puede entrar">
      <Alerta tono="aviso" titulo="Falta el administrador">
        {mensaje}
      </Alerta>
      <p className="pie mt-4 text-pretty">
        Para quien instaló la aplicación: se crea en el servidor con el comando{" "}
        <code className="font-mono">python -m herramientas.usuarios crear-administrador</code>,
        desde la carpeta <code className="font-mono">backend</code>. Cuando esté creado, dé clic en
        «Volver a comprobar».
      </p>
      <Boton tono="secundario" onClick={onReintentar} className="mt-5">
        Volver a comprobar
      </Boton>
    </MarcoAcceso>
  );
}

/** Lo que se ve si ni siquiera se pudo preguntar quién está dentro. */
export function PantallaSinServidor({
  mensaje,
  onReintentar,
}: {
  mensaje: string;
  onReintentar: () => void;
}) {
  return (
    <MarcoAcceso titulo="No se pudo abrir la aplicación">
      <Alerta tono="error" titulo="No se pudo comprobar su entrada">
        {mensaje}
      </Alerta>
      <Boton tono="secundario" onClick={onReintentar} className="mt-5">
        Volver a intentarlo
      </Boton>
    </MarcoAcceso>
  );
}
