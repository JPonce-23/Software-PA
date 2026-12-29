"""Staging, preview and explicit confirmation for all GIS targets."""

import json
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from pydantic import Field
from sqlalchemy import func
from sqlalchemy.orm import Session, defer, raiseload

from .. import auth, models, schemas
from ..database import get_db
from ..services import geospatial_imports as service
from ..services import gis_reconciliation as reconciliation
from ..services import gis_history as history
from ..services import gis_read_models as reads
from ..services.access import require_project_access


GIS_ROLES = ["admin", "geografo"]
require_gis_management = auth.RoleChecker(GIS_ROLES)
# Every route here exposes staging or management data, including historical reads.
router = APIRouter(
    tags=["Importaciones geoespaciales"],
    dependencies=[Depends(require_gis_management)],
)


@router.get(
    "/proyectos/{id_proyecto}/importaciones",
    response_model=list[schemas.ImportacionArchivoResponse],
    responses=reads.TOTAL_COUNT_RESPONSE,
)
def list_imports(
    id_proyecto: int,
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=200),
    incluir_inactivas: bool = Query(False),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    require_project_access(db, user, id_proyecto, load_details=False)
    query = db.query(models.ImportacionArchivo).options(raiseload("*")).filter(
        models.ImportacionArchivo.id_proyecto == id_proyecto,
    )
    if not incluir_inactivas:
        query = query.filter(models.ImportacionArchivo.activo.is_(True))
    response.headers["X-Total-Count"] = str(query.count())
    return query.order_by(
        models.ImportacionArchivo.fecha_carga.desc(), models.ImportacionArchivo.id_importacion.desc(),
    ).offset(skip).limit(limit).all()


@router.post(
    "/proyectos/{id_proyecto}/geoespacial/ddv/importaciones",
    response_model=schemas.ImportacionArchivoResponse,
    status_code=201,
)
async def stage_ddv_import(
    id_proyecto: int,
    request: Request,
    fuente: str = Form(...),
    fecha_fuente: date | None = Form(default=None),
    archivo: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    fields = [key for key, _ in (await request.form()).multi_items()]
    if sorted(fields) != sorted(set(fields)) or set(fields) - {
        "fuente", "fecha_fuente", "archivo"
    }:
        raise HTTPException(
            status_code=422,
            detail="El DDV solo admite archivo, fuente y fecha_fuente",
        )
    return await service.stage_ddv_import(
        db, id_proyecto, fuente, fecha_fuente, archivo, user
    )


@router.post(
    "/proyectos/{id_proyecto}/geoespacial/nucleos/importaciones",
    response_model=schemas.ImportacionArchivoResponse,
    status_code=201,
)
async def stage_nucleus_import(
    id_proyecto: int,
    request: Request,
    fuente: str = Form(...),
    alcance_entrega: Literal["completa", "parcial"] = Form(...),
    fecha_fuente: date | None = Form(default=None),
    archivo: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    fields = [key for key, _ in (await request.form()).multi_items()]
    if sorted(fields) != sorted(set(fields)) or set(fields) - {
        "fuente", "fecha_fuente", "archivo", "alcance_entrega"
    }:
        raise HTTPException(
            status_code=422,
            detail="Los núcleos solo admiten archivo, fuente, fecha_fuente y alcance_entrega",
        )
    return await service.stage_nucleus_import(
        db, id_proyecto, fuente, fecha_fuente, archivo, user, scope=alcance_entrega
    )


@router.post(
    "/proyectos/{id_proyecto}/geoespacial/parcelas/importaciones",
    response_model=schemas.ImportacionArchivoResponse,
    status_code=201,
)
async def stage_parcel_import(
    id_proyecto: int,
    request: Request,
    fuente: str = Form(...),
    alcance_entrega: Literal["completa", "parcial"] = Form(...),
    fecha_fuente: date | None = Form(default=None),
    archivo: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    fields = [key for key, _ in (await request.form()).multi_items()]
    if sorted(fields) != sorted(set(fields)) or set(fields) - {
        "fuente", "fecha_fuente", "archivo", "alcance_entrega"
    }:
        raise HTTPException(
            status_code=422,
            detail="Las parcelas solo admiten archivo, fuente, fecha_fuente y alcance_entrega",
        )
    return await service.stage_parcel_import(
        db, id_proyecto, fuente, fecha_fuente, archivo, user, scope=alcance_entrega
    )


@router.post(
    "/proyectos/{id_proyecto}/importaciones",
    response_model=schemas.ImportacionArchivoResponse,
    status_code=201,
)
async def stage_import(
    id_proyecto: int,
    tipo_objetivo: str = Form(...),
    fuente: str = Form(...),
    fecha_fuente: date | None = Form(default=None),
    mapeo: str = Form(default="{}"),
    archivo: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    try:
        mapping = json.loads(mapeo)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=422, detail="El mapeo no es JSON válido") from exc
    if not isinstance(mapping, dict) or any(
        not isinstance(key, str) or not isinstance(value, str)
        for key, value in mapping.items()
    ):
        raise HTTPException(status_code=422, detail="El mapeo debe ser objeto texto:texto")
    return await service.stage_import(
        db,
        id_proyecto,
        tipo_objetivo,
        fuente,
        fecha_fuente,
        mapping,
        archivo,
        user,
    )


@router.get(
    "/importaciones/{id_importacion}",
    response_model=schemas.ImportacionArchivoResponse,
)
def get_import(
    id_importacion: int,
    incluir_inactivas: bool = Query(False),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    return service.require_import_access(
        db, id_importacion, user, incluir_inactivas=incluir_inactivas, load_details=False,
    )


@router.get(
    "/importaciones/{id_importacion}/features",
    response_model=list[schemas.ImportacionFeatureResponse],
    responses=reads.TOTAL_COUNT_RESPONSE,
)
def preview_features(
    id_importacion: int,
    response: Response,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    estado_conciliacion: str | None = Query(default=None),
    incluir_inactivas: bool = Query(False),
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    service.require_import_access(
        db, id_importacion, user, incluir_inactivas=incluir_inactivas, load_details=False,
    )
    query = db.query(models.ImportacionFeature).filter(
        models.ImportacionFeature.id_importacion == id_importacion
    )
    if estado_conciliacion is not None:
        query = query.filter(models.ImportacionFeature.estado_conciliacion == estado_conciliacion)
    response.headers["X-Total-Count"] = str(query.with_entities(models.ImportacionFeature.id_importacion_feature).count())
    records = query.options(
        defer(models.ImportacionFeature.geometria_original, raiseload=True),
        defer(models.ImportacionFeature.geometria_normalizada, raiseload=True),
        defer(models.ImportacionFeature.geometria_trabajo, raiseload=True),
    ).order_by(models.ImportacionFeature.indice_feature).offset(skip).limit(limit).all()
    return reads.feature_previews(db, records)


@router.post("/importaciones/{id_importacion}/baja", response_model=schemas.ImportacionArchivoResponse)
def baja_import(id_importacion: int, data: schemas.BajaRequest,
                db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    return service.baja_import(db, id_importacion, data, user)


@router.post(
    "/importaciones/{id_importacion}/confirmar",
    response_model=schemas.ImportacionArchivoResponse,
)
def confirm_import(
    id_importacion: int,
    data: schemas.ImportacionConfirmarRequest,
    db: Session = Depends(get_db),
    user: models.Usuario = Depends(require_gis_management),
):
    return service.confirm_import(db, id_importacion, data, user)


@router.get("/proyectos/{id_proyecto}/geoespacial/configuracion", response_model=schemas.ConfiguracionGisResponse)
def get_gis_configuration(id_proyecto: int, db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    require_project_access(db,user,id_proyecto)
    return {"id_proyecto":id_proyecto,"srid_trabajo":reconciliation.working_srid(db,id_proyecto)}


@router.put("/proyectos/{id_proyecto}/geoespacial/configuracion", response_model=schemas.ConfiguracionGisResponse)
def configure_gis(id_proyecto: int, data: schemas.ConfiguracionGisRequest, db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    return reconciliation.configure_project(db,id_proyecto,data.srid_trabajo,user)


@router.get("/importaciones/{id_importacion}/resumen")
def get_reconciliation_summary(id_importacion: int, incluir_inactivas: bool=Query(False), db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    record=service.require_import_access(db,id_importacion,user,incluir_inactivas=incluir_inactivas)
    if record.tipo_objetivo not in reconciliation.RECONCILIATION_TARGETS:
        return record.reporte
    return reconciliation.reconciliation_summary(db,record)


@router.get("/importaciones/{id_importacion}/features/{id_feature}/candidatos", response_model=list[schemas.CandidatoGisResponse])
def get_feature_candidates(id_importacion: int, id_feature: int, incluir_inactivas: bool=Query(False), db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    service.require_import_access(db,id_importacion,user,incluir_inactivas=incluir_inactivas)
    records = db.query(models.ImportacionFeatureCandidato).filter_by(id_importacion=id_importacion,id_importacion_feature=id_feature).order_by(models.ImportacionFeatureCandidato.id_candidato).all()
    return reads.with_actor(db, records, schemas.CandidatoGisResponse, "id_usuario_revision", "usuario_revision_nombre")


@router.post("/importaciones/{id_importacion}/features/{id_feature}/decisiones", response_model=schemas.ImportacionFeatureResponse)
def decide_feature(id_importacion: int, id_feature: int, data: schemas.DecisionGisRequest, db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    return reconciliation.decide(db,id_importacion,id_feature,data,user)


@router.get("/importaciones/{id_importacion}/features/{id_feature}/decisiones", response_model=list[schemas.DecisionGisResponse])
def get_feature_decisions(id_importacion: int, id_feature: int, incluir_inactivas: bool=Query(False), db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    service.require_import_access(db,id_importacion,user,incluir_inactivas=incluir_inactivas)
    feature=db.query(models.ImportacionFeature).filter_by(id_importacion=id_importacion,id_importacion_feature=id_feature).first()
    if feature is None: raise HTTPException(404,"Feature no encontrada")
    records = db.query(models.ImportacionFeatureDecision).filter_by(id_importacion_feature=id_feature).order_by(models.ImportacionFeatureDecision.id_decision).all()
    return reads.with_actor(db, records, schemas.DecisionGisResponse)


def _geometries(db, user, id_importacion, ids, incluir_inactivas):
    service.require_import_access(
        db, id_importacion, user, incluir_inactivas=incluir_inactivas, load_details=False,
    )
    feature = models.ImportacionFeature
    rows = db.query(
        feature.id_importacion_feature, func.ST_AsGeoJSON(feature.geometria_normalizada, 15),
    ).filter(feature.id_importacion == id_importacion, feature.id_importacion_feature.in_(ids))
    return [
        {"type": "Feature", "id": key, "properties": {}, "geometry": json.loads(geo) if geo else None}
        for key, geo in rows
    ]


@router.get("/importaciones/{id_importacion}/features/geometrias")
def get_feature_geometries(
    id_importacion: int,
    id_feature: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Query(..., min_length=1, max_length=100),
    incluir_inactivas: bool = Query(False),
    db: Session = Depends(get_db), user: models.Usuario = Depends(require_gis_management),
):
    """Return each matching feature once. Omit missing IDs and IDs from other imports."""
    return _geometries(db, user, id_importacion, id_feature, incluir_inactivas)


@router.get('/importaciones/{id_importacion}/features/{id_feature}/geometria')
def get_feature_geometry(id_importacion: int,id_feature: int,incluir_inactivas: bool=Query(False), db: Session=Depends(get_db),user: models.Usuario=Depends(require_gis_management)):
    rows = _geometries(db, user, id_importacion, [id_feature], incluir_inactivas)
    if not rows:
        raise HTTPException(404, 'Feature no encontrada')
    return rows[0]


@router.post('/importaciones/{id_importacion}/reconciliar', response_model=schemas.CicloGisResponse, status_code=201)
def reconcile_import(id_importacion: int, data: schemas.ReconciliarGisRequest,
                     db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    cycle = history.reconcile(db,id_importacion,data,user)
    return reads.cycle_previews(db,[cycle])[0]


@router.get('/importaciones/{id_importacion}/conciliaciones', response_model=list[schemas.CicloGisResponse], responses=reads.TOTAL_COUNT_RESPONSE)
def list_cycles(id_importacion: int, response: Response, skip: int=Query(0,ge=0), limit: int=Query(100,ge=1,le=200),
                incluir_inactivas: bool = Query(False),
    db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    record = service.require_import_access(db,id_importacion,user,incluir_inactivas=incluir_inactivas)
    query = db.query(models.ImportacionConciliacionCiclo).filter_by(id_importacion=id_importacion)
    response.headers["X-Total-Count"] = str(query.count())
    records = query.order_by(models.ImportacionConciliacionCiclo.numero_ciclo).offset(skip).limit(limit).all()
    return reads.cycle_previews(db,records,record.tipo_objetivo)


@router.get('/importaciones/{id_importacion}/conciliaciones/{id_ciclo}',response_model=schemas.DetalleCicloGisResponse)
def get_cycle(id_importacion: int, id_ciclo: int, incluir_inactivas: bool=Query(False), db: Session=Depends(get_db),
              user: models.Usuario=Depends(require_gis_management)):
    return reads.cycle_detail(db,service.require_import_access(db,id_importacion,user,incluir_inactivas=incluir_inactivas),id_ciclo)


@router.get('/proyectos/{id_proyecto}/geoespacial/revisiones',response_model=list[schemas.RevisionGisResponse], responses=reads.TOTAL_COUNT_RESPONSE)
def list_revisions(id_proyecto: int, response: Response, estado: Literal['pendiente','revisado','no_aplica','aplicado'] | None=None,
                   tipo_cambio: str | None=None, objetivo: Literal['ddv','nucleo','parcela'] | None=None,
                   id_proyecto_nucleo: int | None=None, desde: datetime | None=None, hasta: datetime | None=None,
                   skip: int=Query(0,ge=0), limit: int=Query(100,ge=1,le=200),
                   db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    from sqlalchemy import text
    require_project_access(db,user,id_proyecto)
    clauses=['id_proyecto=:project']
    params={'project':id_proyecto,'skip':skip,'limit':limit}
    for name,value in [('estado_revision',estado),('tipo_cambio',tipo_cambio),('objetivo',objetivo),('id_proyecto_nucleo',id_proyecto_nucleo)]:
        if value is not None:
            clauses.append(f'{name}=:{name}')
            params[name]=value
    for name,value,operator in [('desde',desde,'>='),('hasta',hasta,'<=')]:
        if value is not None:
            clauses.append(f'creado_en {operator} :{name}')
            params[name]=value
    where = ' AND '.join(clauses)
    response.headers["X-Total-Count"] = str(db.execute(text(
        'SELECT count(*) FROM vw_revision_cambio_gis_estado WHERE ' + where), params).scalar_one())
    rows = [dict(row) for row in db.execute(text('SELECT * FROM vw_revision_cambio_gis_estado WHERE '+
        where+' ORDER BY id_revision DESC OFFSET :skip LIMIT :limit'),params).mappings()]
    return reads.revisions(db, rows)


@router.get('/geoespacial/revisiones/{id_revision}',response_model=schemas.DetalleRevisionGisResponse)
def get_revision(id_revision: int, db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    return reads.revision_detail(db,id_revision,user)


@router.post('/geoespacial/revisiones/{id_revision}/decisiones', response_model=schemas.RevisionGisDecisionResponse, status_code=201)
def decide_revision(id_revision: int, data: schemas.RevisionGisDecisionRequest,
                    db: Session=Depends(get_db), user: models.Usuario=Depends(require_gis_management)):
    decision = history.decide_revision(db,id_revision,data,user)
    return reads.with_actor(db, [decision], schemas.RevisionGisDecisionResponse)[0]
