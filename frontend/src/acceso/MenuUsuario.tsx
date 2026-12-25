import { Activity, ChevronDown, History, KeyRound, Loader2, LogOut, UserRound, Users } from "lucide-react";
import { useEffect, useId, useRef, useState, type ReactNode } from "react";

import Etiqueta from "../componentes/Etiqueta";
import { plural } from "../servicios/formato";
import type { Persona } from "../tipos/acceso";

interface Props {
  persona: Persona;
  onCambiarContrasena: () => void;
  onUsuarios: () => void;
  onActividad: () => void;
  onEstado: () => void;
  /** Cuántos avisos tiene el servidor (sólo administradores). */
  avisos?: number;
  /** Al desplegar el menú, para volver a mirarlos. */
  onAbrir?: () => void;
  onSalir: () => void;
  /** Mientras se espera al servidor al salir: el botón no responde. */
  saliendo?: boolean;
}

/** El nombre de la persona en la cabecera, con su menú: «Cambiar la
 *  contraseña», «Usuarios», «Actividad» y «Estado del servidor» (sólo
 *  administradores) y «Salir».
 *
 *  Menú de botón al estilo WAI-ARIA: se abre con clic, Enter o flecha abajo;
 *  las flechas recorren las opciones (Inicio y Fin van a la primera y la última); Esc o un clic fuera lo cierran y el foco
 *  vuelve al botón. */
export default function MenuUsuario({
  persona,
  onCambiarContrasena,
  onUsuarios,
  onActividad,
  onEstado,
  avisos = 0,
  onAbrir,
  onSalir,
  saliendo = false,
}: Props) {
  const [abierto, setAbierto] = useState(false);
  const [porTeclado, setPorTeclado] = useState(false);
  const boton = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const id = useId();
  const textoAvisos = `${plural(avisos, "aviso", "avisos")} del servidor`;
  const alAbrir = useRef(onAbrir);
  useEffect(() => {
    alAbrir.current = onAbrir;
  });

  useEffect(() => {
    if (!abierto) return;
    alAbrir.current?.();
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

  function enfocarExtremo(cual: "primera" | "ultima") {
    const opciones = menu.current?.querySelectorAll<HTMLElement>("[role=menuitem]");
    if (!opciones?.length) return;
    opciones[cual === "primera" ? 0 : opciones.length - 1].focus();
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
          saliendo ? `${persona.nombre}: saliendo…` : `${persona.nombre}: menú de su cuenta${avisos ? `, ${textoAvisos}` : ""}`
        }
        aria-busy={saliendo || undefined}
        disabled={saliendo}
        onClick={(evento) => {
          setPorTeclado(evento.detail === 0); // Enter o la barra: sin ratón de por medio
          setAbierto((antes) => !antes);
        }}
        onKeyDown={(evento) => {
          if (evento.key === "ArrowDown") {
            evento.preventDefault();
            setPorTeclado(true);
            setAbierto(true);
          }
        }}
        className="pulsable flex min-h-11 max-w-[14rem] items-center gap-1.5 rounded-control px-2 text-sm font-medium text-tinta hover:bg-relleno sm:min-h-9 sm:px-2.5"
      >
        <span
          aria-hidden
          className="relative flex size-6 shrink-0 items-center justify-center rounded-full bg-relleno text-tenue"
        >
          {saliendo ? <Loader2 size={14} className="animate-spin" /> : <UserRound size={14} />}
          {avisos > 0 && (
            <span className="absolute -top-0.5 -right-0.5 size-2.5 rounded-full bg-alerta ring-2 ring-superficie" />
          )}
        </span>
        <span className="truncate max-sm:hidden">{persona.nombre}</span>
        <ChevronDown size={14} aria-hidden className="shrink-0 text-tenue" />
      </button>

      {/* Llega un momento después de entrar: se anuncia sin mover el foco. */}
      <span role="status" className="sr-only">
        {avisos > 0 && textoAvisos}
      </span>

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
            } else if (evento.key === "Home" || evento.key === "End") {
              evento.preventDefault();
              enfocarExtremo(evento.key === "Home" ? "primera" : "ultima");
            } else if (evento.key === "Tab") {
              cerrar(false);
            }
          }}
          data-teclado={porTeclado ? "si" : undefined}
          className="menu-emergente absolute top-full right-0 z-40 mt-1.5 w-64 rounded-panel bg-elevada p-1.5 text-tinta shadow-menu"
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
              <Opcion icono={<Activity size={15} />} onClick={() => elegir(onEstado)}>
                Estado del servidor
                {avisos > 0 && (
                  <span className="ml-2">
                    <Etiqueta tono="alerta">{plural(avisos, "aviso", "avisos")}</Etiqueta>
                  </span>
                )}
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
      className="flex min-h-11 w-full items-start gap-2.5 rounded-control px-2.5 py-2 text-left text-sm hover:bg-relleno focus-visible:bg-relleno sm:min-h-9"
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
