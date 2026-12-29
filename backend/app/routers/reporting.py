"""Dashboard, export and project map read models."""

import json
import time

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.responses import Response, StreamingResponse
from pydantic import PositiveInt
from sqlalchemy import and_, case, column, exists, func, literal, table
from sqlalchemy.orm import Session

from .. import auth, models, schemas
from ..database import get_db
from ..services.access import authorized_project_ids, require_project_access, require_project_nucleus_access
from ..services import convenio_reports, dashboard_summary, map_summary
from ..services.project_overview import project_overview
from ..services import report_references as report_references_service
from ..services import report_limits, dashboard_csv


router = APIRouter(tags=["Dashboard y mapa"])
READ_ROLES = ["admin", "operador", "visualizador", "geografo"]


@router.get("/proyectos/{id_proyecto}/resumen-ampliado")
def expanded_project_summary(id_proyecto: int, db: Session = Depends(get_db),
                             user=Depends(auth.RoleChecker(["admin", "operador", "visualizador"]))):
    require_project_access(db, user, id_proyecto, load_details=False)
    return project_overview(db, id_proyecto)


class DashboardCsvResponse(StreamingResponse):
    """Own the file even if ASGI is cancelled before iteration starts."""
    def __init__(self, output):
        self.output = output
        super().__init__(report_limits.file_chunks(output),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=dashboard.csv"})

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.output.close()


def _complete_report_rows(db, query, limits, *, already_read=0):
    try:
        return report_limits.read_complete_rows(db, query, limits, already_read=already_read)
    except report_limits.ReportLimitError as exc:
        raise HTTPException(exc.status, detail=exc.detail) from exc


@router.get(
    "/reportes/referencias", response_model=schemas.ReporteReferenciasResponse,
    responses={401: {"description": "Sesión inválida o usuario inactivo"},
               403: {"description": "Rol no autorizado para lectura"}},
)
def report_references(
    id_proyecto_nucleo: list[PositiveInt] = Query(default=[], max_length=200),
    id_afectacion: list[PositiveInt] = Query(default=[], max_length=200),
    id_convenio: list[PositiveInt] = Query(default=[], max_length=200),
    incluir_afectaciones: bool = False,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Máximo 200 IDs por lote. Referencias inexistentes/inactivas/ajenas omitidas.

    incluir_afectaciones recupera las afectaciones activas de los núcleos pedidos,
    como el listado anterior, sin enviar un ID por cada afectación del reporte.
    """
    if len(id_proyecto_nucleo) + len(id_afectacion) + len(id_convenio) > 200:
        raise HTTPException(status_code=422, detail="Máximo 200 referencias por lote")
    return report_references_service.references(db, user, id_proyecto_nucleo, id_afectacion,
                                               id_convenio, incluir_afectaciones)


@router.get(
    "/reportes/referencias-contexto", response_model=schemas.ReporteContextoReferenciasResponse,
    responses={401: {"description": "Sesión inválida o usuario inactivo"},
               403: {"description": "Rol no autorizado para lectura"}},
)
def report_context_references(
    id_proyecto_nucleo: list[PositiveInt] = Query(min_length=1, max_length=100),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Contexto mínimo para hasta 100 núcleos legibles; conserva el orden de referencias.

    No pagina ni limita registros hijos. El consumidor decide el universo de núcleos.
    """
    return report_references_service.context_references(db, user, id_proyecto_nucleo)


@router.get(
    "/proyecto-nucleo/{id_proyecto_nucleo}/reportes/referencias-convenios",
    response_model=list[schemas.ReporteConvenioEventoVinculoReferencia],
    responses={401: {"description": "Sesión inválida o usuario inactivo"},
               403: {"description": "Proyecto sin acceso"},
               404: {"description": "ProyectoNucleo inexistente o inactivo"}},
)
def report_event_agreement_references(
    id_proyecto_nucleo: int = Path(gt=0),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Vínculos activos por afectación y convenio, sin deduplicar etiquetas."""
    require_project_nucleus_access(db, user, id_proyecto_nucleo, load_details=False)
    return report_references_service.event_agreement_references(db, id_proyecto_nucleo)


@router.get(
    "/proyectos/{id_proyecto}/reportes/convenios/general",
    response_model=schemas.ReporteGeneralConveniosResponse,
    tags=["Reporte general de convenios"],
)
def reporte_general_convenios(
    id_proyecto: int = Path(gt=0),
    id_entidad: int | None = Query(default=None, gt=0),
    ambito: schemas.Ambito | None = None,
    naturaleza: schemas.NaturalezaConvenioReporte | None = None,
    pagina: int = Query(default=1, ge=1, le=1_000_000),
    tamano_pagina: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(convenio_reports.get_report_db),
    user: convenio_reports.ReportPrincipal = Depends(convenio_reports.get_report_user),
):
    """Una cabecera por convenio; página independiente por ámbito, orden territorial por IDs."""
    return convenio_reports.general_report(
        db, user, id_proyecto, id_entidad=id_entidad, ambito=ambito,
        naturaleza=naturaleza, pagina=pagina, tamano_pagina=tamano_pagina,
    )


@router.get(
    "/proyectos/{id_proyecto}/reportes/convenios/general/entidades",
    response_model=schemas.EntidadesConveniosReporteResponse,
    tags=["Reporte general de convenios"],
)
def entidades_reporte_general_convenios(
    id_proyecto: int = Path(gt=0),
    ambito: schemas.Ambito | None = None,
    naturaleza: schemas.NaturalezaConvenioReporte | None = None,
    db: Session = Depends(convenio_reports.get_report_db),
    user: convenio_reports.ReportPrincipal = Depends(convenio_reports.get_report_user),
):
    """Entidades del universo autorizado completo; admite filtros de ámbito y naturaleza."""
    return convenio_reports.report_entities(db, user, id_proyecto, ambito=ambito, naturaleza=naturaleza)


@router.get(
    "/proyectos/{id_proyecto}/reportes/convenios/general/completo",
    response_model=schemas.ReporteGeneralConveniosResponse,
    tags=["Reporte general de convenios"],
    responses={413: {
        "description": "Más de 10,000 cabeceras de convenios; acote filtros. No se devuelven datos parciales.",
        "model": schemas.LimiteConveniosReporteResponse,
    }},
)
def reporte_general_convenios_completo(
    id_proyecto: int = Path(gt=0),
    id_entidad: int | None = Query(default=None, gt=0),
    ambito: schemas.Ambito | None = None,
    naturaleza: schemas.NaturalezaConvenioReporte | None = None,
    db: Session = Depends(convenio_reports.get_report_db),
    user: convenio_reports.ReportPrincipal = Depends(convenio_reports.get_report_user),
):
    """Conjunto JSON completo bajo un snapshot; error explícito si excede el límite."""
    return convenio_reports.general_report(
        db, user, id_proyecto, id_entidad=id_entidad,
        ambito=ambito, naturaleza=naturaleza, completo=True,
    )


def _dashboard_query(
    db: Session,
    user: models.Usuario,
    project_id: int | None,
    year: int | None,
):
    query = db.query(models.DashboardKpi)
    if project_id is not None:
        require_project_access(db, user, project_id, load_details=False)
        query = query.filter(models.DashboardKpi.id_proyecto == project_id)
    else:
        query = query.filter(
            models.DashboardKpi.id_proyecto.in_(authorized_project_ids(db, user))
        )
    if year is not None:
        query = query.filter(models.DashboardKpi.anio == year)
    return query


@router.get(
    "/proyectos/{id_proyecto}/dashboard/convenios",
    response_model=schemas.DashboardConveniosResponse,
    responses={401: {"description": "Sesión inválida o usuario inactivo"},
               403: {"description": "Proyecto inexistente, inactivo o fuera del alcance autorizado"}},
)
def dashboard_convenios(
    id_proyecto: int = Path(gt=0),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """COP and eager Excel detail; preserves the existing 100-nucleus dashboard page."""
    require_project_access(db, user, id_proyecto, load_details=False)
    return dashboard_summary.project_agreements(db, id_proyecto)


@router.get(
    "/proyectos/{id_proyecto}/dashboard/resumen",
    response_model=schemas.DashboardResumenResponse,
    responses={401: {"description": "Sesión inválida"},
               403: {"description": "Proyecto inexistente, inactivo o fuera del alcance autorizado"}},
)
def dashboard_resumen(
    id_proyecto: int = Path(gt=0),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Totales COP de todos los ProyectoNucleo activos; sin relaciones ni detalle."""
    require_project_access(db, user, id_proyecto, load_details=False)
    return dashboard_summary.project_summary(db, id_proyecto)


@router.get(
    "/proyectos/{id_proyecto}/dashboard/exportacion/nucleos",
    response_model=schemas.DashboardNucleosPagina,
    responses={401: {"description": "Sesión inválida"},
               403: {"description": "Proyecto fuera del alcance autorizado"},
               409: {"description": "El conjunto cambió; reiniciar la exportación"}},
)
def dashboard_export_nuclei(
    id_proyecto: int = Path(gt=0),
    despues_de: int = Query(0, ge=0, description="0 al comenzar; después usar siguiente_id de la página anterior"),
    limit: int = Query(200, ge=1, le=200),
    revision: str | None = Query(None, pattern=r"^[0-9a-f]{32}$", description="Revisión recibida al iniciar; obligatoria si despues_de > 0. Cambio de contenido: 409"),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Detalle mínimo de Excel por ID; enviar revision en todas las páginas siguientes."""
    require_project_access(db, user, id_proyecto, load_details=False)
    return dashboard_summary.project_export_page(db, id_proyecto, "nucleos", despues_de, limit, revision)


@router.get(
    "/proyectos/{id_proyecto}/dashboard/exportacion/convenios",
    response_model=schemas.DashboardConveniosPagina,
    responses={401: {"description": "Sesión inválida"},
               403: {"description": "Proyecto fuera del alcance autorizado"},
               409: {"description": "El conjunto cambió; reiniciar la exportación"}},
)
def dashboard_export_agreements(
    id_proyecto: int = Path(gt=0),
    despues_de: int = Query(0, ge=0, description="0 al comenzar; después usar siguiente_id de la página anterior"),
    limit: int = Query(200, ge=1, le=200),
    revision: str | None = Query(None, pattern=r"^[0-9a-f]{32}$", description="Revisión recibida al iniciar; obligatoria si despues_de > 0. Cambio de contenido: 409"),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Convenios únicos por ID; revisión de contenido y total independientes del cursor."""
    require_project_access(db, user, id_proyecto, load_details=False)
    return dashboard_summary.project_export_page(db, id_proyecto, "convenios", despues_de, limit, revision)


@router.get("/proyectos/{id_proyecto}/mapa/resumen", response_model=schemas.MapaResumenResponse)
def map_totals(
    id_proyecto: int = Path(gt=0),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Totales administrativos con la misma precedencia y cobertura que la ficha."""
    require_project_access(db, user, id_proyecto, load_details=False)
    totals = project_overview(db, id_proyecto, map_only=True)
    area = totals.pop("superficie_ha")
    return {**totals, "superficie": area if totals["afectaciones"] else 0}


@router.get(
    "/proyectos/{id_proyecto}/mapa/indicadores",
    response_model=schemas.MapaIndicadoresResponse,
    responses={401: {"description": "Sesión inválida o usuario inactivo"},
               403: {"description": "Proyecto inexistente, inactivo o fuera del alcance autorizado"}},
)
def map_indicators(
    id_proyecto: int = Path(gt=0),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    """Todos los núcleos activos; asambleas celebradas y convenios activos firmados únicos."""
    require_project_access(db, user, id_proyecto, load_details=False)
    return map_summary.project_indicators(db, id_proyecto)


@router.get("/dashboard/kpi", response_model=list[schemas.DashboardKpiResponse])
def dashboard(
    id_proyecto: int | None = None,
    anio: int | None = Query(default=None, ge=2000, le=2200),
    skip: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=1000),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    return _dashboard_query(db, user, id_proyecto, anio).order_by(
        models.DashboardKpi.id_proyecto,
        models.DashboardKpi.anio,
        models.DashboardKpi.indicador,
    ).offset(skip).limit(limit).all()


@router.get("/reportes/avance-periodo", response_model=list[schemas.ReporteAvancePeriodoResponse],
    responses={413: {"description": "El conjunto completo excede el límite; acote los filtros. No se devuelve una página parcial."}})
def reporte_avance_periodo(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    anio: int | None = Query(default=None, ge=2000, le=2200),
    mes: int | None = Query(default=None, ge=1, le=12),
    trimestre: int | None = Query(default=None, ge=1, le=4),
    indicador: str | None = None,
    ambito: str | None = None,
    tipo_cop_operativo: str | None = None,
    tipo_convenio: str | None = None,
    destino_superficie: str | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ReporteAvancePeriodo)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(models.ReporteAvancePeriodo.id_proyecto == id_proyecto)
    else:
        query = query.filter(models.ReporteAvancePeriodo.id_proyecto.in_(authorized_project_ids(db, user)))
    if id_entidad is not None:
        query = query.filter(models.ReporteAvancePeriodo.id_entidad == id_entidad)
    if anio is not None:
        query = query.filter(models.ReporteAvancePeriodo.anio == anio)
    if mes is not None:
        query = query.filter(models.ReporteAvancePeriodo.mes == mes)
    if trimestre is not None:
        query = query.filter(models.ReporteAvancePeriodo.trimestre == trimestre)
    if indicador is not None:
        query = query.filter(models.ReporteAvancePeriodo.indicador == indicador)
    if ambito is not None:
        query = query.filter(models.ReporteAvancePeriodo.ambito == ambito)
    if tipo_cop_operativo is not None:
        query = query.filter(models.ReporteAvancePeriodo.tipo_cop_operativo == tipo_cop_operativo)
    if tipo_convenio is not None:
        query = query.filter(models.ReporteAvancePeriodo.tipo_convenio == tipo_convenio)
    if destino_superficie is not None:
        query = query.filter(models.ReporteAvancePeriodo.destino_superficie == destino_superficie)
    query = query.with_entities(*(getattr(models.ReporteAvancePeriodo, name)
        for name in report_limits.ADVANCE_COLUMNS)).order_by(
        models.ReporteAvancePeriodo.id_proyecto,
        models.ReporteAvancePeriodo.anio,
        models.ReporteAvancePeriodo.mes,
        models.ReporteAvancePeriodo.indicador,
        models.ReporteAvancePeriodo.id_entidad,
        models.ReporteAvancePeriodo.ambito.nulls_last(),
        models.ReporteAvancePeriodo.tipo_cop_operativo.nulls_last(),
        models.ReporteAvancePeriodo.tipo_convenio.nulls_last(),
        models.ReporteAvancePeriodo.destino_superficie.nulls_last(),
    )
    return _complete_report_rows(db, query, report_limits.load_limits())


@router.get("/reportes/resumen-actual", response_model=list[schemas.ReporteSnapshotActualResponse],
    responses={413: {"description": "El conjunto completo excede el límite; acote los filtros. No se devuelve una página parcial."}})
def reporte_resumen_actual(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    ambito: str | None = None,
    indicador: str | None = None,
    tipo_cop_operativo: str | None = None,
    destino_superficie: str | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ReporteSnapshotActual)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(models.ReporteSnapshotActual.id_proyecto == id_proyecto)
    else:
        query = query.filter(models.ReporteSnapshotActual.id_proyecto.in_(authorized_project_ids(db, user)))
    for field, value in ((models.ReporteSnapshotActual.id_entidad, id_entidad), (models.ReporteSnapshotActual.ambito, ambito), (models.ReporteSnapshotActual.indicador, indicador), (models.ReporteSnapshotActual.tipo_cop_operativo, tipo_cop_operativo), (models.ReporteSnapshotActual.destino_superficie, destino_superficie)):
        if value is not None:
            query = query.filter(field == value)
    limits = report_limits.load_limits()
    query = query.with_entities(*(getattr(models.ReporteSnapshotActual, name)
        for name in report_limits.SNAPSHOT_COLUMNS)).order_by(
        models.ReporteSnapshotActual.id_proyecto,
        models.ReporteSnapshotActual.indicador,
        models.ReporteSnapshotActual.id_entidad,
        models.ReporteSnapshotActual.ambito.nulls_last(),
        models.ReporteSnapshotActual.tipo_cop_operativo.nulls_last(),
        models.ReporteSnapshotActual.destino_superficie.nulls_last(),
    )
    rows = _complete_report_rows(db, query, limits)

    # 006 no publicó un snapshot de esta condición. Se calcula en la capa de
    # lectura desde el valor vigente de afectaciones activas y se deduplica por
    # ProyectoNucleo; los eventos históricos no participan en el conteo.
    include_current_expropriation = (
        indicador in (None, "expropiacion_directa_actual")
        and ambito in (None, "colectivo")
        and tipo_cop_operativo is None
        and destino_superficie is None
    )
    if include_current_expropriation:
        current = (
            db.query(
                models.ProyectoNucleo.id_proyecto.label("id_proyecto"),
                models.Municipio.id_entidad.label("id_entidad"),
                literal("colectivo").label("ambito"),
                literal("expropiacion_directa_actual").label("indicador"),
                literal(None).label("tipo_cop_operativo"),
                literal(None).label("destino_superficie"),
                func.count(
                    func.distinct(models.ProyectoNucleo.id_proyecto_nucleo)
                ).label("cantidad"),
                literal(None).label("superficie_ha"),
                literal(None).label("monto"),
            )
            .join(
                models.NucleoAgrario,
                models.NucleoAgrario.id_nucleo == models.ProyectoNucleo.id_nucleo,
            )
            .join(
                models.Municipio,
                models.Municipio.id_municipio == models.NucleoAgrario.id_municipio,
            )
            .join(
                models.Afectacion,
                models.Afectacion.id_proyecto_nucleo
                == models.ProyectoNucleo.id_proyecto_nucleo,
            )
            .filter(
                models.ProyectoNucleo.activo.is_(True),
                models.NucleoAgrario.activo.is_(True),
                models.Afectacion.activo.is_(True),
                models.Afectacion.condicion_especial == "expropiacion_directa",
            )
        )
        if id_proyecto is not None:
            current = current.filter(models.ProyectoNucleo.id_proyecto == id_proyecto)
        else:
            current = current.filter(
                models.ProyectoNucleo.id_proyecto.in_(authorized_project_ids(db, user))
            )
        if id_entidad is not None:
            current = current.filter(models.Municipio.id_entidad == id_entidad)
        current = current.group_by(
            models.ProyectoNucleo.id_proyecto,
            models.Municipio.id_entidad,
        )
        current = current.order_by(models.ProyectoNucleo.id_proyecto, models.Municipio.id_entidad)
        rows.extend(_complete_report_rows(db, current, limits, already_read=len(rows)))

    return sorted(
        rows,
        key=report_limits.snapshot_key,
    )


@router.get(
    "/reportes/convenios/valores-declarados",
    response_model=list[schemas.ConvenioValorDeclaradoResponse],
)
def reporte_convenios_valores_declarados(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    id_proyecto_nucleo: int | None = Query(default=None, gt=0),
    id_convenio: int | None = Query(default=None, gt=0),
    ambito: str | None = None,
    concepto: str | None = None,
    firma_acreditada: bool | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ConvenioValorDeclarado)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(models.ConvenioValorDeclarado.id_proyecto == id_proyecto)
    else:
        query = query.filter(
            models.ConvenioValorDeclarado.id_proyecto.in_(authorized_project_ids(db, user))
        )
    for field, value in (
        (models.ConvenioValorDeclarado.id_entidad, id_entidad),
        (models.ConvenioValorDeclarado.id_proyecto_nucleo, id_proyecto_nucleo),
        (models.ConvenioValorDeclarado.id_convenio, id_convenio),
        (models.ConvenioValorDeclarado.ambito, ambito),
        (models.ConvenioValorDeclarado.concepto, concepto),
        (models.ConvenioValorDeclarado.firma_acreditada, firma_acreditada),
    ):
        if value is not None:
            query = query.filter(field == value)
    return query.order_by(
        models.ConvenioValorDeclarado.id_proyecto,
        models.ConvenioValorDeclarado.id_convenio,
        models.ConvenioValorDeclarado.concepto,
    ).all()


@router.get(
    "/reportes/convenios/impactos",
    response_model=list[schemas.ConvenioImpactoResponse],
)
def reporte_convenios_impactos(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    id_proyecto_nucleo: int | None = Query(default=None, gt=0),
    id_convenio: int | None = Query(default=None, gt=0),
    id_afectacion: int | None = Query(default=None, gt=0),
    ambito: str | None = None,
    concepto: str | None = None,
    efecto: str | None = None,
    pendiente: bool | None = None,
    firma_acreditada: bool | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ConvenioImpacto)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(models.ConvenioImpacto.id_proyecto == id_proyecto)
    else:
        query = query.filter(
            models.ConvenioImpacto.id_proyecto.in_(authorized_project_ids(db, user))
        )
    for field, value in (
        (models.ConvenioImpacto.id_entidad, id_entidad),
        (models.ConvenioImpacto.id_proyecto_nucleo, id_proyecto_nucleo),
        (models.ConvenioImpacto.id_convenio, id_convenio),
        (models.ConvenioImpacto.id_afectacion, id_afectacion),
        (models.ConvenioImpacto.ambito, ambito),
        (models.ConvenioImpacto.concepto, concepto),
        (models.ConvenioImpacto.efecto, efecto),
        (models.ConvenioImpacto.pendiente, pendiente),
        (models.ConvenioImpacto.firma_acreditada, firma_acreditada),
    ):
        if value is not None:
            query = query.filter(field == value)
    return query.order_by(
        models.ConvenioImpacto.id_proyecto,
        models.ConvenioImpacto.id_convenio,
        models.ConvenioImpacto.clave_impacto,
    ).all()


@router.get(
    "/reportes/convenios/impactos-periodo",
    response_model=list[schemas.ReporteConvenioImpactoPeriodoResponse],
)
def reporte_convenios_impactos_periodo(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    anio: int | None = Query(default=None, ge=2000, le=2200),
    mes: int | None = Query(default=None, ge=1, le=12),
    trimestre: int | None = Query(default=None, ge=1, le=4),
    ambito: str | None = None,
    tipo_cop_operativo: str | None = None,
    tipo_convenio: str | None = None,
    concepto: str | None = None,
    efecto: str | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ReporteConvenioImpactoPeriodo)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(
            models.ReporteConvenioImpactoPeriodo.id_proyecto == id_proyecto
        )
    else:
        query = query.filter(
            models.ReporteConvenioImpactoPeriodo.id_proyecto.in_(
                authorized_project_ids(db, user)
            )
        )
    for field, value in (
        (models.ReporteConvenioImpactoPeriodo.id_entidad, id_entidad),
        (models.ReporteConvenioImpactoPeriodo.anio, anio),
        (models.ReporteConvenioImpactoPeriodo.mes, mes),
        (models.ReporteConvenioImpactoPeriodo.trimestre, trimestre),
        (models.ReporteConvenioImpactoPeriodo.ambito, ambito),
        (models.ReporteConvenioImpactoPeriodo.tipo_cop_operativo, tipo_cop_operativo),
        (models.ReporteConvenioImpactoPeriodo.tipo_convenio, tipo_convenio),
        (models.ReporteConvenioImpactoPeriodo.concepto, concepto),
        (models.ReporteConvenioImpactoPeriodo.efecto, efecto),
    ):
        if value is not None:
            query = query.filter(field == value)
    return query.order_by(
        models.ReporteConvenioImpactoPeriodo.id_proyecto,
        models.ReporteConvenioImpactoPeriodo.anio,
        models.ReporteConvenioImpactoPeriodo.mes,
        models.ReporteConvenioImpactoPeriodo.concepto,
    ).all()


@router.get(
    "/reportes/convenios/cobertura-impactos",
    response_model=list[schemas.ConvenioCoberturaImpactoResponse],
)
def reporte_convenios_cobertura_impactos(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    ambito: str | None = None,
    concepto: str | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ConvenioCoberturaImpacto)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(
            models.ConvenioCoberturaImpacto.id_proyecto == id_proyecto
        )
    else:
        query = query.filter(
            models.ConvenioCoberturaImpacto.id_proyecto.in_(
                authorized_project_ids(db, user)
            )
        )
    for field, value in (
        (models.ConvenioCoberturaImpacto.id_entidad, id_entidad),
        (models.ConvenioCoberturaImpacto.ambito, ambito),
        (models.ConvenioCoberturaImpacto.concepto, concepto),
    ):
        if value is not None:
            query = query.filter(field == value)
    return query.order_by(
        models.ConvenioCoberturaImpacto.id_proyecto,
        models.ConvenioCoberturaImpacto.id_entidad,
        models.ConvenioCoberturaImpacto.concepto,
    ).all()


@router.get(
    "/reportes/convenios/colectivos-destino",
    response_model=list[schemas.ConvenioColectivoDestinoResponse],
)
@router.get(
    "/reportes/convenios/destinos",
    response_model=list[schemas.ConvenioColectivoDestinoResponse],
    include_in_schema=False,
)
def reporte_convenios_colectivos_destino(
    id_proyecto: int | None = None,
    id_entidad: int | None = Query(default=None, gt=0),
    id_proyecto_nucleo: int | None = Query(default=None, gt=0),
    id_convenio: int | None = Query(default=None, gt=0),
    id_asamblea: int | None = Query(default=None, gt=0),
    tipo_convenio: str | None = None,
    tipo_cop_operativo: str | None = None,
    destino_superficie: str | None = None,
    anio: int | None = Query(default=None, ge=2000, le=2200),
    mes: int | None = Query(default=None, ge=1, le=12),
    trimestre: int | None = Query(default=None, ge=1, le=4),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.ConvenioColectivoDestino)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(models.ConvenioColectivoDestino.id_proyecto == id_proyecto)
    else:
        query = query.filter(
            models.ConvenioColectivoDestino.id_proyecto.in_(authorized_project_ids(db, user))
        )
    for field, value in (
        (models.ConvenioColectivoDestino.id_entidad, id_entidad),
        (models.ConvenioColectivoDestino.id_proyecto_nucleo, id_proyecto_nucleo),
        (models.ConvenioColectivoDestino.id_convenio, id_convenio),
        (models.ConvenioColectivoDestino.id_asamblea, id_asamblea),
        (models.ConvenioColectivoDestino.tipo_convenio, tipo_convenio),
        (models.ConvenioColectivoDestino.tipo_cop_operativo, tipo_cop_operativo),
        (models.ConvenioColectivoDestino.destino_superficie, destino_superficie),
        (models.ConvenioColectivoDestino.anio, anio),
        (models.ConvenioColectivoDestino.mes, mes),
        (models.ConvenioColectivoDestino.trimestre, trimestre),
    ):
        if value is not None:
            query = query.filter(field == value)
    return query.order_by(
        models.ConvenioColectivoDestino.id_proyecto,
        models.ConvenioColectivoDestino.id_convenio,
        models.ConvenioColectivoDestino.destino_superficie.nulls_last(),
    ).all()


@router.get(
    "/reportes/fifonafe/cobertura",
    response_model=list[schemas.FifonafeCoberturaResponse],
)
def reporte_fifonafe_cobertura(
    id_proyecto: int | None = None,
    ambito: str | None = None,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.FifonafeCobertura)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(models.FifonafeCobertura.id_proyecto == id_proyecto)
    else:
        query = query.filter(
            models.FifonafeCobertura.id_proyecto.in_(authorized_project_ids(db, user))
        )
    if ambito is not None:
        query = query.filter(models.FifonafeCobertura.ambito == ambito)
    return query.order_by(
        models.FifonafeCobertura.id_proyecto, models.FifonafeCobertura.ambito
    ).all()


@router.get(
    "/reportes/fifonafe/indicador-institucional",
    response_model=list[schemas.FifonafeIndicadorInstitucionalResponse],
)
def reporte_fifonafe_indicador_institucional(
    id_proyecto: int | None = None,
    anio: int | None = Query(default=None, ge=2000, le=2200),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    query = db.query(models.FifonafeIndicadorInstitucional)
    if id_proyecto is not None:
        require_project_access(db, user, id_proyecto, load_details=False)
        query = query.filter(
            models.FifonafeIndicadorInstitucional.id_proyecto == id_proyecto
        )
    else:
        query = query.filter(
            models.FifonafeIndicadorInstitucional.id_proyecto.in_(
                authorized_project_ids(db, user)
            )
        )
    if anio is not None:
        query = query.filter(models.FifonafeIndicadorInstitucional.anio == anio)
    return query.order_by(
        models.FifonafeIndicadorInstitucional.id_proyecto,
        models.FifonafeIndicadorInstitucional.anio,
    ).all()


@router.get("/exportaciones/dashboard.csv", responses={
    413: {"description": "La exportación excede filas o bytes; acote los filtros. No se entrega un CSV parcial."},
    504: {"description": "Se excedió el plazo cooperativo de preparación configurado."},
})
def export_dashboard(
    id_proyecto: int | None = None,
    anio: int | None = Query(default=None, ge=2000, le=2200),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
):
    output = None
    try:
        try:
            limits = report_limits.load_limits()
            deadline = time.monotonic() + limits.build_seconds if limits.build_seconds is not None else None
            if id_proyecto is not None:
                require_project_access(db, user, id_proyecto, load_details=False)
                scope = [id_proyecto]
            else:
                scope = authorized_project_ids(db, user)
            # Compilation of the expanded event view dominates this bounded export.
            # SET LOCAL expires with the export transaction, including on errors.
            db.connection().exec_driver_sql("SET LOCAL jit = off")
            query = dashboard_csv.query(db, scope, anio).limit(limits.rows + 1)
            result = db.execute(query.statement, execution_options={"yield_per": limits.batch_rows,
                "stream_results": True, "max_row_buffer": limits.batch_rows})
            try:
                output = report_limits.build_csv(result, limits, deadline=deadline)
            finally:
                result.close()
        finally:
            # This read-only endpoint has completed all DB work. Slow clients
            # retain only the private file, never a dependency-owned cursor.
            db.close()
        return DashboardCsvResponse(output)
    except report_limits.ReportLimitError as exc:
        if output is not None:
            output.close()
        raise HTTPException(exc.status, detail=exc.detail) from exc
    except BaseException:
        if output is not None:
            output.close()
        raise


@router.get("/proyectos/{id_proyecto}/mapa")
def project_map(
    id_proyecto: int,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(auth.RoleChecker(READ_ROLES)),
    incluir_trazos: bool = True,
    simplificar_ddv: bool = False,
):
    require_project_access(db, user, id_proyecto, load_details=False)
    traces = []
    if incluir_trazos:
        traces = db.query(
            models.TrazoProyecto.id_trazo.label("id"),
            models.TrazoProyecto.version.label("nombre"),
            func.ST_AsGeoJSON(models.TrazoProyecto.geometria_linea).label("geometry"),
        ).filter(
            models.TrazoProyecto.id_proyecto == id_proyecto,
            models.TrazoProyecto.activo.is_(True),
        ).all()
    rights_of_way = map_summary.current_right_of_way(db, id_proyecto, simplificar_ddv)
    # Once a project has versioned a destination, a withdrawal must not bring
    # its global legacy geometry back through the fallback. Other projects keep
    # their own fallback and history. Legacy cancellations are scoped likewise.
    nucleus_history = exists().where(models.ProyectoNucleoGeometria.id_proyecto_nucleo == models.ProyectoNucleo.id_proyecto_nucleo).correlate(models.ProyectoNucleo)
    retired_nucleus_legacy = exists().where(
        models.ImportacionFeature.id_importacion == models.ImportacionArchivo.id_importacion,
        models.ImportacionArchivo.id_proyecto == id_proyecto,
        models.ImportacionArchivo.activo.is_(False),
        models.ImportacionArchivo.version_pipeline == 'legacy-v1',
        models.ImportacionArchivo.tipo_objetivo == 'nucleo_agrario',
        models.ImportacionFeature.registro_destino_id == models.NucleoAgrario.id_nucleo,
    ).correlate(models.NucleoAgrario)
    nuclei = db.query(
        models.NucleoAgrario.id_nucleo.label("id"),
        models.NucleoAgrario.nombre_nucleo.label("nombre"),
        func.ST_AsGeoJSON(func.coalesce(
            models.ProyectoNucleoGeometria.geometria_poligono,
            case((~nucleus_history & ~retired_nucleus_legacy, models.NucleoAgrario.geometria_poligono), else_=None),
        )).label("geometry"),
    ).join(
        models.ProyectoNucleo,
        models.ProyectoNucleo.id_nucleo == models.NucleoAgrario.id_nucleo,
    ).outerjoin(
        models.ProyectoNucleoGeometria,
        and_(
            models.ProyectoNucleoGeometria.id_proyecto_nucleo
            == models.ProyectoNucleo.id_proyecto_nucleo,
            models.ProyectoNucleoGeometria.activo.is_(True),
            models.ProyectoNucleoGeometria.es_vigente.is_(True),
        ),
    ).filter(
        models.ProyectoNucleo.id_proyecto == id_proyecto,
        models.ProyectoNucleo.activo.is_(True),
        models.NucleoAgrario.activo.is_(True),
    ).distinct().all()
    # Reuse administrative membership; sharing a nucleus is insufficient.
    parcel_universe = table(
        "vw_gis_parcela_proyecto",
        column("id_proyecto"), column("id_proyecto_nucleo"), column("id_parcela"),
    )
    parcel_history = exists().where(
        models.ProyectoParcelaGeometria.id_proyecto_nucleo == parcel_universe.c.id_proyecto_nucleo,
        models.ProyectoParcelaGeometria.id_parcela == models.Parcela.id_parcela,
    ).correlate(parcel_universe, models.Parcela)
    retired_parcel_legacy = exists().where(
        models.ImportacionFeature.id_importacion == models.ImportacionArchivo.id_importacion,
        models.ImportacionArchivo.id_proyecto == id_proyecto,
        models.ImportacionArchivo.activo.is_(False),
        models.ImportacionArchivo.version_pipeline == 'legacy-v1',
        models.ImportacionArchivo.tipo_objetivo == 'parcela',
        models.ImportacionFeature.registro_destino_id == models.Parcela.id_parcela,
    ).correlate(models.Parcela)
    parcel_geometry = func.coalesce(
        models.ProyectoParcelaGeometria.geometria_poligono,
        case((~parcel_history & ~retired_parcel_legacy, models.Parcela.geometria_poligono), else_=None),
    )
    parcels = db.query(
        models.Parcela.id_parcela.label("id"),
        func.coalesce(
            models.Parcela.no_parcela,
            func.concat("Parcela ", models.Parcela.id_parcela),
        ).label("nombre"),
        func.ST_AsGeoJSON(parcel_geometry).label("geometry"),
    ).join(
        parcel_universe,
        parcel_universe.c.id_parcela == models.Parcela.id_parcela,
    ).outerjoin(
        models.ProyectoParcelaGeometria,
        and_(
            models.ProyectoParcelaGeometria.id_proyecto_nucleo
            == parcel_universe.c.id_proyecto_nucleo,
            models.ProyectoParcelaGeometria.id_parcela == models.Parcela.id_parcela,
            models.ProyectoParcelaGeometria.activo.is_(True),
            models.ProyectoParcelaGeometria.es_vigente.is_(True),
        ),
    ).filter(
        parcel_universe.c.id_proyecto == id_proyecto,
        parcel_geometry.is_not(None),
    ).distinct().all()

    # Only ST_AsGeoJSON supplies the geometry fragment. Encode every label
    # separately so data cannot change the JSON structure. Avoid materializing
    # millions of coordinate pairs in Python and serializing them again.
    body = bytearray(b'{"type":"FeatureCollection","features":[')
    first = True
    for kind, rows in (("trazo_proyecto", traces), ("derecho_via_proyecto", rights_of_way),
                       ("nucleo_agrario", nuclei), ("parcela", parcels)):
        for row in rows:
            if not row.geometry and kind in ("nucleo_agrario", "parcela"):
                continue
            if not first:
                body.extend(b",")
            first = False
            metadata = json.dumps({
                "type": "Feature", "id": f"{kind}:{row.id}",
                "properties": {"tipo": kind, "id": row.id, "nombre": str(row.nombre)},
            }, ensure_ascii=False, separators=(",", ":"))
            body.extend(metadata[:-1].encode())
            body.extend(b',"geometry":')
            body.extend((row.geometry or "null").encode())
            body.extend(b"}")
    body.extend(b"]}")
    return Response(content=bytes(body), media_type="application/json")


@router.get("/proyectos/{id_proyecto}/resumen-ampliado/origenes")
def expanded_sources(id_proyecto: int, tipo: str = Query(..., pattern="^(parcelas|afectaciones|pagos|sensibilizacion|caminamiento|asambleas|convocatorias)$"),
                     skip: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=200),
                     db: Session = Depends(get_db), user=Depends(auth.RoleChecker(["admin", "operador", "visualizador"]))):
    require_project_access(db,user,id_proyecto,load_details=False)
    from ..services.project_overview import overview_sources
    return overview_sources(db,id_proyecto,tipo,skip,limit)
