import { useEffect, useRef, type ReactNode } from "react";

import IconoTarea from "../componentes/IconoTarea";
import SelectorTema from "../componentes/SelectorTema";

/** El marco de las pantallas de antes de entrar (entrar, el cambio obligado,
 *  la falta de administrador): la misma cabecera que la aplicación, sin nada
 *  que hacer todavía, y una tarjeta centrada con lo único que toca. */
export default function MarcoAcceso({
  titulo,
  descripcion,
  accionCabecera,
  children,
}: {
  titulo: string;
  descripcion?: ReactNode;
  /** P. ej. «Salir» en el cambio obligado: la única salida que queda. */
  accionCabecera?: ReactNode;
  children: ReactNode;
}) {
  const encabezado = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    document.title = `${titulo} · CruceFuzzy`;
  }, [titulo]);
  useEffect(() => {
    // Quien llega con lector de pantalla oye dónde está, no el último botón.
    // Salvo si un campo ya pidió el foco (p. ej. la contraseña, con el usuario
    // ya escrito): quitárselo obligaría a hacer clic en él.
    const espera = window.setTimeout(() => {
      const enfocado = document.activeElement;
      if (enfocado && enfocado !== document.body) return;
      encabezado.current?.focus({ preventScroll: true });
    }, 0);
    return () => window.clearTimeout(espera);
  }, []);

  return (
    <div className="flex min-h-screen flex-col bg-fondo">
      <header className="material sticky top-0 z-30">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-5">
          <IconoTarea tarea="cruce" />
          <p className="mr-auto truncate text-cuerpo leading-tight font-semibold tracking-[-0.01em]">
            CruceFuzzy
          </p>
          {accionCabecera}
          <SelectorTema />
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-6xl flex-1 justify-center px-4 pt-10 pb-12 sm:px-5 sm:pt-16">
        <div className="revelar w-full max-w-sm">
          <h1 ref={encabezado} tabIndex={-1} className="titulo-1 outline-none">
            {titulo}
          </h1>
          {descripcion && (
            <p className="mt-2 text-cuerpo leading-relaxed text-pretty text-tenue">
              {descripcion}
            </p>
          )}
          <div className="mt-6">{children}</div>
        </div>
      </main>
    </div>
  );
}
