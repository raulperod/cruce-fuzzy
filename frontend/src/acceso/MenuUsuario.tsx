import { ChevronDown, History, KeyRound, Loader2, LogOut, UserRound, Users } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import type { Persona } from "../tipos/acceso";

interface Props {
  persona: Persona;
  onCambiarContrasena: () => void;
  onUsuarios: () => void;
  onActividad: () => void;
  onSalir: () => void;
  /** Mientras se espera al servidor al salir: el botón no responde. */
  saliendo?: boolean;
}

/** El nombre de la persona en la cabecera, con su menú: «Cambiar la
 *  contraseña», «Usuarios» y «Actividad» (sólo administradores) y «Salir».
 *
 *  Menú de botón al estilo WAI-ARIA: se abre con clic, Enter o flecha abajo;
 *  las flechas recorren las opciones; Esc o un clic fuera lo cierran y el foco
 *  vuelve al botón. */
export default function MenuUsuario({
  persona,
  onCambiarContrasena,
  onUsuarios,
  onActividad,
  onSalir,
  saliendo = false,
}: Props) {
  const [abierto, setAbierto] = useState(false);
  const boton = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();

  useEffect(() => {
    if (!abierto) return;
    menu.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus();
    const alPulsarFuera = (evento: PointerEvent) => {
      const objetivo = evento.target as Node;
      if (!menu.current?.contains(objetivo) && !boton.current?.contains(objetivo)) {
        setAbierto(false);
      }
    };
    document.addEventListener("pointerdown", alPulsarFuera);
    return () => document.removeEventListener("pointerdown", alPulsarFuera);
  }, [abierto]);

  function cerrar(devolverFoco: boolean) {
    setAbierto(false);
    if (devolverFoco) boton.current?.focus();
  }

  function elegir(accion: () => void) {
    setAbierto(false);
    accion();
  }

  function moverFoco(paso: number) {
    const opciones = [
      ...(menu.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? []),
    ];
    if (opciones.length === 0) return;
    const actual = opciones.indexOf(document.activeElement as HTMLElement);
    const siguiente = (actual + paso + opciones.length) % opciones.length;
    opciones[siguiente].focus();
  }

  return (
    <div className="relative shrink-0">
      <button
        ref={boton}
        type="button"
        aria-haspopup="menu"
        aria-expanded={abierto}
        aria-controls={abierto ? `${id}-menu` : undefined}
        aria-label={
          saliendo ? `${persona.nombre}: saliendo…` : `${persona.nombre}: menú de su cuenta`
        }
        aria-busy={saliendo || undefined}
        disabled={saliendo}
        onClick={() => setAbierto((antes) => !antes)}
        onKeyDown={(evento) => {
          if (evento.key === "ArrowDown") {
            evento.preventDefault();
            setAbierto(true);
          }
        }}
        className="pulsable flex min-h-11 max-w-[14rem] items-center gap-1.5 rounded-(--radius-control) px-2 text-sm font-medium text-tinta hover:bg-relleno sm:min-h-9 sm:px-2.5"
      >
        <span
          aria-hidden
          className="flex size-6 shrink-0 items-center justify-center rounded-full bg-relleno text-tenue"
        >
          {saliendo ? <Loader2 size={14} className="animate-spin" /> : <UserRound size={14} />}
        </span>
        <span className="truncate max-sm:hidden">{persona.nombre}</span>
        <ChevronDown size={14} aria-hidden className="shrink-0 text-tenue" />
      </button>

      {abierto && (
        <div
          ref={menu}
          id={`${id}-menu`}
          role="menu"
          aria-label="Su cuenta"
          onKeyDown={(evento) => {
            if (evento.key === "Escape") {
              evento.preventDefault();
              cerrar(true);
            } else if (evento.key === "ArrowDown") {
              evento.preventDefault();
              moverFoco(1);
            } else if (evento.key === "ArrowUp") {
              evento.preventDefault();
              moverFoco(-1);
            } else if (evento.key === "Tab") {
              cerrar(false);
            }
          }}
          className="desplegar absolute top-full right-0 z-40 mt-1.5 w-64 rounded-xl bg-elevada p-1.5 text-tinta shadow-[0_0_0_0.5px_rgb(0_0_0/0.1),0_12px_36px_rgb(0_0_0/0.18)]"
        >
          <div className="px-2.5 pt-1.5 pb-2">
            <p className="truncate text-sm font-semibold">{persona.nombre}</p>
            <p className="pie truncate">
              <span className="font-mono">{persona.usuario}</span>
              {persona.papel === "administrador" && " · administrador"}
            </p>
          </div>
          <div role="separator" className="mx-1 my-1 h-px bg-borde" />
          <Opcion icono={<KeyRound size={15} />} onClick={() => elegir(onCambiarContrasena)}>
            Cambiar la contraseña
          </Opcion>
          {persona.papel === "administrador" && (
            <>
              <Opcion icono={<Users size={15} />} onClick={() => elegir(onUsuarios)}>
                Usuarios
              </Opcion>
              <Opcion icono={<History size={15} />} onClick={() => elegir(onActividad)}>
                Actividad
              </Opcion>
            </>
          )}
          <div role="separator" className="mx-1 my-1 h-px bg-borde" />
          <Opcion
            icono={<LogOut size={15} />}
            onClick={() => elegir(onSalir)}
            explicacion="Cierra su entrada y borra sus archivos del servidor, también los de sus otras pestañas o equipos."
          >
            Salir
          </Opcion>
        </div>
      )}
    </div>
  );
}

function Opcion({
  icono,
  onClick,
  explicacion,
  children,
}: {
  icono: ReactNode;
  onClick: () => void;
  /** Lo que conviene saber antes de hacer clic; se ve debajo y lo lee el lector. */
  explicacion?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <button
      type="button"
      role="menuitem"
      tabIndex={-1}
      onClick={onClick}
      aria-describedby={explicacion ? id : undefined}
      className="flex min-h-11 w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-relleno focus-visible:bg-relleno sm:min-h-9"
    >
      <span aria-hidden className="mt-0.5 text-tenue">
        {icono}
      </span>
      <span className="min-w-0">
        {children}
        {explicacion && (
          <span id={id} className="pie mt-0.5 block text-xs text-pretty">
            {explicacion}
          </span>
        )}
      </span>
    </button>
  );
}
