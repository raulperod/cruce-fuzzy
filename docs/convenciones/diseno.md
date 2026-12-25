# Diseño: el ui-kit

Parte de las convenciones de [CLAUDE.md](../../CLAUDE.md). Léalo antes de tocar cualquier pantalla.

El ui-kit se ve vivo en <http://localhost:5173/ui-kit/> con `npm run dev`, desde `frontend/`. Usa los mismos
componentes que las páginas, así que no se queda viejo; arriba se cambia de tarea y de tema. Es sólo para
desarrollo: el build no lo incluye. Está en `frontend/ui-kit/`; los valores, en `frontend/src/index.css`, y las
piezas, en `frontend/src/componentes/`.

## La regla

Una página se arma con las piezas de abajo y los valores con nombre. Si falta algo, se añade **al kit** y desde
ahí se usa; no se escribe a mano en la página. Lo vigila `frontend/pruebas/logica/coherencia.spec.ts`, que además
mide el contraste (4,5:1) de las nueve tareas en claro y en oscuro.

## Valores

| Qué | Con nombre | Cuándo |
|---|---|---|
| Fondos | `fondo`, `superficie`, `elevada`, `relleno` | Página, tarjeta, lo que flota, un control. Nunca una tarjeta dentro de otra: dentro va `rounded-panel` con `bg-fondo` o `bg-relleno/50` |
| Texto | `tinta`, `tenue` | Lo principal y lo secundario |
| Tarea | `acento`, `acento-oscuro`, `acento-solido`, `acento-suave` | Cambian con `data-tarea`. Texto sobre relleno o sobre suave: `acento-oscuro`. Fondo con letra blanca: `acento-solido` |
| Estado | `exito`, `alerta`, `fallo` y sus `-suave` | Siempre con un icono o una palabra, nunca sólo el color |
| Tamaños | `titulo-grande`, `titular`, `text-cuerpo`, `text-sm`, `text-nota`, `pie`, `text-mini`, `cifra` | Ningún `text-[…rem]` |
| Esquinas | `rounded-control`, `-panel`, `-tarjeta`, `-dialogo` | De menor a mayor, según lo que contiene |
| Sombras | `shadow-pastilla`, `-alzada`, `-barra`, `-menu`, `-dialogo` | Sólo en lo que flota |

Una tarea nueva define sus cinco colores de acento en claro y otros cinco en oscuro, y su fila en `ASPECTO`
(`IconoTarea.tsx`).

## Piezas

| Para | Pieza |
|---|---|
| Una acción | `Boton`. Un solo `primario` por pantalla. `peligro-lleno` sólo al confirmar en un diálogo |
| Una acción con sólo un icono | `BotonIcono`, siempre con `etiqueta` |
| Un campo | `Campo` y las clases `CLASE_CAMPO` o `CLASE_CAMPO_COMPACTO` |
| Elegir entre 2 a 5 opciones cortas | `ControlSegmentado` (en el celular se vuelve un desplegable) |
| Elegir entre opciones que hay que explicar | `TarjetaOpcion` |
| Encender o apagar algo | `Interruptor`; la casilla es para marcar de una lista |
| Cargar un archivo | `ZonaCarga`, con `objeto` y su artículo: «el archivo» |
| Agrupar | `Tarjeta`; lo que casi nadie necesita, en `Plegable` |
| Decir algo importante | `Alerta`; una falla, `AvisoError`. Una aclaración de una línea es un `pie`, no una alerta |
| Un estado de una o dos palabras | `Etiqueta` |
| Un número que importa | `Cifra`; varios dentro de una tarjeta, `CifraCompacta` |
| Datos en filas | Las clases de `tabla.ts`; se desplaza el recuadro, nunca la página |
| Esperar o no encontrar nada | `Cargando` y `Vacio`, de `estados.tsx`; un trabajo largo, `BarraProgreso` |
| Confirmar lo que no tiene vuelta atrás | `Dialogo`. El botón dice lo que hará, nunca «Aceptar» |
| Un asistente | `IndicadorPasos` y lo de `Pantalla.tsx` (`EncabezadoPaso`, `BarraAcciones`, `PistaAccion`) |
| Una pantalla que no es un paso | `EncabezadoPantalla` |
| El símbolo de una tarea | `IconoTarea` |

## Movimiento

Se usa muchas veces al día: el movimiento explica de dónde sale algo y no hace esperar.

* **Nada pasa de 300 ms**: 100 al presionar, 150 al pasar el puntero o al salir, 200 al entrar, 300 lo que se
  desliza. La barra de avance es la excepción: acompaña a un trabajo, no responde a nadie.
* **Dos curvas**: `ease-salida` para casi todo y `ease-resorte` para lo que se desliza. Nunca `ease-in` ni
  `transition-all`.
* **Lo que se lanza con el teclado no se anima**, ni tampoco las filas, la paginación o los filtros.
* **Al volver a pedir datos no se vacía nada**: se deja lo anterior con la clase `recargando`, que lo atenúa si se
  tarda más de 300 ms. `Cargando` espera lo mismo antes de verse, para no parpadear.
* Se animan `transform`, `scale` y la opacidad. En Tailwind 4 `scale-*` y `translate-*` son propiedades propias:
  con `transition-[transform]` saltan de golpe; se nombra `scale` o `translate`.
* Los diálogos y menús usan transiciones y no `@keyframes`, para poder cerrarse a medio abrir.
* Con «menos movimiento» en el sistema no hay desplazamientos ni escalas: sólo fundidos.

## Antes de terminar

`npm run probar`, y mirar la pantalla en claro, en oscuro y a 375 px de ancho. `npm run capturas` guarda una
imagen de cada pantalla en las tres formas.
