# Patrenes · PostgreSQL 15 y PostGIS 3.7

Este procedimiento mantiene el esquema 035 y el acceso HTTP privado de R2.
No habilita HTTPS. El tráfico y las cookies siguen sin cifrado de transporte.
Mantener el acceso restringido a la red interna. El cambio de TLS va por separado.
La preparación se puede repetir sin conectar la candidata a los datos activos.

## Preparación antes del corte

Trabajar desde la raíz de un checkout limpio de la revisión aprobada en el
host de destino. Usar una cuenta con acceso a Docker y lectura del HBA.
Comprobar Buildx, Compose y acceso a Docker Hub, GitHub, Debian y PyPI.
En Patrenes (Ubuntu 24.04), si falta el complemento, el administrador puede
instalarlo con `sudo apt-get install --no-install-recommends docker-buildx`.
Comprobar `docker buildx version` con la cuenta de operación.
El constructor necesita almacenamiento containerd que resuelva imágenes
locales por digest. Los identificadores se obtienen en el mismo Engine del
despliegue. No trasladar los del laboratorio.

```bash
set -eu
umask 077
op=deploy/ssalfer-r2
conf=/etc/ssalfer/produccion
bin=/usr/local/libexec/ssalfer
docker buildx version
docker compose version
git rev-parse HEAD
test -z "$(git status --porcelain)"
python3 -IB "$op/ssalfer-respaldo.py" check
docker pull "$(awk '/^    image: postgis\/postgis:/{print $2;exit}' docker-compose.yml)"
prefijo="ssalfer37-$(openssl rand -hex 8)"
trabajo=$(mktemp -d)
paquete="$trabajo/paquete"
python3 -IB "$op/preparar37.py" "$paquete" "$conf/pg_hba.produccion.conf" "$prefijo"
(cd "$paquete" && sha256sum --strict --check SHA256SUMS)
digest=$(sha256sum "$paquete/SHA256SUMS" | cut -d' ' -f1)
printf '%s %s\n' "$digest" "$prefijo"
docker compose -p ssalfer-prod --env-file "$conf/parametros.env" \
  -f "$paquete/compose/compose.patrenes.yml" config --quiet
```

La preparación construye API, frontend y proxy, comprueba versiones mínimas
de OpenSSL y Nginx, fija las cuatro imágenes, registra los volúmenes nuevos
y genera el manifiesto. El paquete contiene configuración y scripts, no los
secretos ni las capas de imágenes. No limpiar la caché ni las imágenes R2.
Guardar revisión, prefijo y digest fuera del repositorio. No ejecutar
`compose up` con el archivo de trabajo.

Comparar los cuatro archivos de `compose/` de continuidad con sus equivalentes
en `$conf/http-continuidad` y el HBA con el activo. Si difieren, detenerse.
Verificar que la IP, subred, rango e IP del proxy provienen de `parametros.env`.
La base activa debe ser `db_integracion_mq_qa`. Confirmar que el script de
respaldo vigente valida R2 y que el último respaldo se restaura sin fallos.

```bash
python3 -IB "$op/verificar-restauracion.py" "$respaldo" --ensayo37
```

Definir `respaldo` como ruta absoluta del directorio 035 completo y verificado
en /var/backups/ssalfer. El ensayo usa memoria sin red. Solo omite el permiso
de st_memcollect retirado y, en db_pruebas_alfredo, las declaraciones TIGER
comprobadas en 4.3. Si cambia ese inventario o hay datos TIGER, se interrumpe.
La base histórica conserva su esquema de 18 migraciones, no se aplica 035 allí.

## Custodia y reversión antes de activar

Un administrador debe revisar el manifiesto y los cambios, validar los hashes
independientemente e instalar la carpeta verificada como
`/srv/ssalfer/releases/<digest>/paquete`. Instalar una copia de SHA256SUMS
en `$conf/aprobadas/<digest>` como root, sin permisos de escritura para grupo
u otros. Conservar la lectura para el operador y el acceso a la carpeta.
No cambiar todavía el enlace `release` ni sobrescribir ningún paquete.

En la misma sesión de operación, después de la instalación administrativa,
usar el paquete instalado y comprobar de nuevo su contenido.

```bash
paquete="/srv/ssalfer/releases/$digest/paquete"
test "$(sha256sum "$paquete/SHA256SUMS" | cut -d' ' -f1)" = "$digest"
cmp "$paquete/SHA256SUMS" "$conf/aprobadas/$digest"
(cd "$paquete" && sha256sum --check --strict SHA256SUMS)
for archivo in default.continuidad.conf.template headers.conf proxy.conf ssalfer_http_temporal.py
do
  cmp "$paquete/compose/$archivo" "$conf/http-continuidad/$archivo"
done
cmp "$paquete/compose/pg_hba.produccion.conf" "$conf/pg_hba.produccion.conf"
anterior=$(basename "$(readlink -f "$conf/release")")
previo="/srv/ssalfer/releases/$anterior/paquete"
(cd "$previo" && sha256sum --check --strict SHA256SUMS)
cmp "$previo/compose/compose.patrenes.yml" "$conf/compose.patrenes.yml"
cmp "$previo/operacion/ssalfer-respaldo.py" "$bin/ssalfer-respaldo.py"
cmp "$previo/operacion/verificar-restauracion.py" "$bin/verificar-restauracion.py"
```

Guardar el destino de `readlink -f "$conf/release"`, los hashes de los dos
scripts de `$bin`, los IDs de las cuatro imágenes y los nombres de ambos
volúmenes R2. Comprobar que el paquete anterior contiene el Compose y los
scripts originales. Conservar `parametros.env` en su ubicación privada.
Las variables PA_NEW_*_VOLUME siguen apuntando a R2 para poder revertir.
El Compose nuevo fija los dos volúmenes candidatos por nombre.

Usar siempre esta selección para operar la aplicación instalada.

```bash
prod() {
  docker compose -p ssalfer-prod --env-file "$conf/parametros.env" \
    -f "$conf/compose.patrenes.yml" "$@"
}
```

## Ventana autorizada de la fase 4.5

1. Cerrar el tráfico entrante antes del proxy y comprobar la barrera desde
   otro equipo. Mantener la salud interna. Suspender el temporizador de
   respaldo, esperar que el servicio esté inactivo y comprobar que no existe
   una reanudación pendiente. No continuar con escritores externos.
2. Ejecutar `python3 -IB "$bin/ssalfer-respaldo.py" capture` como operador.
   El comando reanuda el backend. Mantener la barrera, detener el backend al
   terminar y verificar que no ha habido escrituras posteriores. Ante una
   diferencia, descartar el punto de corte y repetir la captura consistente.
3. Definir `respaldo` con la ruta recién generada. Verificar el respaldo con
   el verificador R2 original. Con la versión candidata, ejecutar
   `python3 -IB "$paquete/operacion/verificar-restauracion.py" "$respaldo" --preparar37 "$prefijo"`.
   Usar el paquete ya instalado y aprobado. El prefijo debe coincidir con el
   manifiesto. Exigir PASS, salida cero y retirada del contenedor. Ante fallo,
   no usar los volúmenes parciales. No se sobrescriben ni se borran.
4. Comparar tablas, secuencias, roles, geometrías, 35 migraciones, usuarios y
   referencias de documentos con la captura final. Verificar acceso de UID
   10001 a los archivos. No ejecutar el bootstrap de una instalación vacía.
   No abrir el servicio si difieren los datos.
5. Detener el resto de R2 con `prod stop`. Instalar por sustitución atómica
   el Compose aprobado y ambos scripts en sus rutas canónicas. Crear archivos
   nuevos y renombrarlos, **nunca escribir sobre los enlaces duros de R2**.
   Conservar propietario y permisos. Mantener HBA y continuidad sin cambios.
6. Ejecutar `prod config --quiet` y `prod up -d --no-build --pull never --wait`.
   Validar los cuatro contenedores, la ruta /Index.html (200), /api/proyectos
   sin sesión (401), /docs (404), el inicio de sesión y la lectura de datos.
   Como administrador ejecutar `python3 -IB "$bin/ssalfer-respaldo.py" select "$digest"`.
   El selector valida la candidata antes de cambiar el enlace.
7. Como operador, ejecutar `check` y `capture` con el script instalado y
   verificar esa captura con el verificador nuevo **sin** opciones de migración.
   Reactivar y comprobar `ssalfer-respaldo.timer`. Solo entonces reabrir el
   tráfico. Conservar la copia final R2 fuera de la rotación automática.

## Vuelta a R2 durante la ventana

Si hay errores, mantener la barrera. Antes del reemplazo basta con reanudar
los servicios R2 detenidos. Si ya se sustituyeron, ejecutar `prod stop`,
reinstalar atómicamente el Compose y los dos scripts originales desde la
versión anterior, verificar sus hashes y confirmar que `prod config --volumes`
y el modelo resuelto corresponden a los volúmenes R2 guardados. No imprimir
secretos en registros. Levantar con `prod up -d --no-build --pull never --wait`.
Seleccionar el digest anterior como administrador, ejecutar `check`, verificar
salud, acceso y datos, y reactivar el temporizador antes de abrir tráfico.
No usar `down -v`, eliminar imágenes ni reutilizar PGDATA entre versiones.

Después de admitir escrituras en 3.7, volver directamente a los volúmenes
anteriores perdería esas escrituras. Bloquear el acceso, capturar los cambios
y preparar una conciliación antes de revertir.
