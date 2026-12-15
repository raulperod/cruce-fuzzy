# Confiar en este navegador

Fecha: 22-11-2026. Toca el control de acceso (`servicios/entradas.py`, `rutas/acceso.py`,
`servicios/base_datos.py`, `config.py`) y la pantalla de entrar.

## 1. Qué se pide

Lo que dijo la persona usuaria: un «navegador de confianza» para que la sesión dure una semana
sin pedir la contraseña. Precisado en la conversación:

1. Es una **casilla al entrar** («Confiar en este navegador durante 7 días»). Sin marcarla, todo
   sigue como hoy: la entrada caduca a los 30 minutos sin uso y la cookie se borra al cerrar el
   navegador.
2. El plazo es **fijo desde que se entra**: a los 7 días se pide la contraseña una vez, aunque se
   use a diario. No es «7 días sin usarla».
3. Vale también para las cuentas de **administrador**.

Lo que esto **no** cambia (dicho a la persona usuaria y aceptado):

* Desde fuera, Cloudflare Access sigue pidiendo su código de correo cada 24 horas (README,
  «Session Duration: 24 hours»). Alargarlo es un ajuste del panel, no del código (§6).
* El trabajo abierto (archivos subidos, un cruce a medias) sigue borrándose a los 30 minutos sin
  uso: la semana es para no volver a escribir la contraseña, no para conservar las sesiones de
  trabajo.

Criterio de éxito: con la casilla marcada, cerrar el navegador y volver otro día de esa semana
entra sin contraseña; al séptimo día la pide; «Salir», cambiar o restablecer la contraseña y la
baja la cortan al momento; sin la casilla, nada cambia.

Revisa la decisión ya tomada «Entrada por inactividad de 30 minutos, sin duración máxima»
(CLAUDE.md): queda como está para las entradas normales, con esta excepción pedida por la persona
usuaria.

## 2. Enfoque elegido

**A. Una columna `caduca` en la tabla `entradas`.** Una entrada de confianza guarda su fin
(entrar + `dias_navegador_confianza`) y no mira la inactividad; una normal la deja vacía y sigue
igual. Mismo código, misma cookie y mismos cortes.

Descartados:

* **B. Un segundo código «recuérdame»** que abre otra entrada cuando la de 30 minutos caduca: dos
  secretos en el navegador, otra tabla y más sitios donde equivocarse.
* **C. Subir la inactividad a 7 días para quien marque la casilla**: es el plazo «sin usarla» que
  se descartó; una cookie robada podría durar indefinidamente.

## 3. Servidor

### 3.1 Ajuste

`dias_navegador_confianza: int = 7` en `config.py` (`CRUCE_DIAS_NAVEGADOR_CONFIANZA`), mínimo 1,
máximo 30 (fuera de eso, el arranque falla con el mensaje de validación de siempre).

### 3.2 La base

`entradas` gana `caduca TEXT` (ISO en UTC, como `creada`; `NULL` en una entrada normal).

* Se añade **sin subir `user_version`** (sigue en 3), como se hizo con el índice de la versión 2:
  `abrir_base` mira `PRAGMA table_info(entradas)` y, si falta la columna, la añade con
  `ALTER TABLE entradas ADD COLUMN caduca TEXT` en la misma transacción que crea lo que falte. Con
  la base al día sólo lee (la decisión «Arrancar no escribe en la base» se mantiene).
* Por qué sin versión: así `actualizar.sh --volver` sigue pudiendo abrir la base con la versión
  anterior, que no conoce la columna y trata esas entradas como normales (30 minutos): **más
  estricto, nunca más laxo**.
* Esquema nuevo (`_ESQUEMA`): la tabla ya nace con la columna.

### 3.3 `AlmacenEntradas`

* `abrir(..., confianza: bool = False)`: con `confianza`, `caduca = ahora + dias_navegador_confianza`.
* `validar(codigo)`:
  * con `caduca`: vale mientras `ahora < caduca`, sin mirar `ultimo_uso`; al pasar, se borra como
    una caducada. `ultimo_uso` se sigue renovando con la misma regla de siempre (no cambia la
    caducidad, sirve para la pantalla de usuarios).
  * sin `caduca`: exactamente como hoy.
* `barrer()`: borra las normales caducadas por inactividad y las de confianza con `caduca`
  vencida.
* `cerrar`, `cerrar_de` y lo que ya cierra todas las entradas de una persona (salir, cambiar o
  restablecer la contraseña, baja) no cambian: cortan también las de confianza.

### 3.4 Rutas

* `PeticionEntrar` (modelo de `POST /api/acceso/entrar`) gana `confiar: bool = False` (un valor
  que no es verdadero o falso da 422 como cualquier campo mal formado).
* La cookie:
  * con `confiar`: `max_age = dias_navegador_confianza × 86 400` (y su `expires`), para que
    sobreviva a cerrar el navegador;
  * sin `confiar`: como hoy, sin `max_age` ni `expires`.
  * En los dos casos: el nombre de `nombre_cookie()` (`__Host-` con `cookie_segura`), `Path=/`,
    `HttpOnly`, `Secure` según `cookie_segura`, `SameSite=Strict`.
* `GET /api/acceso/yo`: `limites` gana `dias_navegador_confianza` (también con el control
  apagado), para que la interfaz no tenga una copia.
* `salir` borra la cookie como hoy (el `delete_cookie` ya no depende de `max_age`).

### 3.5 Registro de actividad

El apunte `ENTRADA` lleva en su detalle `confianza` (0 o 1). Se añade a `CLAVES_DETALLE` de
`ENTRADA` como cifra (no lleva datos). En la interfaz, `tipos/actividad.ts` lo muestra («en un
navegador de confianza» cuando es 1). Fail-closed como siempre: sin apunte no se entra.

## 4. Interfaz

* `acceso/PantallaEntrar.tsx`: bajo la contraseña, una casilla desmarcada, «Confiar en este
  navegador durante {N} días», con una línea: «No la marque en una computadora compartida.
  "Salir" la quita.» `N` sale de `limites.dias_navegador_confianza`; mientras no se tenga, la
  casilla no se muestra.
* `servicios/api.ts` y sus tipos: `SolicitudEntrar` lleva `confiar: boolean`.
* Lo demás no cambia: el aviso de entrada caducada, el cambio de contraseña obligatorio y los
  avisos entre pestañas (`servicios/pestanas.ts`).

## 5. Seguridad

* El riesgo nuevo es una cookie robada que valga hasta 7 días en vez de 30 minutos. Lo acotan:
  `HttpOnly` y la CSP (el script de la página no la lee), `SameSite=Strict` y el control de
  `Origin`, `__Host-`, el plazo fijo y que cualquier corte (salir, contraseña, baja) la invalida
  en el servidor al momento: la cookie sin su fila en la base no vale nada.
* En la base sólo se guarda la huella del código, como hoy.
* Es opcional y explícito: quien no marca la casilla no cambia de riesgo.

## 6. Cloudflare (documentación)

En el README, junto a «Session Duration: 24 hours», cómo subirla a una semana en el panel de
Access si se quiere que desde fuera tampoco se pida el código cada día, avisando de que alarga
también la puerta de Cloudflare para cualquier navegador que haya pasado por ella. Es decisión de
quien administra; el código no lo cambia.

## 7. Pruebas

* `test_entradas.py`: una de confianza vale sin usarse hasta justo antes de `caduca` y deja de
  valer en `caduca` (reloj simulado); una normal sigue caducando a los 30 minutos; el barrido
  borra las dos clases; `cerrar_de` (y lo que lo usa) cierra también las de confianza.
* Base (`test_usuarios.py` o el archivo que ya pruebe `abrir_base`): una base 3 sin la columna la
  recibe al abrirse, sin cambiar `user_version`; abierta otra vez, ya no escribe; una base nueva
  nace con ella.
* `test_api_acceso.py`: con `confiar`, la cookie lleva `Max-Age` de 7 días y el resto de atributos
  (`__Host-`, `HttpOnly`, `Secure`, `Strict`); sin ella, sin `Max-Age`; `salir` la borra; cambiar
  la contraseña corta la de confianza de otro navegador; `limites` trae `dias_navegador_confianza`
  (también con el control apagado); `confiar` mal formado da 422.
* `test_api_actividad_apuntes.py`: `ENTRADA` con `confianza` 0 y 1; sin apunte no se entra (503,
  sin cookie), también con la casilla.
* `config`: `dias_navegador_confianza` fuera de 1-30 se rechaza.
* En el navegador (control activado, servidor de prueba): entrar con la casilla, cerrar la
  pestaña y volver a abrir la aplicación sigue dentro; sin la casilla, pide entrar. Sin errores en
  la consola ni violaciones de la CSP.
* Al terminar: pytest, ruff, mypy y `npm run verificar`.

## 8. Documentación

* CLAUDE.md: la fila «Entrada por inactividad de 30 minutos, sin duración máxima» se amplía con la
  excepción de la casilla (plazo fijo, por qué no deslizante, la columna sin versión y por qué);
  una fila en la tabla de ajustes del control de acceso; las cifras de pruebas.
* README: el ajuste en «Configuración», la casilla en «Servidor con usuarios» y la nota de Access
  (§6).

## 9. Fuera de alcance

* Ver o revocar navegadores de confianza uno a uno desde la pantalla de usuarios: hoy «Salir»,
  restablecer la contraseña o la baja ya cortan todo.
* Conservar el trabajo abierto más de 30 minutos.
* Cambiar la configuración de Access desde el código.
