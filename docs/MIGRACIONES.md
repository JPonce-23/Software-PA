# Gestión de Migraciones de Base de Datos — SOFTWARE-PA

> **Autoridad:** Documentación canónica del versionado del esquema de base de datos en PostgreSQL 15 / PostGIS.  
> **Esquema ejecutable vigente:** **035** (`GET /health` reporta el máximo registrado en `schema_migrations` de cada base; su disponibilidad en el repositorio no significa despliegue).
> **B-04:** La 027 permite `actividad_campo` como objetivo documental directo.
> **B-03:** La 028 incorpora clasificación documental controlada y conserva el texto legado sin backfill.

---

## 1. Principios de Operación y Versionado

1. **Secuencia lineal e inmutable:**  
   Las migraciones se ejecutan de manera ascendente mediante archivos `NNN_*.sql`. Toda migración aplicada es inmutable. La adopción excepcional de linaje descrita al final conserva los originales y cambia únicamente metadatos de versión; no autoriza modificaciones funcionales.
2. **Verificación de integridad por Checksum:**  
   El runner oficial (`backend/scripts/run_migrations.sh`) calcula el hash criptográfico SHA-256 de cada archivo `.sql`. Si un archivo ya registrado en `public.schema_migrations` sufre alteraciones en su contenido, el proceso de arranque se detiene de inmediato con error.
3. **Evolución Forward-Only:**  
   Cualquier corrección, ajuste o extensión debe implementarse exclusivamente a través de una **nueva migración incremental hacia adelante** posterior a la versión aplicada. Conserva intactos los archivos históricos ya aplicados. La 025 conserva el contenido funcional del antiguo 024 GIS; su adopción excepcional se documenta abajo y se aplicó únicamente en `software_pa_test`.
4. **Instalación limpia:**  
   En una base de datos vacía, la ejecución de las migraciones inicia directamente en `001_baseline_v1.sql` y avanza secuencialmente hasta `035_endurecer_auditoria_search_path.sql`. Los archivos preliminares anteriores a baseline v1 no se reproducen ni forman parte del árbol de migraciones.

---

## 2. Inventario Canónico de Migraciones Vigentes (001–035)

| Versión | Archivo SQL | Checksum SHA-256 Verificado | Propósito y Contenido Principal |
|---|---|---|---|
| **001** | `001_baseline_v1.sql` | `242ffc787beb2886d36b6fb3031c25a8baddd23ce669e78488672e274c4ad7c7` | **Baseline canónico inmutable.** Instala extensión PostGIS, estructura base de tablas de dominio y soporte (52 tablas físicas iniciales y 4 vistas), constraints, funciones de autenticación/auditoría, roles de aplicación y catálogos semilla. |
| **002** | `002_cierre_fuentes_excel.sql` | `ef1165711cc6054f26921062fd4e8202ce3dc0f7623ddb8f7eac1daa8639577e` | Cierre de fuentes Excel, definición de ciclos operativos de COP, estatus de expediente y checklist documental. |
| **003** | `003_reporting_fuentes_excel.sql` | `807279889979c3e7d55e849738f2361483e8e20810614f068515e8f95aa053ba` | Estructuras de reporting periódico y compatibilidad dimensional con tableros gerenciales. |
| **004** | `004_seguimiento_funcional_excel.sql` | `7c1a470e2429b6ec6ff3bc003ae9e3324ce3d552a984904760d0deb57381de12` | Módulo de seguimiento funcional (`seguimiento_evento`), catálogos de tipos de evento y motivos, estados documentales `parcial` y `pendiente_validacion`, y requisitos documentales opcionales. |
| **005** | `005_reporting_cierre_excel.sql` | `a35faa802c5f43a3c906aae6c62b5bac4ef842f610e87a178a2e8524ed494c76` | Arquitectura de lectura en dos capas: `vw_hito_seguimiento` (deduplicación canónica en origen), `vw_reporte_avance_periodo` (15 columnas con filtros dimensionales) y `vw_dashboard_kpi` (agregación anual). |
| **006** | `006_ajustes_reporting_post_auditoria.sql` | `e1a603fd2015615671c0cd072a0a795f50e92e8c21e838f26d88abec25dddee4` | Ajustes forward-only post auditoría: asamblea ordinaria con tipo COP propio, desacoplamiento del indicador de retiro de fondos, validación estricta de la cadena de 4 oficios FIFONAFE y vista `vw_reporte_snapshot_actual`. |
| **007** | `007_convenios_impactos_precision.sql` | `adabd7775fb8165a1db8be04a93e7971fe207e745b410c57eb6fc76cc3a7e4f7` | Precisión de hasta 7 decimales en superficies de afectación, trazabilidad de montos e impactos, y vista de cobertura. |
| **008** | `008_fifonafe_evolucion_forward_only.sql` | `95bf328f18112933481488c59763df6a6467d8fd3db354bb7e5465c727c8f012` | Evolución formal de FIFONAFE: soporte para intervinientes, acreditación de integrantes ORV y preservación de trámites versión 1. |
| **009** | `009_bitacora_append_only.sql` | `ef85729089cc0b5d3905169f87abd343a34473f7cb97717ff98b710b49f991bc` | Bitácora append-only con trigger `SECURITY DEFINER` e inmutabilidad estricta de registros de cambios. |
| **010** | `010_credenciales_auditoria.sql` | `5673767c9a24325a17ac323ed8fbfce5241dd205fd41ffccfee644709c6c6668` | Fortalecimiento de auditoría de acceso y control de credenciales. |
| **011** | `011_auditoria_actor_update.sql` | `f28b2705694fb8a011f943a81376c687cba380474aa37cbad31cc524e010df5d` | Auditoría obligatoria de actor en operaciones `UPDATE` que no proceden de scripts del sistema. |
| **012** | `012_correccion_snapshot_tuc_triestado.sql` | `c76d2d2af326a23427ae1aaf7358fdbc62faf31d91380758f744e8c8d72a7c01` | Semántica triestado para tierras de uso común en `vw_reporte_snapshot_actual`: `afecta_tuc = false` sólo cuenta en no afecta TUC si `tuc_revision_pendiente = false`; `NULL` nunca equivale a false ni a cero. |
| **013** | `013_pagos_en_reporting.sql` | `315194e6daa7b8bffd27c8d678b6e86c0486eaf851f58aba3722e90e19a37eef` | Representación canónica de pagos en reporting (`vw_hito_seguimiento`, `vw_reporte_avance_periodo`, `vw_dashboard_kpi`) a través de la cadena `Pago → Indemnizacion → Afectacion → ProyectoNucleo → Proyecto`. |
| **014** | `014_convenios_colectivos_por_destino.sql` | `0ac8df3e32cc5bb7a103a314160fa4b6b392d9e5e041af3aaa74c0cda9aeceab` | Read-model `vw_convenio_colectivo_destino` con granularidad `id_convenio + destino_superficie`. Separa superficie física de superficie declarada y establece que `monto_declarado` es un atributo **NO ADITIVO**. |
| **015** | `015_exclusion_proyectos_inactivos.sql` | `4e5d7fa8926f8026923146d3a0695d933bb43e9bb5f8c71ef8f9ecd9bae4b422` | Corrección forward-only de read-models para excluir estrictamente proyectos con `activo IS NOT TRUE` de `vw_reporte_snapshot_actual`, `vw_hito_seguimiento`, `vw_reporte_avance_periodo`, `vw_dashboard_kpi` y `vw_convenio_colectivo_destino`. |
| **016** | `016_normalizacion_convenio_superficie_adicional.sql` | `246eb8247d1f3256e40453afa5f5d13d09586d90f0d3e599680ed8865160c810` | Normaliza la representación de convenios y superficies adicionales. |
| **017** | `017_normalizar_contexto_asamblea_adicional.sql` | `7fe91d37c1724291f0bf3fa47ba58d6afff8c062e6c44d527b14ea025fa36282` | Normaliza el contexto de asambleas relacionadas con superficies adicionales. |
| **018** | `018_orv_persona_ciclo_vida.sql` | `2fb5676b52d902b636b3941490ea71a8044a791764b2913a18b6a905d9ddfea3` | Formaliza el ciclo de vida de integrantes ORV y protege las relaciones activas de personas. |
| **019** | `019_catalogo_nucleos_ran.sql` | `6769168eb11b2773b4e8e42f9409ccbbfbe986984f69895a562fe17c29f03b04` | Convierte la coincidencia municipio/tenencia/nombre en índice de búsqueda no único y establece la identidad externa única `fuente_datos + id_nucleo_fuente`; exige procedencia completa para filas RAN/PHINA. No carga el CSV ni altera `ProyectoNucleo`. |
| **020** | `020_auditoria_heartbeat_sesion.sql` | `cfa4dadb2e8b5bb9b8cddddf617c34132380ad49a660de9037de43850263f4c8` | Canónico de backend-logica: omite heartbeat de sesión tras validar actor; conserva expiración correlacionada, auditoría de cambios simultáneos y redacción de secretos. |
| **021** | `021_derecho_via_proyecto.sql` | `c759eaab96a7ed88679fd5fa288504b4bdf36724479d82e155044a572da90d4e` | Crea el DDV poligonal `MULTIPOLYGON` 4326 por proyecto, con versiones históricas, una sola versión `es_vigente`, auditoría y baja lógica. Conserva `trazo_proyecto` como legacy. |
| **022** | `022_importacion_ddv_gpkg.sql` | `40e988e06f7f211995ea62456ee7fc64e951fabd2ff14609f155de968171d58f` | Amplía el staging a `derecho_via_proyecto`, exige GPKG sin mapeo para este objetivo y valida el destino DDV por proyecto; conserva los objetivos legacy. |
| **023** | `023_importacion_nucleos_gpkg.sql` | `ede1ea43947cec0f9f9ba433319d69de21847c892985adbd03feed80ef0f051b` | Habilita `nucleo_agrario_gpkg` como objetivo de staging distinto del legacy, exige GPKG sin mapeo y valida que el destino sea un núcleo RAN activo vinculado activamente al proyecto. |
| **024** | `024_importacion_parcelas_gpkg.sql` | `15f36ea78a591aeb0f587a84e7e2bddb21f53de455d80daaf8532422796bc2d6` | Habilita `parcela_gpkg` como objetivo de staging separado del legacy, exige GPKG sin mapeo y valida que el destino sea una parcela activa de un núcleo RAN activo vinculado al proyecto. No altera el índice de identidad parcelaria. |
| **025** | `025_conciliacion_gis_proyecto.sql` | `8338aace95845761acf0f9b675064ca25a6b0da2117013178ed060f260ec372a` | Conciliación explícita contra destinos administrativos del proyecto; geometrías por proyecto, candidatos y decisiones auditadas; CRS configurable, trazabilidad WKB/Z e idempotencia por pipeline/CRS. Conserva las geometrías globales legacy y no crea entidades administrativas. |
| **026** | `026_historia_cambios_gis.sql` | `6615a137655abbb2a6ea2620d7c8b5013f07d6fcdd81aae4270a4551904ea3fd` | Ciclos históricos, reconciliación tardía, alcance de entregas, revisiones técnicas y decisiones append-only; sin efectos administrativos automáticos. |
| **027** | `027_actividad_campo_objetivo_documental.sql` | `d5371660b3d0f6a257bcdffe453feb72984b225d24804991e6b4cf7c1ce68665` | Añade únicamente `actividad_campo` a `chk_documento_vinculo_tipo`, preservando sus 22 tipos anteriores. No modifica datos ni el contrato de `ExpedienteRequisito`. |
| **028** | `028_catalogo_tipo_documento.sql` | `1395d96c59af2fe2192598af13bd5e4f88ca675d4d35e9ba4f19d25cfc7bc845` | Catálogo documental V1 de 27 opciones y FK nullable en Documento; conserva texto legado y todos los históricos sin backfill. Protege OTRO, tipos inactivos, inmutabilidad de código y baja lógica. |
| **029** | `029_diagnosticos_conciliacion_gis.sql` | `284f8a26fc5d1215f21055657a5171431d1df4ee8d0151dc58071e38731e9716` | JSONB nullable informativo por resultado GIS, sin backfill; check del sobre V1 e índice de lectura por feature. Conserva matching, permisos y triggers inmutables. |
| **030** | `030_rbac_gis_revisiones.sql` | `aa8f3f568b3abb42751202301b980d9e5dda15db2d7070c661648445e050423d` | Modos de revisión GIS y sus permisos. |
| **031** | `031_operaciones_documentales.sql` | `ca02cb3c6298e2fe5cef9ff80800414c56ce1684a0fe27c5c9fb12d1ec149d35` | Registro y coordinación de operaciones documentales. |
| **032** | `032_recuperacion_documental_controlada.sql` | `8bc71bb758acad025e5659d2581e0de978b9de17f16bf00c755f19e01bb6fbed` | Recuperación controlada de operaciones documentales. |
| **033** | `033_restringir_flatgeobuf.sql` | `4a5ec77cbbd5a8a739ebb359a529bc19d4d048f89c6fef6d4ff4b8551be34e1f` | Restringe los decodificadores FlatGeobuf. |
| **034** | `034_seguimiento_fifonafe_etiquetas.sql` | `75e07a23e96da26d1a93a5ed90e9a3ad3990a58adc878b50ff9476f659bd1aef` | Seguimiento FIFONAFE y etiquetas por convenio. |
| **035** | `035_endurecer_auditoria_search_path.sql` | `6e2390b77293cd6be13f8da0d1ae3bfe2f5181afb4deee033b6ba7036d73d4ee` | Fija el search_path y las referencias de la función de auditoría. |

---

## 3. Procedimiento de Ejecución y Aplicación

### Catálogo RAN: sincronización de datos después del esquema

Las migraciones hasta 035 instalan estructura y catálogos estructurales, pero no
cargan el dataset nacional RAN. B-06 distribuye el CSV aprobado, su manifiesto y
crosswalk bajo `backend/db/fixtures/`; B-06 no añade migraciones ni cambia 001–028.
La 029 corresponde exclusivamente a diagnósticos de conciliación GIS.

Orden de una instalación limpia: provisionar PostgreSQL/runtime, ejecutar el
runner canónico, verificar ledger/schema 035, crear administrador con el bootstrap
owner, cargar el fixture territorial y sincronizar RAN. El fixture territorial
requiere que el administrador exista. En una base existente comprobar esos
prerrequisitos; el init de PostgreSQL no sustituye la ejecución del runner.

Después de `git pull --ff-only` y de construir la imagen del nuevo código, con
PostgreSQL disponible y configuración de producción consistente:

```bash
TARGET_DATABASE="nombre_real_de_la_base"
IMPORT_ACTOR_EMAIL="correo_del_administrador_activo"
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps \
  backend bash scripts/sync_catalogo_ran.sh --expected-database "$TARGET_DATABASE"
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm --no-deps \
  backend bash scripts/sync_catalogo_ran.sh --expected-database "$TARGET_DATABASE" \
  --actor-email "$IMPORT_ACTOR_EMAIL" --apply
```

`DB_NAME` de la configuración debe identificar ese destino. No copiar la base de
pruebas ni archivos de `fuentes_locales/`. El script comprueba integridad antes de
conectar, requiere destino explícito, resuelve el actor local y exige dry-run
antes de apply. Si no hay cambios, omite apply; después de escribir exige otro
dry-run limpio y cobertura completa de las **32,278 claves externas** aprobadas.
No exige total global ni reproduce los 51 registros QA/GIS extra de la DB de test.

La carga es idempotente y transaccional, conserva IDs y no elimina ausentes ni
reactiva bajas. Es independiente del ledger de migraciones: el manifiesto es la
fuente de integridad del dataset. Ver [fixtures](../backend/db/fixtures/README.md)
para actualización y prueba aislada. Tras sincronizar, iniciar/reiniciar backend,
verificar `/health` (schema 29) y `GET /api/catalogos/nucleos` autenticado.

### Expansión documental 028 y despliegue

Aplicar primero 028 en la base destino con el runner oficial y una conexión
explícita; después desplegar el backend que consulta la nueva tabla/FK. La
migración exige la 027 exacta, verifica el texto legado VARCHAR(80) NOT NULL,
siembra los 27 tipos y añade `id_tipo_documento` nullable. Compara cantidad y
huella de los documentos antes/después: ninguna fila histórica se reclasifica.
Las semillas son inicialización de esquema; las posteriores escrituras del
catálogo usan la auditoría/baja lógica existente.

Ejemplo de conexión temporal explícita para la base canónica de pruebas:

```bash
docker compose exec -T \
  -e APP_ENV=test -e DB_NAME=software_pa_test \
  -e TEST_ALLOW_DATABASE=software_pa_test -e POSTGRES_DB=software_pa_test \
  -e POSTGRES_USER=pa_app -e DATABASE_URL= \
  -e MIGRATIONS_DIR=/opt/software-pa/migrations \
  db bash /opt/software-pa/scripts/run_migrations.sh
```

No cambia `.env` ni la conexión del backend permanente de desarrollo.

La transición conserva clientes que escriben texto legado. Nuevas capturas pueden
usar catálogo y guardar su nombre en el campo de compatibilidad; clasificar
históricos conserva el texto original. Un mapeo histórico y la eventual retirada
del VARCHAR quedan para una fase posterior aprobada. No hay migración inversa:
una reversión de aplicación conserva la expansión y sus datos. El backend previo
puede leer el campo legado; editar ese texto en documentos ya clasificados será
rechazado por SQL y requiere el backend nuevo.

El contrato de upgrade `backend/db/tests/028_catalogo_tipo_documento_contract.sql`
usa BEGIN/ROLLBACK y exige `expected_checksum` (hash del archivo 028) y
`expected_documents` (cantidad previa). Opcionalmente recibe
`expected_document_hash` (MD5 de filas completas previas a la expansión). Se
ejecuta sobre `software_pa_test` antes de captura persistente con catálogo:
confirma semilla exacta, documentos sin backfill, FK nullable y restricciones.

El script `backend/scripts/run_migrations.sh` es la herramienta estándar para aplicar y verificar migraciones en cualquier entorno.

### 3.1 Flujo automático en contenedor

Cuando `db` inicializa un volumen vacío, los scripts crean el usuario de
aplicación e invocan el runner automáticamente.

```bash
docker compose up -d --wait db
```

### 3.2 Ejecución manual del runner

Para actualizar una base local existente, confirma primero el proyecto Compose
y el nombre de la base. Detén la API y los demás procesos que escriban y prepara
una copia restaurable de la base y de los documentos. En el Compose local,
ejecuta el runner como propietario desde `db` por el socket local:

```bash
docker compose exec -T db sh -ec \
  'MIGRATIONS_DIR=/opt/software-pa/migrations exec /opt/software-pa/scripts/run_migrations.sh'
```

El runner toma el rol y la base de `POSTGRES_USER` y `POSTGRES_DB` del
contenedor. Verifica el ledger antes de reanudar la API. Para R2 y entornos
institucionales, sigue el runbook de la entrega correspondiente.

El script realiza los siguientes pasos para cada archivo `NNN_*.sql`:
1. Valida el formato del nombre del archivo.
2. Calcula el checksum SHA-256 local.
3. Consulta la tabla `public.schema_migrations`.
4. Si ya fue aplicada, verifica que el checksum coincida exactamente. Si difiere, aborta la ejecución para prevenir inconsistencias.
5. Si no ha sido aplicada, la ejecuta dentro de una transacción única (`--single-transaction`) y registra la versión, nombre y checksum en `schema_migrations`.

### 3.3 Verificación del Estado del Esquema

Puede comprobarse el esquema vigente mediante una llamada HTTP simple:

```bash
curl --fail http://localhost:8000/health
```

Respuesta esperada para una base canónica con 028 aplicada (el backend de desarrollo puede consultar otra base):
```json
{
  "status": "ok",
  "schema": 28
}
```

O directamente mediante consulta SQL:
```sql
SELECT version, nombre, aplicada_en 
FROM public.schema_migrations 
ORDER BY version::integer DESC;
```

### 3.4 Catálogo nacional RAN/PHINA

La migración 019 prepara la identidad del catálogo maestro, pero no carga datos. El importador `backend/scripts/import_catalogo_nucleos_ran.py` lee el CSV oficial como Windows-1252, calcula SHA-256, cruza la clave municipal INEGI y resuelve la tenencia por código de catálogo. El modo predeterminado es dry-run:

```bash
docker compose exec -T -e DB_NAME=software_pa_test backend \
  python scripts/import_catalogo_nucleos_ran.py /app/ruta/catalogo.csv \
  --dry-run --expected-database software_pa_test
```

Sólo después de obtener cero errores y cero municipios sin correspondencia puede usarse `--apply`. La aplicación exige nombrar la base esperada y un usuario activo responsable de auditoría:

```bash
docker compose exec -T -e DB_NAME=software_pa_test backend \
  python scripts/import_catalogo_nucleos_ran.py /app/ruta/catalogo.csv \
  --apply --expected-database software_pa_test --actor-user-id ID_USUARIO
```

La carga es transaccional e idempotente, conserva `id_nucleo` en actualizaciones y no elimina núcleos ausentes de archivos posteriores. El catálogo mejora la identificación maestra de `NucleoAgrario`; no reemplaza el vínculo operativo Excel-First de `ProyectoNucleo`.

### 3.5 Derecho de Vía poligonal

La migración 021 agrega `derecho_via_proyecto` sin migrar ni eliminar `trazo_proyecto`. Para cada proyecto se conservan versiones numeradas; `es_vigente` selecciona como máximo una. Al promover una versión, la operación debe desmarcar la anterior y marcar la nueva dentro de la misma transacción. Una versión que deja de estar vigente conserva `activo = true`; `activo = false` corresponde exclusivamente a baja lógica con usuario, fecha y motivo. La geometría obligatoria debe ser un `MULTIPOLYGON` válido y no vacío en SRID 4326.

### 3.6 Importación DDV GeoPackage — contrato original 022

El párrafo siguiente describe el contrato original de 022. El código actual
mantiene esa ruta y la amplía por 025–026: utiliza `conciliacion-v3-historia`
y acepta también el alcance/contexto de entrega definidos en el OpenAPI vigente.
Los parámetros originales no son una lista exhaustiva del contrato actual.

La migración 022 habilita el objetivo `derecho_via_proyecto` en las tablas de staging existentes. Impone `formato_detectado = 'gpkg'`, mapeos vacíos y destino EPSG:4326 sólo para este objetivo; los objetivos legacy conservan su contrato. El endpoint `POST /api/proyectos/{id_proyecto}/geoespacial/ddv/importaciones` recibe exclusivamente `archivo` `.gpkg`, `fuente` y `fecha_fuente` opcional. El preflight exige driver GeoPackage, una capa, features y CRS identificable. Desde 025, «una capa» significa exactamente una capa espacial de datos; `layer_styles` no cuenta. Los GET de importación/features y `POST /api/importaciones/{id_importacion}/confirmar` se reutilizan para preview y confirmación. La confirmación bloquea importación y proyecto, une las geometrías poligonales en un MultiPolygon y actualiza las versiones DDV en una transacción. Las advertencias de reparación exigen `aceptar_advertencias = true`; los errores impiden confirmar. Desde B-07, `/mapa` publica el DDV activo y vigente y las geometrías activas y vigentes por proyecto de 025, con fallback global legacy y pertenencia parcelaria por `vw_gis_parcela_proyecto`. El trazo legacy continúa como capa independiente. Esta corrección de lectura no añade migración ni modifica los SQL existentes.

### 3.7 Contrato histórico 023 de núcleos (sustituido por 025)

La migración 023 incorpora únicamente el objetivo de staging `nucleo_agrario_gpkg`, separado de `nucleo_agrario` legacy. El endpoint `POST /api/proyectos/{id_proyecto}/geoespacial/nucleos/importaciones` exige GPKG de una capa, `cve_unica` y polígonos con CRS identificable; no admite mapeo ni identificadores internos. Resuelve la clave contra `RAN_PHINA_CATALOGO_NUCLEOS + id_nucleo_fuente` y verifica núcleo y vínculo `proyecto_nucleo` activos. La previsualización almacena `registro_destino_id`, hash de geometría previa y advertencias de reparación o reemplazo, sin modificar el dominio. La confirmación reutiliza `POST /api/importaciones/{id_importacion}/confirmar`, bloquea importación, vínculos y núcleos, revalida estado e identidad, y actualiza geometría y procedencia en una transacción. Una clave inexistente, duplicada en el archivo, inactiva o fuera del proyecto impide confirmar todo el lote. La unicidad del índice `uq_nucleo_identidad_fuente` impide ambigüedad en un esquema sano; el resolvedor mantiene una comprobación defensiva.

### 3.8 Contrato histórico 024 de parcelas (sustituido por 025)

La migración 024 añade sólo el objetivo `parcela_gpkg` al staging y conserva el índice `uq_parcela_numero_normalizado` sin cambios. `POST /api/proyectos/{id_proyecto}/geoespacial/parcelas/importaciones` exige GPKG estricto de una capa, `cve_unica_nucleo` y `no_parcela`, sin mapeo ni identificadores internos. En staging se resuelve primero el núcleo RAN/PHINA activo y vinculado al proyecto; después `id_nucleo + no_parcela` identifica una parcela existente y activa. El valor original queda en `atributos_originales`, el canónico en `atributos_normalizados` y el destino en `registro_destino_id`. La normalización coincide con el índice vigente en espacios y caja, y sólo añade la equivalencia documentada `P.-<dígitos> → P-<dígitos>`; conserva sufijos como `P-585A/B/C/D` y otros signos. Si hay dos candidatas, se registra error de ambigüedad. La confirmación bloquea importación, vínculos, núcleos y parcelas; revalida identidad y geometría previa, exige aceptación de advertencias para reparaciones/reemplazos y actualiza geometría y procedencia en una única transacción. No crea parcelas ni modifica superficies administrativas.

### 3.9 Conciliación GIS por proyecto — 025

Los contratos descritos en 3.7 y 3.8 documentan el desarrollo histórico. La 025 introdujo históricamente `conciliacion-v2`; desde 026 el código vigente utiliza `conciliacion-v3-historia`: una clave oficial es opcional y una coincidencia nunca escribe automáticamente la geometría. Las importaciones poligonales anteriores en staging deben reprocesarse; sus datos no se borran. Los endpoints de creación, consulta y finalización se reutilizan, con decisiones explícitas por feature antes de finalizar.

La migración crea `proyecto_configuracion_gis`, `proyecto_nucleo_geometria`, `proyecto_parcela_geometria`, `importacion_feature_candidato` e `importacion_feature_decision`, y la vista `vw_gis_parcela_proyecto`. Esta última exige la cadena administrativa activa `ProyectoNucleo → Afectacion → AfectacionUnidadAgraria → UnidadAgraria → Parcela`; una parcela que sólo pertenece al mismo núcleo no es destino del proyecto.

Amplía el staging con geometría original y de trabajo, CRS, dimensión, estado de conciliación y versión del pipeline. Amplía DDV con importación, SHA y geometría/CRS de trabajo. Incluye FKs tipadas, GiST, unicidad de selección/destino por importación, unicidad de versión vigente, auditoría, decisiones append-only, guardas de proyecto/CRS y RBAC. No modifica `021–024` ni traslada datos legacy.

En esta entrega sólo se aplicó a `software_pa_test`, después de `SELECT current_database()`, con `APP_ENV=test`, `DB_NAME=software_pa_test` y `TEST_ALLOW_DATABASE=software_pa_test`. No se aplicó a `db_pruebas_alfredo` ni se creó otra base. El contrato `backend/db/tests/025_conciliacion_gis_proyecto_contract.sql` comprueba esquema, índices, FKs, legado, ausencia de pertenencia por intersección y precisión; se ejecuta con rollback y rechaza cualquier base distinta de `software_pa_test`.

La política de CRS, el inventario real de los cuatro GPKG y la validación están en [INFORME_CONCILIACION_GIS_2026-10-05.md](INFORME_CONCILIACION_GIS_2026-10-05.md).


### 3.10 Actividad de campo como objetivo documental — 027

La migración exige la 026 canónica exacta y el CHECK validado con los 22 tipos documentales vigentes. Reemplaza únicamente `chk_documento_vinculo_tipo` para incorporar `actividad_campo`; conserva las funciones de existencia/pertenencia, triggers y contrato de requisitos. No modifica filas del dominio.

Aplicación de esta fase: exclusivamente en `software_pa_test`, tras verificar `current_database()`, ledger completo 001–026 y checksums, con configuración temporal `APP_ENV=test`, `DB_NAME=software_pa_test` y `TEST_ALLOW_DATABASE=software_pa_test`. El runner no ofrece dry-run; se ensayó el DDL en una transacción con `ROLLBACK` antes de su aplicación. Para el contenedor `db`, su directorio montado debe indicarse como `MIGRATIONS_DIR=/opt/software-pa/migrations`. `db_pruebas_alfredo` no se migra ni se reconfigura.

El contrato `backend/db/tests/027_actividad_campo_objetivo_documental_contract.sql` exige `software_pa_test` y termina con `ROLLBACK`. Comprueba todos los tipos documentales anteriores, el nuevo tipo, rechazo de tipos inválidos y persistencia transaccional de un vínculo y requisito de actividad. Las pruebas Python de objetivos documentales reutilizan `transactional_api`, sin credenciales de login y con rollback externo.

## RECONCILIACIÓN EXCEPCIONAL DEL LINAJE GIS

La rama GIS nació en `cf07d7ea519794ee558229de88681c05e9e0fa01` y utilizó
020–024 antes de incorporar la 020 heartbeat de la línea base backend-logica.
Esta colisión no se resuelve reejecutando DDL ni desactivando checksums.
El remoto incorporado es `49f12f747a1eda4fc75930d78e0f23dd00baf422`;
el HEAD GIS de origen es `a829f1c631e4ee56c0ce26edcb3615ceaf5d61f8`.

Los SQL originales inmutables se conservan en `backend/db/lineage/gis_precanonical/`,
fuera del directorio ejecutable. `gis_lineage_manifest.json` congela versiones,
nombres, SHA antiguos/canónicos y hashes del cuerpo funcional. La firma aprobada
`gis_legacy_schema_signature.json` incluye estructuras, funciones, restricciones,
permisos y metadata geométrica sin consultar `geometry_columns` ni guardar datos
personales. El script fija además los hashes de ambos manifiestos.

| Antiguo | Canónico | SHA antiguo | SHA canónico |
|---|---|---|---|
| 020 derecho_via_proyecto | 021 | `3662cc9ce0ed2e63095b7a873616356aa965e94b1b34e9f651ffd5396452dc09` | `c759eaab96a7ed88679fd5fa288504b4bdf36724479d82e155044a572da90d4e` |
| 021 importacion_ddv_gpkg | 022 | `16f63229569574f078105423a1a914c1621b6662150dfc090124f60817b719f6` | `40e988e06f7f211995ea62456ee7fc64e951fabd2ff14609f155de968171d58f` |
| 022 importacion_nucleos_gpkg | 023 | `a244ed434176feff02ceacbb0e5204bebe0bb16d582dbb4efdea9a13a41ebf0b` | `ede1ea43947cec0f9f9ba433319d69de21847c892985adbd03feed80ef0f051b` |
| 023 importacion_parcelas_gpkg | 024 | `6491328bf6da3f22af31e1ae93e4569ba3836493043748d40cbc23fe26d3a7dd` | `15f36ea78a591aeb0f587a84e7e2bddb21f53de455d80daaf8532422796bc2d6` |
| 024 conciliacion_gis_proyecto | 025 | `c1a6684b06682ba63a9ad090c561d1cf2b9fee5b0fc1ce0da7f6c0a7952399c4` | `8338aace95845761acf0f9b675064ca25a6b0da2117013178ed060f260ec372a` |

### Procedimiento manual autorizado

Se requiere mantenimiento: sin runner ni escritores de aplicación concurrentes.
La única base persistente admitida es `software_pa_test`; se exigen
`APP_ENV=test`, `DB_NAME=software_pa_test`, `TEST_ALLOW_DATABASE=software_pa_test`
y credenciales administrativas explícitas, nunca las del rol runtime.

```bash
python backend/scripts/reconcile_gis_migration_lineage.py --dry-run --expected-database software_pa_test
python backend/scripts/reconcile_gis_migration_lineage.py --apply --expected-database software_pa_test
```

El modo predeterminado es dry-run en una transacción de sólo lectura. Sólo admite
el estado antiguo exacto 001–024 con firmas coincidentes. Apply adquiere un advisory
lock estable, bloquea el ledger, protege los datos comparados y revalida todo.
Actualiza 024→025, 023→024, 022→023, 021→022, 020→021, cambiando versión/nombre/SHA
y preservando `aplicada_en`. Comprueba que no cambió ningún dato ni esquema antes
del commit. Todo fallo previo al commit revierte la transacción completa.

El estado resultante es `RECONCILED_PENDING_HEARTBEAT`: 24 filas, 020 ausente.
Consultar directamente el ledger; `/health` por sí solo no acredita finalización.
Ejecutar después el runner oficial con conexión explícita a `software_pa_test`:
aplica 020 heartbeat y verifica por SHA las GIS 021–025, sin repetir su DDL.
El estado completo contiene exactamente 001–025.

La reejecución del reconciliador sobre un estado pendiente o canónico aborta sin
escribir. Estados incompletos/desconocidos también abortan. Un resultado incierto
del COMMIT se clasifica mediante una nueva lectura y exige verificación manual;
no se intenta reparar. Tras aplicar heartbeat no se revierte únicamente el ledger.

La evidencia inicial y las firmas/counts sin datos personales se guardan localmente
en `backups/lineage_gis_20261005/` (ignorado por Git). La prueba reproducible
`backend/scripts/test_gis_lineage_equivalence.py` instala A limpio y B antiguo→
reconciliador→runner, compara esquema completo y ledger lógico, comprueba fechas y
datos, y ejecuta las pruebas de rollback/concurrencia. Usa `lineage_compose.yml`,
una instancia tmpfs sin puertos con DB `software_pa_test`, eliminada incluso al fallar.

Esto es una adopción excepcional de un linaje conocido, **no un procedimiento
ordinario de migración ni una herramienta para reparar bases desconocidas**.

Los contratos históricos 001/008 se adaptan exclusivamente en tests: baseline
obligatorio en lugar de conteo global y universo legado activo según 015. Los SQL
001/008 y el reporting productivo permanecen intactos. La renumeración no añade
026, reconciliación tardía, revisiones GIS ni cambios administrativos.

El contrato 001 verifica también dependencias transitivas de reporting, ya que
005 y posteriores introdujeron vistas intermedias. La regresión sintética 007
aporta `id_tipo_fin` cuando 018 está aplicada, sin alterar sus aserciones ni
las migraciones de dominio.

## Historia y cambios técnicos GIS — 026

Esta fase posterior a la estabilización excepcional no cambia los SQL 001–025 ni
vuelve a reconciliar su ledger. Depende de 025 canónica SHA
`8338aace95845761acf0f9b675064ca25a6b0da2117013178ed060f260ec372a`.
El runner aplica el DDL y registra 026 en una única transacción.

`importacion_conciliacion_ciclo` conserva número, usuario, fechas, algoritmo, motivo
y una instantánea de las identidades administrativas usadas. Sus resultados por
feature son inmutables. Los candidatos y decisiones tienen FKs compuestas al ciclo,
feature e importación. La unicidad de candidatos se extiende por ciclo; la
confirmación sigue siendo única por feature y destino en la importación.

El backfill crea un ciclo 1 histórico para las importaciones conciliables de 025 y
asocia candidatos y decisiones existentes conservando sus IDs, fechas, usuarios y
contenido. No reconstruye un universo pasado que 025 nunca guardó: queda señalado
explícitamente como desconocido, sin sustituirlo por el universo actual. Las guardas
de candidatos/decisiones se suspenden sólo durante ese backfill transaccional y
quedan habilitadas antes del commit. Las entregas históricas de alcance desconocido
se conservan como parciales. No cambia ninguna geometría ni registro administrativo.

`POST /api/importaciones/{id}/reconciliar` requiere motivo y `clave_solicitud` UUID
para reintentos idempotentes. Recalcula sólo features sin coincidencia, ambiguas
si `incluir_ambiguos=true` (por defecto) y rechazadas únicamente si se solicita
`reabrir_rechazados=true`. Confirmadas e ignoradas quedan excluidas. Cada intento
conserva resultados previos y usa el staging retenido, sin exigir el GPKG original.
La confirmación humana posterior crea exclusivamente una versión geométrica.
`GET .../conciliaciones` y `GET .../conciliaciones/{id_ciclo}` permiten auditarlo.
El detalle separa el resultado inicial del matching y el resultado derivado de
las decisiones del ciclo.

Las rutas estrictas de núcleos y parcelas exigen el campo multipart
`alcance_entrega=completa|parcial`. Completa representa el universo del proyecto
y objetivo; no se infiere del conteo. El endpoint genérico legacy mantiene su
contrato y conserva alcance parcial. DDV representa por contrato una entrega
completa. El mismo SHA/pipeline/CRS mantiene la idempotencia de 025: cambiar alcance
con esa identidad produce 409. La referencia a la entrega anterior queda congelada
al hacer staging, contra la última importación finalizada del mismo proyecto y
objetivo lógico (los alias legacy/estrictos de cada objetivo son equivalentes).

Aparición se diagnostica comparando identidades permitidas y candidatos previamente
confirmados, sin dar precedencia global a PARCELA o Num_parcela. Se puede guardar un
hallazgo con FK a la feature aunque no exista destino administrativo. Una identidad
no verificable no se convierte en afirmación concluyente de aparición/desaparición.
Desaparición se detecta sólo al finalizar dos entregas completas comparables, con
el mismo CRS y una identidad previamente confirmada. Un candidato potencial o una
identidad equivalente impiden atribuir ausencia, incluso si fue ignorada. Los
candidatos/ambiguos pendientes impiden finalizar. Ninguna desaparición da de baja
versiones ni destinos administrativos.

La confirmación conserva las tablas/versiones de 025: cierra la vigencia anterior
y crea una nueva fila. Las revisiones usan FKs tipadas a versiones de núcleo,
parcela y DDV, importaciones y feature; no IDs polimórficos en JSON. Se registran
geometría modificada, aparición, desaparición y cambio de relación DDV.
`ST_Equals` determina igualdad topológica en el CRS de trabajo; no se compara WKB
como criterio de cambio ni se aplica una tolerancia inventada. Una diferencia
pequeña genera una observación técnica que requiere interpretación humana.

Áreas y diferencia simétrica son métricas planas del CRS configurado, expresadas
en m² sólo si spatial_ref_sys identifica una proyección con unidades explícitas
metre/to_meter=1. Si no puede acreditarse medición métrica, quedan NULL. No son áreas
geodésicas ni sustituyen superficies administrativas. El porcentaje es
100 × área de diferencia simétrica / área anterior (NULL si ésta es cero); puede
superar 100. En cambios de relación las áreas describen la intersección con DDV.
No se utiliza geometry_columns para estas comparaciones o introspecciones.

DDV nuevo se compara contra la versión previa y contra geometrías vigentes
confirmadas del universo administrativo activo del proyecto. Se distinguen
antes sí/ahora no, antes no/ahora sí y ambas intersecciones técnicamente diferentes.
Un cambio fuera de la entidad que deja su intersección igual no genera cambio
relacional para ella. No se examinan como destinos todas las features sin conciliar.

`revision_cambio_gis` es inmutable e idempotente por identidad de comparación.
`revision_cambio_gis_decision` agrega decisiones REVISADO, NO_APLICA o APLICADO con
usuario, motivo, fecha y UUID de solicitud. El estado PENDIENTE o la última decisión
se deriva mediante `vw_revision_cambio_gis_estado`, sin segundo estado físico.
APLICADO documenta acción humana; admite FK opcional a SeguimientoEvento ya
existente, activo, del mismo proyecto/núcleo y entidad compatible. GIS no crea ni
modifica el evento. Lectura conserva los cuatro roles; escritura GIS conserva
admin/geografo y acceso al proyecto. Las decisiones se validan también en SQL.

Bloqueos de proyecto → importación → feature/destino serializan ciclos,
confirmaciones y versiones. Revisiones/decisiones añaden índices únicos y advisory locks transaccionales
de revisión (sin conceder UPDATE sobre observaciones inmutables); fallos revierten toda la operación. Los payloads de versiones GIS,
resultados y decisiones históricos no pueden reescribirse. El reporting y los
procesos no lineales de SeguimientoEvento/RAN/COP no se modifican.

Pruebas de upgrade: `backend/scripts/test_gis_history_upgrade.py` crea un PostGIS
tmpfs con única base software_pa_test, prueba 025→026, instala limpio hasta 026 y
ejecuta casos funcionales y concurrentes; elimina la instancia en finally. El
reconciliador excepcional conserva sus guardas: su propia prueba monta el
inventario congelado 001–025. No se ejecuta contra la base persistente.


### Proyecciones de API posteriores a 028, sin migración

Los nombres mínimos de actores GIS, las etiquetas derivadas de revisiones,
el soporte documental consolidado por ProyectoNucleo y `X-Total-Count` se
resuelven exclusivamente mediante consultas/proyecciones. No alteran tablas,
columnas, vistas SQL, funciones, permisos ni archivos de migración. El linaje
canónico de esas proyecciones era 001–028; la expansión diagnóstica posterior
es 029 y se describe a continuación. El pipeline actual sigue siendo
`conciliacion-v3-historia`; `legacy-v1` y `conciliacion-v2` identifican contratos
históricos y no se reescriben sus registros.
Sus contratos de lectura y la publicación B-07 se describen en [API.md](API.md).
Las áreas calculadas por GIS/ST_Area son auxiliares/cartográficas; no son
superficie oficial ni modifican las superficies administrativas provenientes
de Excel/documentos.

## Diagnósticos GIS 029 — aplicación y reversión segura

Archivo: `029_diagnosticos_conciliacion_gis.sql`. Dependencia: 028 canónica
exacta. Añade `importacion_conciliacion_resultado.diagnostico JSONB NULL`, sin
default ni backfill, check del sobre V1 e índice `(id_importacion_feature,
id_ciclo)`. No realiza UPDATE/DELETE/INSERT de datos de dominio. Las filas
previas conservan SQL NULL. El trigger append-only ya instalado cubre la
columna nueva, sin cambios de funciones, permisos, candidatos o geometrías.

Antes de aplicar en cualquier entorno autorizado: comprobar base y ledger,
disponer de respaldo verificable y revisar la expansión. Ejecutar primero en
pruebas. ALTER TABLE y la creación del índice necesitan bloqueo transaccional;
programar una ventana adecuada al volumen de resultados. No usar creación de
índice CONCURRENTLY dentro del runner de transacción única.

En esta entrega sólo se aplicó a `software_pa_test`. Como el checkout de
desarrollo permanece intacto, se copiaron los archivos del worktree al
contenedor y se utilizó el runner oficial:

```bash
docker compose cp /tmp/software-pa-gis-diagnosticos-20261013/backend/db/migrations \
  db:/tmp/software-pa-diagnosticos-migrations
docker compose exec -T db sh -lc \
  'POSTGRES_DB=software_pa_test MIGRATIONS_DIR=/tmp/software-pa-diagnosticos-migrations /opt/software-pa/scripts/run_migrations.sh'
```

El runner verifica SHA-256 de 001–028 y aplica 029 con `--single-transaction`,
registrando versión, nombre y checksum en la misma transacción. Un reintento
verifica el checksum y omite una migración ya aplicada. No ejecutar el SQL
manualmente sin el registro atómico del runner.

Validación del nuevo contrato en la base aislada:

```bash
docker compose exec -T db sh -lc \
  'psql -U "$POSTGRES_USER" -d software_pa_test -X -v ON_ERROR_STOP=1' \
  < /tmp/software-pa-gis-diagnosticos-20261013/backend/db/tests/029_diagnosticos_conciliacion_gis_contract.sql
```

Si la transacción de migración falla, PostgreSQL revierte DDL y registro juntos.
Después de una aplicación exitosa, la reversión operativa preferida es volver
al backend anterior **manteniendo 029 y todos los diagnósticos**: la columna es
nullable y ese backend no la consulta ni la escribe. No eliminar la columna,
diagnósticos o fila del ledger, ni modificar 029. Una retirada física requeriría
autorización explícita, respaldo y nueva migración forward-only, por la pérdida
de historia que implicaría. No se ejecutó ninguna reversión destructiva.

Los históricos sin diagnóstico se exponen como `origen=no_disponible`;
reutilizar un SHA anterior no fuerza un reprocesamiento. Un ciclo explícito
registra diagnóstico sólo para features elegibles, manteniendo intactas las
confirmadas y sus versiones. Véase [contrato SSALFER](CONTRATO_DIAGNOSTICOS_GIS_SSALFER.md).
