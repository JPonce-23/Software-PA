"""Read model for the public map's indicators (not dashboard KPI semantics).

The caller authorizes the project first. The nucleus universe is the complete
active ProyectoNucleoResumen view used by mapa.js, without the dashboard's cap.
Only scalar projections are selected; no ORM relationship is loaded.
"""
from collections import OrderedDict
from threading import Lock

from sqlalchemy import and_, case, exists, func, select
from sqlalchemy.orm import Session

from .. import models


def project_indicators(db: Session, project_id: int) -> dict:
    nucleus = models.ProyectoNucleoResumen
    nuclei = select(nucleus.id_proyecto_nucleo).where(
        nucleus.id_proyecto == project_id, nucleus.activo.is_(True),
    ).cte("map_nuclei")

    catalog = models.CatalogoOperativo
    celebrated = select(catalog.id_catalogo_opcion).where(
        catalog.tipo_catalogo == "resultado_convocatoria",
        catalog.codigo == "celebrada", catalog.activo.is_(True),
    ).cte("map_celebrated")
    assembly, convocation = models.Asamblea, models.AsambleaConvocatoria
    assemblies = select(func.count(func.distinct(assembly.id_asamblea))).join(
        convocation, convocation.id_asamblea == assembly.id_asamblea,
    ).where(
        assembly.id_proyecto_nucleo.in_(select(nuclei.c.id_proyecto_nucleo)),
        assembly.activo.is_(True), convocation.activo.is_(True),
        convocation.fecha_realizacion.is_not(None),
        convocation.id_resultado.in_(select(celebrated.c.id_catalogo_opcion)),
    ).scalar_subquery()

    agreement, link, affectation = models.Convenio, models.ConvenioAfectacion, models.Afectacion
    signed = select(agreement.id_convenio, agreement.ambito).join(
        link, link.id_convenio == agreement.id_convenio,
    ).join(affectation, affectation.id_afectacion == link.id_afectacion).where(
        affectation.id_proyecto_nucleo.in_(select(nuclei.c.id_proyecto_nucleo)),
        affectation.activo.is_(True), link.activo.is_(True), agreement.activo.is_(True),
        agreement.fecha_firma.is_not(None),
    ).distinct().subquery()
    counts = select(
        func.count().filter(signed.c.ambito == "individual").label("convenios_individuales"),
        func.count().filter(signed.c.ambito == "colectivo").label("convenios_colectivos"),
        func.count().filter(signed.c.ambito.in_(("individual", "colectivo"))).label("convenios_firmados"),
    ).subquery()
    statement = select(
        # The old client shows 'No disponible', even on an empty project, when
        # the active celebrated catalog entry is absent. Never turn that into 0.
        case((exists(select(celebrated.c.id_catalogo_opcion)), assemblies), else_=None).label("asambleas_realizadas"),
        counts.c.convenios_individuales, counts.c.convenios_colectivos, counts.c.convenios_firmados,
    )
    return dict(db.execute(statement).mappings().one())


# Hasta 8 MiB de GeoJSON ASCII por proceso. La migración 026 hace inmutable
# la geometría de cada versión. Nunca se almacena la autorización ni la vigencia.
_previews = OrderedDict()
_preview_lock = Lock()


def current_right_of_way(db: Session, project_id: int, simplify: bool):
    """El llamador autoriza el proyecto. Cada lectura revalida la versión en SQL."""
    ddv = models.DerechoViaProyecto
    geometry = ddv.geometria_poligono
    cached = None
    if simplify:
        # En EPSG:4326 son menos de 6 cm en México, por debajo de un píxel a zoom 19.
        geometry = func.ST_Multi(func.ST_SimplifyPreserveTopology(geometry, 0.0000005))
        with _preview_lock:
            cached = _previews.get(project_id)
    # El redondeo predeterminado a 9 decimales colapsa vértices muy cercanos
    # de algunos anillos, incluso en la representación sin simplificar.
    projection = func.ST_AsGeoJSON(geometry, 15)
    if cached is not None:
        # Evita simplificar y transferir la misma geometría desde PostgreSQL.
        same = and_(ddv.id_derecho_via == cached.id, ddv.creado_en == cached.creado_en,
                    ddv.version == cached.nombre)
        projection = case((same, None), else_=projection)
    row = db.query(
        ddv.id_derecho_via.label("id"), ddv.version.label("nombre"),
        ddv.creado_en, projection.label("geometry"),
    ).filter(ddv.id_proyecto == project_id, ddv.activo.is_(True),
             ddv.es_vigente.is_(True)).one_or_none()
    if row is None:
        return []
    if cached is not None and row.geometry is None:
        return [cached]
    if simplify and len(row.geometry) <= 1024 * 1024:
        with _preview_lock:
            _previews[project_id] = row
            _previews.move_to_end(project_id)
            if len(_previews) > 8:
                _previews.popitem(last=False)
    return [row]
