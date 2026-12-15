# Lo que comparten los hooks de git del proyecto (pre-commit, commit-msg y pre-push).
#
# El repositorio es público: lo que entra en un commit queda publicado al hacer push, y
# borrarlo después no lo quita de las copias ni del historial. Estos hooks frenan el
# commit (y el push) si algo coincide con la lista de lo que nunca debe salir: IPs,
# dominios, cuentas y nombres de la instalación propia. La lista NO está en el
# repositorio (sería publicarla): vive fuera y se dice dónde con
#
#   git config cruce.listaPrivada "F:/ruta/fuera/del/repositorio/vigilar-publico.txt"
#
# Una expresión regular extendida por línea (grep -E, sin distinguir mayúsculas); las
# líneas vacías o que empiezan por # no cuentan. Sin lista no se puede hacer commit:
# falla cerrado. Al encontrar algo se dice el archivo y la línea, nunca el texto, que es
# justo lo privado.
#
# Se activan una vez por clon (README, «Antes del primer commit»):
#
#   git config core.hooksPath .githooks

# Escribe en $1 las expresiones de la lista, sin comentarios ni líneas vacías.
preparar_patrones() {
    local lista
    lista="$(git config --get cruce.listaPrivada || true)"
    if [ -z "$lista" ]; then
        echo "No está configurada la lista de lo que no debe publicarse." >&2
        echo "Indique dónde está (fuera del repositorio) y repita:" >&2
        echo '  git config cruce.listaPrivada "F:/ruta/vigilar-publico.txt"' >&2
        return 1
    fi
    if [ ! -r "$lista" ]; then
        echo "No se puede leer la lista de lo que no debe publicarse: $lista" >&2
        echo "Revise «git config cruce.listaPrivada»." >&2
        return 1
    fi
    grep -v -E '^[[:space:]]*(#|$)' "$lista" | tr -d '\r' > "$1" || true
    if [ ! -s "$1" ]; then
        echo "La lista de lo que no debe publicarse está vacía: $lista" >&2
        return 1
    fi
}

# Lee un texto por la entrada y escribe los números de línea que coinciden con algo de
# la lista $1 (nunca el texto).
lineas_privadas() {
    grep -I -n -i -E -f "$1" | cut -d: -f1 || true
}

# gitleaks, si está instalado; sus opciones van en "$@". Sin él, sólo un aviso.
pasar_gitleaks() {
    if command -v gitleaks >/dev/null 2>&1; then
        if ! gitleaks "$@" --redact --no-banner --log-level error >/dev/null 2>&1; then
            echo "gitleaks encontró algo que parece un secreto. Para ver dónde:" >&2
            echo "  gitleaks $* --redact" >&2
            return 1
        fi
    else
        echo "Aviso: gitleaks no está instalado; no se buscaron secretos con él." >&2
    fi
}
