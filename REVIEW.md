# Instrucciones de revisión

Aquí una falla grave es corromper un dato oficial o dejar que alguien vea lo que no le toca. Esto es
siempre importante:

- Algo de una instalación concreta en git (IP, dominio, cuenta, ruta local): el repositorio es público.
- Escribir en una celda, fila o columna que no toca, borrar con un vacío o pisar el archivo original.
- Que una persona llegue a la sesión, los archivos o las descargas de otra, o una ruta sin control de acceso.
- Una acción que ocurre sin su apunte en el registro de actividad.
- Un valor de celda, un nombre de columna, una contraseña o una ruta del sistema en un registro o en un error.

Cómo revisar:

- Cada hallazgo lleva archivo y línea, y qué entrada lo provoca. Si no se puede señalar, no se reporta.
- Si la falla se repite en otros sitios, dilo una vez y nómbralos todos.
- Antes de proponer cambiar algo que parece raro, busca su motivo en `docs/convenciones/decisiones.md`.
- Una corrección sin la prueba que reproduce la falla es un hallazgo.
- No repitas lo que ya revisan pytest, ruff, mypy y `npm run verificar`, ni revises archivos generados
  o bloqueados (`package-lock.json`, `Cargo.lock`, `requirements-bloqueado*.txt`).
- Estilo y nombres son observaciones menores: cinco como máximo.
