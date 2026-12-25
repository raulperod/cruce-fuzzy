"""Punto único de configuración de la aplicación.

Todos los valores pueden sobrescribirse con variables de entorno con el
prefijo ``CRUCE_`` (por ejemplo ``CRUCE_TAMANO_MAXIMO_MB=250``) o mediante un
archivo ``.env`` situado junto a este módulo.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Ajustes(BaseSettings):
    """Parámetros de ejecución de CRUCE_FUZZY."""

    model_config = SettingsConfigDict(
        env_prefix="CRUCE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Almacenamiento temporal y sesiones -------------------------------
    directorio_temporal: Path = Path(tempfile.gettempdir()) / "cruce_fuzzy"
    minutos_expiracion_sesion: int = 30
    # Tope de sesiones abiertas a la vez, entre todos. Acota el disco que puede
    # ocupar el servicio: cada sesión guarda como mucho max_aportaciones + 1
    # archivos subidos (Unir, y Consolidar con su base), cada uno de hasta
    # tamano_maximo_mb, más su Parquet y las descargas que se generan. Con los
    # valores por defecto la cota teórica es grande (20 × 51 × 100 MB); en la
    # práctica la acota antes el disco de la máquina.
    max_sesiones_simultaneas: int = 20
    # Tope de sesiones de una misma persona (con el control de acceso activado;
    # apagado, cada sesión es su propio dueño y sólo cuenta el de arriba). Sin él,
    # una sola persona podía abrir las 20 y dejar a las demás sin trabajar. Cada
    # pestaña abre una sesión por tarea, y hay ocho: 10 da para una pestaña con
    # todas y alguna más.
    max_sesiones_por_persona: int = Field(default=10, ge=1)
    # Archivos devueltos que se pueden consolidar en una sola tanda (y archivos
    # que se pueden unir).
    max_aportaciones: int = 50
    intervalo_barrido_segundos: int = 300
    # Una descarga generada que nadie pidió (se recargó la página o se dejó de
    # esperar) se borra en el barrido pasados estos minutos desde que terminó.
    minutos_conservar_generado: int = Field(default=10, ge=1)

    # --- Límites de entrada -----------------------------------------------
    tamano_maximo_mb: int = 100
    extensiones_permitidas: frozenset[str] = frozenset({".csv", ".xlsx", ".xls"})
    # Un .xlsx es un zip: 100 MB comprimidos pueden descomprimirse en muchos GB
    # y agotar la memoria del servidor. Este es el tope de tamaño ya expandido.
    max_bytes_descomprimido: int = 1_073_741_824  # 1 GB
    # Columnas de un archivo (16 384, el máximo de Excel). En un CSV se comprueba
    # antes de leerlo, contando la cabecera: un CSV de 100 MB con una línea
    # «a,a,a,…» tendría millones de columnas y cada una cuesta memoria y tiempo.
    max_columnas_archivo: int = Field(default=16_384, ge=1)
    # Entre cuántas filas, desde la primera, se puede elegir la de los nombres de las
    # columnas (y buscarla al proponerla).
    max_filas_cabecera: int = Field(default=30, ge=1, le=1_000)
    # Lo que ocupa una hoja de un .xlsx contando las celdas vacías de en medio: la
    # última fila con algo por la última columna con algo. El lector (calamine)
    # reserva unos 32 bytes por cada una al leerla, y un libro de unos KB con una
    # celda en XFD1048576 le hacía pedir 512 GB: Rust aborta el proceso entero, sin
    # excepción que atrapar. 50 millones son unos 1,6 GB; un archivo real de 100 MB
    # no llega.
    max_area_hoja_excel: int = Field(default=50_000_000, ge=1)
    # Textos distintos que un .xlsx dice tener (``uniqueCount``): el lector reserva sitio
    # para todos al abrirlo, 24 bytes cada uno, y si no hay memoria tumba el proceso.
    max_textos_libro_excel: int = Field(default=50_000_000, ge=1)
    bytes_muestra_deteccion: int = 256 * 1024

    # --- Parámetros por defecto del cruce ---------------------------------
    umbral_por_defecto: int = 85
    algoritmo_por_defecto: str = "token_sort_ratio"
    tamano_bloque: int = 2_000

    # --- Volúmenes grandes ---------------------------------------------------
    # No hay preselección aproximada: medida, era más lenta que la comparación
    # completa y perdía coincidencias (véase el README). A partir de este número
    # de valores únicos por lado la interfaz avisa de que el cruce tardará.
    umbral_aviso_lentitud: int = 100_000

    # --- Cruzar por varios datos ------------------------------------------
    # Parejas que se completan a la vez. Con un umbral bajo pasan casi todas las de un
    # bloque (2 000 x 100 000): juntas ocuparían varios GB.
    max_parejas_por_tanda: int = Field(default=2_000_000, ge=1)
    # Un dato con pocos valores (un municipio) se compara entero una vez, en una matriz
    # de un byte por celda; por encima, sólo las parejas de textos que hagan falta.
    max_celdas_tabla_dato: int = Field(default=20_000_000, ge=0)
    # Desde cuántas parejas un grupo de la columna exacta se compara con su propia matriz;
    # los más pequeños van juntos, pareja a pareja.
    celdas_minimas_matriz: int = Field(default=2_000, ge=1)

    # --- Encontrar duplicados ---------------------------------------------
    # Más alto que el del cruce: aquí un falso duplicado cuesta más, porque
    # junta en un grupo a personas distintas del mismo archivo.
    umbral_duplicados_por_defecto: int = 90
    # Por debajo, casi todo se parece a todo: los grupos no sirven y con un
    # archivo grande un solo bloque de parejas ocupa varios GB de memoria.
    umbral_minimo_duplicados: int = 50
    # Un grupo con más filas casi siempre es un valor genérico o un umbral
    # demasiado bajo: se marca «revisar» sin comprobarlo por dentro.
    max_filas_grupo_duplicados: int = 50
    # Por debajo de estas celdas, una matriz se compara en un solo hilo: con
    # todos los núcleos, cada llamada pequeña pagaba 1,5 ms sólo en arrancar.
    celdas_minimas_paralelo: int = 100_000

    # --- Comparar dos versiones ---------------------------------------------
    # Por encima de estas celdas cambiadas, la copia marcada lleva sólo el
    # color: miles de comentarios hacen el libro lento de abrir en Excel.
    max_comentarios_marcado: int = 5_000

    # --- Unir varios archivos -------------------------------------------
    # Tope de toda copia con openpyxl (unir con formato, separar, la copia marcada,
    # la de limpiar y la de reglas: ``peso.comprobar_tope_openpyxl``, 400
    # ``DEMASIADAS_CELDAS``). openpyxl guarda cada celda en memoria; por encima, cada
    # una ofrece su salida sin formato. Medido: 1 millón de celdas de unir, unos 10 s;
    # una copia de limpiar de 2 millones, unos 2,9 GB.
    max_celdas_formato: int = 2_000_000
    # openpyxl carga **todas** las hojas del libro, no sólo la que se leyó: el tope de
    # arriba se aplica también a una estimación del libro entero, que sale de lo que
    # ocupan sus hojas descomprimidas (lo declara el zip, sin descomprimir nada) entre
    # estos bytes por celda (``peso.estimar_libro``). Medido con libros de 2 millones
    # de celdas: 25-29 bytes por celda con números de una cifra (xlsxwriter, como
    # Excel), 31-35 con openpyxl, 20-24 con celdas vacías con formato y 63-66 con
    # texto en la propia hoja; con pocas filas y columnas la referencia es más corta
    # y una vacía con formato baja a 17 (``<c r="A1" s="1"/>``). Se toma 16, por
    # debajo de todo lo medido: cuantos menos bytes por celda se supongan, más
    # celdas salen y más estricto es el tope (el error barato es rechazar de más).
    # Bajarlo rechaza más libros; subirlo deja pasar libros que podrían agotar la
    # memoria.
    bytes_minimos_por_celda: int = Field(default=16, ge=1)

    # --- Limpiar columnas ----------------------------------------------------
    # Tope de columnas por limpieza: la interfaz las muestra una a una.
    max_columnas_limpieza: int = 30
    # Lo mismo en «Revisar un archivo».
    max_columnas_revision: int = 50

    # --- Reglas de validación de datos --------------------------------------
    # Reglas por archivo, condiciones por regla de dependencia y opciones de
    # una lista desplegable: acotan el tamaño de lo que se pide y se escribe.
    max_reglas_validacion: int = 200
    max_condiciones_regla: int = 10
    max_valores_lista: int = 500
    # Valores de ejemplo que se muestran por columna en el resumen.
    ejemplos_limpieza: int = 4
    # Palabras que el Tipo Título deja en minúscula (salvo si abren el texto).
    particulas_titulo: tuple[str, ...] = ("de", "del", "la", "las", "los", "y", "e")
    # Cada cuántos cambios escritos se avisa del progreso: avisar en cada uno
    # costaría más que escribirlo, y la barra no necesita más resolución.
    intervalo_progreso_limpieza: int = 5_000

    # --- Presentación ------------------------------------------------------
    filas_vista_previa: int = 5
    filas_vista_previa_resultado: int = 20
    # Excel admite 1 048 576 filas incluyendo la cabecera.
    max_filas_excel: int = 1_048_575
    # Caracteres de cada carpeta o archivo dentro del .zip de «separar». Windows
    # no abre rutas de más de 260 caracteres, y al descomprimir se suman la
    # carpeta de descargas, la del .zip y, con dos columnas, carpeta + archivo.
    # Con 30, lo que añade el .zip al descomprimir (su carpeta, la subcarpeta y
    # el archivo) son unos 110 caracteres, y quedan unos 150 para la carpeta de
    # destino. Con 40 no bastó en un caso real, al descomprimir en una carpeta
    # profunda.
    max_caracteres_nombre_separado: int = 30

    # --- Configuraciones guardadas -----------------------------------------
    # Una columna guardada se sugiere para una del archivo nuevo si se parece
    # al menos esto (0-100) y le saca este margen a la segunda más parecida;
    # si no, se da por ausente antes que proponer una dudosa.
    umbral_sugerencia_columna: int = 80
    margen_sugerencia_columna: int = 5
    # Un archivo de configuración son nombres y opciones: con 64 KB sobra.
    max_bytes_configuracion: int = 65_536

    # --- Servicio ----------------------------------------------------------
    version: str = "1.0.0"
    # Dos colas de tareas (servicios/tareas.py): la pesada, para lo que tarda
    # segundos o minutos, y la ligera, para lo que tarda menos de unos 2 s. Un hilo
    # pesado toma de la ligera si la suya está vacía; uno ligero nunca toma un pesado.
    hilos_pesados: int = Field(default=2, ge=1)
    hilos_ligeros: int = Field(default=1, ge=1)
    # Lo que va a la cola ligera (servicios/peso.py; spec de las dos colas, §4): por
    # debajo de estas cifras, menos de unos 2 s en la PC de desarrollo. Lo que la
    # ruta no puede estimar va a la pesada. Comparaciones: únicos de A × únicos de B
    # en el cruce, n·(n−1)/2 en duplicados. Celdas: filas × columnas de la salida
    # (.xlsx de datos) o del libro (lo que se escribe con openpyxl celda a celda).
    ligero_max_comparaciones: int = Field(default=50_000_000, ge=0)
    ligero_max_celdas_xlsx: int = Field(default=500_000, ge=0)
    ligero_max_celdas_openpyxl: int = Field(default=100_000, ge=0)
    # Una copia con openpyxl de más celdas que ésta es «exclusiva»: nunca dos a la vez
    # (spec de las dos colas, §5.2). openpyxl guarda cada celda en memoria y dos libros
    # de millones de celdas juntos suman varios GB.
    celdas_exclusiva_openpyxl: int = Field(default=1_000_000, ge=1)
    origenes_cors: tuple[str, ...] = ("http://localhost:5173", "http://127.0.0.1:5173")
    # Direcciones (sin puerto) con las que se admite una petición; otra recibe 400.
    # Frena el «DNS rebinding»: una web ajena que apunta su nombre a este
    # servidor. Vacío = no se comprueba, como hasta ahora. Una IPv6 va entre
    # corchetes, como en la barra de direcciones («[::1]»): escrita sin ellos no
    # se puede separar del puerto y se ignora. Si así todos los permitidos quedan
    # vacíos, se rechaza toda petición (falla cerrado, no abierto).
    hosts_permitidos: tuple[str, ...] = ()
    nivel_log: str = "INFO"
    # Control de acceso con usuarios y contraseñas. Apagado, la aplicación se
    # comporta como siempre (sin entrar). Véase rutas/dependencias.py.
    autenticacion_activada: bool = False

    # --- Usuarios y acceso -------------------------------------------------
    # Permanente, a diferencia de directorio_temporal: aquí vive la base de
    # usuarios y nunca se barre. No se empaqueta (véase empaquetar.ps1).
    directorio_datos: Path = Path(__file__).resolve().parent / "datos"
    # --- Estado del servidor -----------------------------------------------
    # Cuándo avisa a quien administra: la parte libre del disco o de la memoria, los
    # grados (a 80-85 la Raspberry baja su velocidad), y las horas de la última copia
    # diaria (una al día, con margen para un equipo que se apaga de noche).
    aviso_parte_libre: float = Field(default=0.10, ge=0, le=1)
    aviso_temperatura: float = 80.0
    aviso_horas_sin_copia: int = Field(default=36, ge=1)
    aviso_minutos_en_cola: int = Field(default=30, ge=1)

    # Copias diarias de la base de usuarios que se conservan (herramientas.respaldo);
    # las más antiguas se borran al hacer una nueva.
    copias_base_usuarios: int = Field(default=7, ge=1)
    # Copias de antes de actualizar (``--antes-de-actualizar``) que se conservan.
    # Van aparte: las diarias no las empujan fuera, porque son las que abre la
    # versión anterior si hay que volver a ella.
    copias_antes_de_actualizar: int = Field(default=3, ge=1)
    # Copias de antes de cada ``--volver`` (``--antes-de-volver``), aparte de las
    # anteriores: volver atrás no puede empujar fuera la que abre la versión anterior.
    copias_antes_de_volver: int = Field(default=3, ge=1)
    # Sólo se desactiva al servir por HTTP plano en una red interna sin TLS.
    cookie_segura: bool = True
    minutos_inactividad_entrada: int = 30
    # Con «Confiar en este navegador» al entrar, la entrada vale estos días desde que
    # se abre, sin contar la inactividad (plazo fijo, no deslizante).
    dias_navegador_confianza: int = Field(default=7, ge=1, le=30)
    # La entrada se renueva en la base como mucho una vez en este tiempo.
    segundos_renovar_entrada: int = 60
    # Los intentos fallidos se cuentan por nombre y equipo (la IP): el bloqueo de
    # un nombre sólo frena al equipo desde el que se intentó.
    intentos_antes_de_bloquear: int = 5
    minutos_bloqueo: int = 15
    # Fallos de un mismo equipo, con cualquier nombre, en la misma ventana, tras los
    # que ese equipo queda bloqueado ``minutos_bloqueo`` para todos los nombres (sin
    # gastar scrypt). Frena a quien prueba un nombre distinto en cada intento.
    intentos_por_equipo: int = Field(default=20, ge=1)
    # Parámetros de scrypt: 64 MiB y unos 0,2 s por comprobación en la Raspberry Pi 5
    # (auditoría criptográfica de 12-2026: lo más alto que baja de 0,25 s allí; 2**17
    # tardaba 0,39). Los hashes de antes se rehacen solos al entrar.
    scrypt_n: int = 2**16
    scrypt_r: int = 8
    scrypt_p: int = 1
    # Tope de los parámetros que se aceptan de un hash *guardado*: si la base se
    # corrompe o la manipulan, un n enorme haría que cada intento de entrar
    # reservara gigas de memoria. Deben quedar por encima de los de arriba (si
    # se suben aquellos, éstos también), o nadie podría entrar.
    scrypt_n_maximo: int = 2**20
    scrypt_r_maximo: int = 32
    scrypt_p_maximo: int = 16
    longitud_minima_contrasena: int = 10
    longitud_maxima_contrasena: int = 128
    longitud_maxima_nombre: int = 80
    longitud_contrasena_temporal: int = 14
    longitud_sal: int = 16
    # Espera de SQLite si otro proceso escribe (el comando de administración).
    tiempo_espera_base_ms: int = 5_000
    # Días que se conserva el registro de actividad; lo más antiguo se purga una
    # vez al día dejando un apunte PURGA (servicios/actividad.py).
    dias_conservar_actividad: int = Field(default=730, ge=1)
    # Tope de apuntes de una descarga del registro en CSV: por encima se pide
    # afinar los filtros (413) en vez de generar un archivo enorme en memoria.
    max_filas_csv_actividad: int = Field(default=100_000, ge=1)

    @property
    def tamano_maximo_bytes(self) -> int:
        return self.tamano_maximo_mb * 1024 * 1024

    @property
    def directorio_respaldos(self) -> Path:
        """Donde ``herramientas.respaldo`` deja las copias si no se le dice otra carpeta."""
        return self.directorio_datos.parent / "respaldos"


ajustes = Ajustes()
