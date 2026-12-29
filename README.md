# SSALFER (Sistema de Seguimiento de Actividades de Liberación Ferroviaria) (PA)

Sistema para organizar el desarrollo y las pruebas del proyecto de liberación
de derechos de vía.

Desarrollo, QA y nuevas instalaciones usan Dockerfiles del repositorio
con imágenes base públicas fijadas por digest. El primer build requiere Internet.
La [entrega offline anterior](deploy/ssalfer-candidata/README.md) queda para
recuperación histórica. Para R2 conserva su paquete y manifiesto originales.

Para actualizar Patrenes consulta el [procedimiento de migración y reversión](deploy/ssalfer-r2/ACTUALIZACION-37.md).

## Arranque local

Necesitas Git, Docker para contenedores Linux amd64, Docker Compose 2.24.4 o
posterior, y acceso a Internet para descargar las imágenes y construir la API.
En Windows usa Docker Desktop con integración WSL2 y clona dentro del sistema de
archivos Linux, por ejemplo en ~/proyectos. En Ubuntu también puedes usar
Docker Engine con Compose y Buildx.

- [Docker Desktop y WSL2](https://docs.docker.com/desktop/features/wsl/)
- [Docker Engine en Ubuntu](https://docs.docker.com/engine/install/ubuntu/)

Desde la raíz del clon, en una instalación nueva:

```bash
docker version
docker compose version
cp -n .env.example .env
```

En `.env`, conserva `COMPOSE_FILE=compose.yaml`, configura
`POSTGRES_ADMIN_PASSWORD` y `DB_RUNTIME_PASSWORD` con valores distintos y
genera un tercer valor para `SECRET_KEY`. Ejecuta `openssl rand -hex 32` una
vez por valor. Completa `ADMIN_EMAIL`, `ADMIN_NOMBRE` y
`ADMIN_APELLIDO_PATERNO` para el acceso web. Pon entre comillas los nombres con
espacios. Mantén `.env` fuera de Git.

```bash
docker compose config --quiet
# En instalaciones existentes lee primero «Traslado desde una instalación anterior».
docker compose up --build -d --wait
```

Compose descarga PostGIS 3.7 sobre PostgreSQL 15 Debian por digest para linux/amd64.
El contenedor arranca directamente como postgres. La base local y los documentos usan
`postgres_data_dev_debian37` y `uploads_dev_debian37` respectivamente. Si ya tienes datos en Alpine, sigue la sección de
traslado antes de ejecutar el arranque. Un volumen nuevo empieza vacío.
El primer arranque de un volumen vacío aplica todas las migraciones. El primer build de la API puede
tardar mientras compila GDAL. pgAdmin es opcional. Para levantarlo, configura
`PGADMIN_DEFAULT_EMAIL` y `PGADMIN_DEFAULT_PASSWORD` y ejecuta
`docker compose --profile admin-tools up -d pgadmin`.

| Servicio | Acceso local |
| --- | --- |
| SSALFER | `http://localhost:5174/Index.html` |
| API | `http://localhost:8000/health` |
| PostgreSQL | `127.0.0.1:5433`, base `db_pruebas_alfredo`, usuario `pa_app`, contraseña `POSTGRES_ADMIN_PASSWORD` |
| pgAdmin opcional | `http://localhost:5050` |

Para consultar desde pgAdmin usa el host `db` y el puerto `5432`. También
puedes usar DBeaver desde el equipo anfitrión o abrir `psql` en Docker:

```bash
docker compose exec db psql -U pa_app -d db_pruebas_alfredo
```

En `psql` usa `\dt public.*` y consulta `public.schema_migrations`.
Si el arranque falla, ejecuta `docker compose ps` y
`docker compose logs --tail=100 db backend`.

Para recargar el backend durante el desarrollo, añade explícitamente
`-f compose.yaml -f docker-compose.dev.yml` a los comandos Compose.
El override monta el código y un directorio local para uploads.

### Cuentas de PostgreSQL locales

- **Administración.** `pa_app` es el propietario y superusuario de la instancia
  local. Úsalo para preparar el esquema, aplicar migraciones y administrar la
  base.
- **Aplicación.** `pa_runtime` usa su propia contraseña y recibe permisos de
  aplicación a través de `software_pa_app`, un rol sin inicio de sesión.
- **Consulta.** El arranque provisiona los roles de administración y de
  aplicación. Si alguien necesita acceso de solo lectura a esa instancia,
  crea un usuario personal con `CONNECT`, `USAGE` y `SELECT` sobre los
  objetos autorizados. Verifica sus permisos efectivos y usa TCP con SCRAM.
  El acceso al contenedor por Docker permite administrar la instancia mediante
  el socket local y debe reservarse a sus administradores.

### Traslado desde una instalación anterior

Conserva los volúmenes y la configuración originales. Antes de cambiar de entorno,
respalda base y documentos. Restaura una copia lógica en un proyecto aislado
y comprueba roles, extensiones, ordenación, índices, geometrías y documentos.
No montes directamente `postgres_data_dev37` de Alpine en Debian. Mantén también
los documentos separados hasta validar la restauración. El ensayo con datos
históricos sigue pendiente.

### Bootstrap del primer administrador

Antes de ejecutar `scripts/create_admin.py`, define valores propios del entorno
y expórtalos en la shell que ejecutará el comando:

```bash
ADMIN_EMAIL
ADMIN_NOMBRE
ADMIN_APELLIDO_PATERNO
ADMIN_APELLIDO_MATERNO
```

Estas variables no sensibles no se inyectan automáticamente al contenedor en
ejecución; pásalas al comando de bootstrap. La contraseña se captura por prompt
interactivo, sin eco:

El primer administrador es un bootstrap owner explícito. El servicio FastAPI
no cambia de identidad:

```bash
set -a; source .env; set +a
docker compose run --rm --no-deps \
  -e ADMIN_DATABASE_MODE=owner \
  -e POSTGRES_ADMIN_USER \
  -e POSTGRES_ADMIN_PASSWORD \
  -e ADMIN_EMAIL \
  -e ADMIN_NOMBRE \
  -e ADMIN_APELLIDO_PATERNO \
  -e ADMIN_APELLIDO_MATERNO \
  backend python scripts/create_admin.py
```

La contraseña debe tener al menos 12 caracteres e incluir mayúscula,
minúscula, número y símbolo. Para automatizaciones controladas puede pasarse
`ADMIN_PASSWORD` como variable temporal del proceso; no la dejes persistente en
archivos compartidos, historial de shell, logs ni capturas. El script rechaza
placeholders y no contiene una contraseña predeterminada.

## QA aislado desde código

Usa la misma receta de PostgreSQL 15/PostGIS 3.7 que en desarrollo.

Estos ejemplos de construcción, arranque y comprobación son exclusivamente para
un daemon/VM desechable previamente autorizado, con DB, uploads, red, puertos y
credenciales propios. No son instrucciones para patrenes ni para una base activa
del desarrollador. La fase de retiro local de React solo valida estáticamente;
no autoriza ejecutar los comandos de arranque de esta sección ni los de DB de
las secciones siguientes.

La opción preferida para QA funcional es una VM aislada donde residan tanto el
repositorio como su Docker Engine. Ejecutar Compose y las pruebas HTTP desde
esa misma VM, con todos los recursos de QA desechables dentro de ella.

Un Docker context remoto solo selecciona el daemon; no garantiza aislamiento de
rutas, bind mounts ni puertos. Los orígenes de los bind mounts deben existir en
el host del daemon, en las rutas que Compose resuelva; el contexto no transfiere
esos directorios. Los puertos publicados en `127.0.0.1` pertenecen al host del
daemon, no al equipo cliente. Ejecutar las comprobaciones HTTP desde una
ubicación con acceso al servicio: para esos puertos, desde el propio host del
daemon o mediante un acceso QA explícitamente autorizado y verificado. Un
`curl localhost` desde el cliente del contexto remoto no comprueba ese servicio.

Prepara un archivo `.env.qa` nuevo con valores sintéticos propios del entorno,
sin copiar secretos de un despliegue. `.env.qa` está excluido de Git por la regla
`.env.*` de `.gitignore`; comprobarlo con `git check-ignore -v -- .env.qa` antes
de preparar el archivo. Define `CORS_ORIGINS=http://localhost:5174`
y `SSALFER_HOST_PORT=5174`. `http://localhost:5174` y
`http://127.0.0.1:5174` son orígenes distintos: CORS/CSRF deben reflejar exactamente
la URL usada en el navegador (esquema, host y puerto), incluso detrás del proxy.
No se cambian cookies ni protecciones CSRF.

Se conservan deliberadamente dos fallbacks históricos `5173`: el de
`CORS_ORIGINS` del backend en `docker-compose.yml` y el de `backend/app/config.py`.
No son la configuración de SSALFER; proporciona `CORS_ORIGINS` explícitamente.

Dentro de la VM, en Bash/Zsh, verificar que `QA_DOCKER_CONTEXT` identifica el
contexto local de su Docker Engine exclusivo y usar siempre la misma selección
explícita. El nombre de proyecto por sí solo no
prueba aislamiento del daemon ni de los binds:

```bash
# QA_DOCKER_CONTEXT debe identificar el contexto local del Engine de la VM QA.
dcqa() {
  docker --context "${QA_DOCKER_CONTEXT:?Define el contexto QA exclusivo}" compose \
    --env-file .env.qa --project-name software-pa-qa \
    -f docker-compose.yml -f docker-compose.dev.yml \
    -f docker-compose.ssalfer.yml "$@"
}
dcqa config --quiet
# Solo en ese entorno nuevo y autorizado: preparar db según MIGRACIONES.md.
dcqa up -d --wait db
# Tras tener db saludable y los prerrequisitos de la instalación resueltos:
dcqa build backend frontend_ssalfer
dcqa up -d --no-deps backend
# Esperar a que backend esté saludable antes de iniciar Nginx.
dcqa up -d --no-deps frontend_ssalfer
# pgAdmin es opcional y se inicia por nombre, si hace falta.
dcqa ps
```

`docker-compose.dev.yml` proporciona `--reload` y binds de backend,
incluido `./backend/uploads:/app/uploads`. El hot reload solo aplica al backend;
SSALFER se empaqueta como estáticos en Nginx, sin servidor Vite ni bind de fuentes.
Selecciona el override de desarrollo con `-f docker-compose.dev.yml`.

Servicios locales (si se han iniciado en el QA autorizado):

- SSALFER: <http://localhost:5174/Index.html>
- API y documentación: <http://localhost:8000/docs>
- PgAdmin, si se inicia: <http://localhost:5050>
- PostgreSQL para herramientas locales: `localhost:5433`

Los puertos versionados se publican en `127.0.0.1`; cualquier cambio de puerto
QA requiere revisar también el origen exacto. El Nginx oficial reenvía `/api/`
a FastAPI; Live Server sin ese proxy no reproduce esta instalación.

## Nuevas instalaciones desde código

Usa un nombre de proyecto nuevo y exclusivo para no mezclar documentos o
redes con instalaciones anteriores. La base usa el volumen
`postgres_data_pg15_debian37`. Un volumen vacío inicializa otra base y no
migra datos. No uses estos comandos para actualizar una instalación existente.

En un host nuevo con su propio `.env`, `PUBLIC_HOST`, credenciales únicas y
certificados ya provisionados, valida y construye los cuatro servicios.

```bash
dcnew() {
  docker compose -p ssalfer-nuevo -f docker-compose.yml \
    -f docker-compose.ssalfer.yml -f docker-compose.prod.yml "$@"
}
dcnew config --quiet
dcnew pull db
dcnew build backend frontend_ssalfer tls_proxy
```

Tras validar TLS y los volúmenes, el arranque de una instalación vacía es
`dcnew up -d --no-build --pull never --wait`. Antes de trasladar datos históricos
ensaya una restauración lógica en QA. Revisa el uso de
`postgis_tiger_geocoder` (ausente en PostGIS 3.7), roles, permisos de la migración
033, ordenación e índices, geometrías y documentos. No reutilices PGDATA de otra instalación.
El verificador de restauración R2 sigue destinado exclusivamente a esa versión.

La selección explícita, en orden, es `docker-compose.yml`,
`docker-compose.ssalfer.yml` y `docker-compose.prod.yml`. Incluye SSALFER y un
proxy HTTPS; ejecuta backend con UID 10001, dos workers y sin reload, con
`APP_ENV=production`, cookies `Secure` y origen `https://PUBLIC_HOST`. Requiere
Compose >= 2.24.4. Sólo el proxy publica puertos; backend, DB y pgAdmin no los
publican. Revisar [certificados, almacenamiento y capacidad](deploy/tls/README.md).
No combinar `override` con `prod`. Validar esta selección con `config` no arranca
servicios. Su ejecución requiere QA HTTPS real compatible con cookies Secure;
el despliegue productivo y TLS quedan fuera de esta fase. Ver
[frontend-ssalfer/DEPLOY.md](frontend-ssalfer/DEPLOY.md).

## Base de datos, migraciones y datos iniciales

Una instalación vacía aplica directamente
`backend/db/migrations/001_baseline_v1.sql`. El baseline crea PostGIS, la
estructura base de tablas de dominio y soporte (52 tablas físicas iniciales),
constraints, funciones, triggers, índices, cuatro vistas de SOFTWARE-PA y
catálogos estructurales. No contiene `bien_afectado` ni columnas o
sincronizaciones exclusivamente legacy.

`backend/db/init/001_bootstrap_roles.sh` provisiona por variables de entorno
el rol `software_pa_app` y el LOGIN runtime. Después,
`backend/db/init/002_apply_migrations.sh` invoca el runner con checksum. Las
contraseñas no forman parte del SQL.

La secuencia exacta, las comprobaciones para bases existentes y los comandos de
respaldo están documentados en [docs/MIGRACIONES.md](docs/MIGRACIONES.md).

En desarrollo, después del arranque local y de crear el administrador,
puedes cargar el catálogo territorial. El fixture requiere un administrador
activo para su auditoría.

```bash
docker compose exec -T db sh -lc \
  'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f -' \
  < backend/db/fixtures/001_catalogo_territorial_inegi.sql
```

En un volumen existente, el contenedor conserva las contraseñas y el esquema.
Para aplicar migraciones pendientes, usa el runner y el procedimiento de
respaldo de [MIGRACIONES.md](docs/MIGRACIONES.md).

`schema_migrations` registra `001`, el nombre `baseline_v1` y el SHA-256
del archivo. Las migraciones nuevas comienzan en `002`; el runner rechaza una
migración aplicada si su archivo fue modificado.

### Catálogo nacional RAN en cada servidor

Git incluye el dataset aprobado en `backend/db/fixtures/catalogo_nucleos_ran.csv`,
su manifiesto de integridad y el crosswalk RAN→INEGI. Son **32,278 claves externas**;
no incluye los 51 registros sintéticos QA/GIS adicionales de la base de pruebas.
No hace falta copiar `software_pa_test`, copiar un CSV manualmente ni acceder a
`fuentes_locales/`. Las migraciones crean estructura; el importador sincroniza
este dataset maestro por separado. No existe una migración 029 para esta carga.

Prerrequisitos: DB destino explícita en la configuración, migraciones hasta 028,
administrador activo creado con el bootstrap existente y catálogo territorial
cargado **después** de ese administrador. En un volumen existente ejecutar el
runner oficial; el init de PostgreSQL no se repite. Ver
[MIGRACIONES](docs/MIGRACIONES.md) y [fixtures](backend/db/fixtures/README.md).

Después de actualizar el servidor, ejecutar desde la raíz del repositorio:

```bash
git pull --ff-only
# Valores reales propios de este servidor; DB_NAME en .env debe apuntar al destino.
TARGET_DATABASE="nombre_real_de_la_base"
IMPORT_ACTOR_EMAIL="correo_del_administrador_activo"
docker compose -f docker-compose.yml -f docker-compose.ssalfer.yml -f docker-compose.prod.yml build backend

# Siempre revisar el plan primero. No escribe en PostgreSQL.
docker compose -f docker-compose.yml -f docker-compose.ssalfer.yml -f docker-compose.prod.yml run --rm --no-deps \
  backend bash scripts/sync_catalogo_ran.sh \
  --expected-database "$TARGET_DATABASE"

# Autorización explícita de la carga; resuelve el ID del actor en esta misma DB.
docker compose -f docker-compose.yml -f docker-compose.ssalfer.yml -f docker-compose.prod.yml run --rm --no-deps \
  backend bash scripts/sync_catalogo_ran.sh \
  --expected-database "$TARGET_DATABASE" \
  --actor-email "$IMPORT_ACTOR_EMAIL" --apply

docker compose -f docker-compose.yml -f docker-compose.ssalfer.yml -f docker-compose.prod.yml up -d --no-deps backend
# El backend productivo no publica un puerto local.
docker compose -f docker-compose.yml -f docker-compose.ssalfer.yml -f docker-compose.prod.yml \
  exec -T backend python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health').read().decode())"
```

Con todas las migraciones de esta rama aplicadas, `/health` debe devolver
`{"status":"ok","schema":37}`. La entrega de Patrenes en `deploy/ssalfer-r2/`
está fijada al esquema 035 y tiene su propio procedimiento de actualización.
Con una sesión autenticada, comprueba `GET /api/catalogos/nucleos?limit=20`
y un filtro territorial conocido. Compara con SQL si es necesario.
El endpoint conserva su autenticación y sus cuatro roles.
En desarrollo usar consistentemente la configuración Compose de desarrollo.

También puede ejecutarse directamente en un entorno Python con `psycopg2` y
conexión configurada mediante `DB_*` o `DATABASE_URL`:

```bash
./backend/scripts/sync_catalogo_ran.sh \
  --expected-database "$TARGET_DATABASE" \
  --actor-email "$IMPORT_ACTOR_EMAIL" --apply
```

El script verifica manifiesto, bytes, conteos, crosswalk y base real antes de
importar. Si `DATABASE_URL` contradice las variables `DB_*`, aborta. Sin `--apply`
sólo informa el plan. Con cero altas/cambios informa
`CATALOGO RAN YA SINCRONIZADO` y omite apply. Después de escribir exige otro dry-run
sin altas/cambios y verifica cobertura de todas las claves del CSV.
No borra registros adicionales ni reactiva bajas administrativas. Informa por
separado cobertura, claves activas del dataset y claves extra; el conteo global
de `nucleo_agrario` puede ser mayor que 32,278.

Los datos de prueba son opcionales y deben cargarse después del administrador:

```bash
SEED_OBJECTIVE_CONFIRM=1 docker compose exec \
  -e SEED_OBJECTIVE_CONFIRM backend python scripts/seed_objective_demo.py
```

Las credenciales no se documentan en el repositorio. PgAdmin y PostgreSQL usan
los valores definidos localmente en `.env`. `backend/db/seed.sql` ya no crea
usuarios; requiere que exista un administrador activo para registrar la
auditoría de los datos semilla.

La autenticación web usa una sesión opaca en cookie HttpOnly y protección
CSRF; el frontend no guarda credenciales en `localStorage` y el backend no
acepta bearer/JWT como mecanismo de aplicación. En producción define
`APP_ENV=production`, `AUTH_COOKIE_SECURE=true` y un `CORS_ORIGINS` HTTPS
exacto del ambiente.

### Pruebas backend autenticadas

La suite de backend necesita credenciales de un administrador activo en una
base aislada de pruebas. No uses credenciales productivas ni las guardes en el
repositorio:

```bash
export TEST_ADMIN_EMAIL="<admin_de_pruebas>"
export TEST_ADMIN_PASSWORD="<password_de_pruebas>"
docker compose exec \
  -e TEST_ADMIN_EMAIL="$TEST_ADMIN_EMAIL" \
  -e TEST_ADMIN_PASSWORD="$TEST_ADMIN_PASSWORD" \
  backend python -m pytest -v
```

Si la base de pruebas no tiene administrador, créalo primero con
`scripts/create_admin.py` usando valores propios del entorno. La contraseña
debe cumplir la política mínima y no puede ser un placeholder.

## Operación dirigida en QA aislado

Usar la función `dcqa` y el entorno exclusivo definidos arriba; estos comandos
no aplican a patrenes. Revisar estado y logs por servicio:

```bash
dcqa ps
dcqa logs --tail=100 backend frontend_ssalfer
# Tras cambiar los estáticos, reconstruir y recrear solo SSALFER:
dcqa build frontend_ssalfer
dcqa up -d --no-deps frontend_ssalfer
# Si se autoriza por separado actualizar backend en ese QA:
dcqa build backend
dcqa up -d --no-deps backend
```

Un `restart` no actualiza las variables con las que se creó un contenedor ni
reconstruye archivos empaquetados. No usar arranques/reconstrucciones generales,
limpieza de huérfanos o eliminación de volúmenes para este retiro. Quitar React
del código no retira un contenedor ya existente: su tratamiento en un servidor
requiere inventario y autorización independiente.

## Comprobaciones en QA aislado

Ejecutar desde la misma VM QA, solo con los puertos verificados del entorno
exclusivo (los siguientes ejemplos usan los valores predeterminados). Si se usa
un contexto remoto, respetar las condiciones de acceso HTTP indicadas arriba:

```bash
dcqa ps
dcqa logs --tail=100 backend frontend_ssalfer
curl --fail http://localhost:8000/health
curl --fail http://localhost:5174/health
curl --fail http://localhost:5174/Index.html
```

`/health` de Nginx solo devuelve un estado estático; no comprueba FastAPI ni DB.
El healthcheck de backend consulta su propio `/health`. SSALFER espera backend
saludable al iniciar, pero su overlay no define un healthcheck de contenedor.
Probar `/api/`, login, permisos y flujos en navegador es una comprobación aparte;
incluso un GET autenticado puede actualizar la actividad de sesión en DB.

## Documentación del proyecto

La documentación técnica y funcional canónica reside en el directorio [`docs/`](docs/README.md):

- [Índice y precedencia documental](docs/README.md)
- [Modelo funcional objetivo](docs/MODELO_FUNCIONAL.md)
- [Fuentes y cobertura Excel](docs/FUENTES_Y_COBERTURA_EXCEL.md)
- [Arquitectura del sistema](docs/ARQUITECTURA.md)
- [Diccionario de datos](docs/DICCIONARIO_DATOS.md)
- [Gestión de migraciones](docs/MIGRACIONES.md)
- [Contrato de API](docs/API.md)
- [Especificación OpenAPI 3.1.0](docs/openapi.json)

## Reglas de colaboración

- No trabajar directamente en la rama `main`.
- Crear una rama por tarea, por ejemplo `feature/nombre-tarea`.
- Usar commits descriptivos (`feat:`, `fix:`, `docs:`, entre otros).
- Mantener la documentación canónica en `docs/` sincronizada con el código.

## Autores

- Jonathan Ponce
- Alfredo Cruz
