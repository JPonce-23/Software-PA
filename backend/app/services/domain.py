"""Transactional services for the target administrative domain."""

from collections import Counter
from datetime import datetime, timezone
from typing import Any, TypeVar

from fastapi import HTTPException
from geoalchemy2.elements import WKTElement
from sqlalchemy import Numeric, and_, cast, func, or_, text
from sqlalchemy.orm import Session

from .. import models, schemas
from .access import (
    filter_persons_by_read_access,
    require_affectation_access,
    require_agreement_access,
    require_agricultural_unit_access,
    require_assembly_access,
    require_fifonafe_access,
    require_indemnity_access,
    require_nucleus_access,
    require_parcel_access,
    require_payment_access,
    require_person_access,
    lock_person_relations,
    require_project_access,
    require_project_nucleus_access,
    require_ran_procedure_access,
)
from .common import apply_update, commit_or_conflict, mark_inactive, set_audit_context


T = TypeVar("T")
RAN_NUCLEI_SOURCE = "RAN_PHINA_CATALOGO_NUCLEOS"


def list_ran_nuclei_catalog(
    db: Session,
    *,
    state_id: int | None = None,
    municipality_id: int | None = None,
    name_query: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return the bounded national RAN nuclei catalog as an API projection."""
    tenure = models.CatalogoOperativo
    query = (
        db.query(
            models.NucleoAgrario.id_nucleo.label("id_nucleo"),
            models.NucleoAgrario.nombre_nucleo.label("nombre_nucleo"),
            models.NucleoAgrario.id_tipo_tenencia.label("id_tipo_tenencia"),
            tenure.codigo.label("codigo_tipo_tenencia"),
            tenure.nombre.label("tipo_tenencia"),
            models.Municipio.id_municipio.label("id_municipio"),
            models.Municipio.nombre.label("municipio"),
            models.EntidadFederativa.id_entidad.label("id_entidad"),
            models.EntidadFederativa.nombre.label("entidad"),
            models.NucleoAgrario.id_nucleo_fuente.label("id_nucleo_fuente"),
        )
        .join(
            models.Municipio,
            models.Municipio.id_municipio == models.NucleoAgrario.id_municipio,
        )
        .join(
            models.EntidadFederativa,
            models.EntidadFederativa.id_entidad == models.Municipio.id_entidad,
        )
        .join(
            tenure,
            tenure.id_catalogo_opcion == models.NucleoAgrario.id_tipo_tenencia,
        )
        .filter(
            models.NucleoAgrario.activo.is_(True),
            models.NucleoAgrario.fuente_datos == RAN_NUCLEI_SOURCE,
            tenure.tipo_catalogo == "tipo_tenencia",
            tenure.codigo.in_(("ejido", "comunidad")),
        )
    )
    if state_id is not None:
        query = query.filter(models.Municipio.id_entidad == state_id)
    if municipality_id is not None:
        query = query.filter(models.NucleoAgrario.id_municipio == municipality_id)
    if name_query is not None:
        normalized_query = name_query.strip().lower()
        if not normalized_query:
            return []
        query = query.filter(
            func.lower(func.btrim(models.NucleoAgrario.nombre_nucleo)).contains(
                normalized_query,
                autoescape=True,
            )
        )
    rows = query.order_by(
        func.lower(func.btrim(models.NucleoAgrario.nombre_nucleo)),
        models.NucleoAgrario.id_nucleo,
    ).limit(limit).all()
    return [dict(row._mapping) for row in rows]


def require_catalog_option(
    db: Session,
    catalog_type: str,
    *,
    option_id: int | None = None,
    code: str | None = None,
    required: bool = False,
) -> models.CatalogoOperativo | None:
    query = db.query(models.CatalogoOperativo).filter(
        models.CatalogoOperativo.tipo_catalogo == catalog_type,
        models.CatalogoOperativo.activo.is_(True),
    )
    if option_id is not None:
        query = query.filter(models.CatalogoOperativo.id_catalogo_opcion == option_id)
    elif code:
        query = query.filter(models.CatalogoOperativo.codigo == code)
    elif not required:
        return None
    else:
        raise HTTPException(status_code=422, detail=f"Se requiere catálogo {catalog_type}")
    option = query.first()
    if option is None:
        raise HTTPException(
            status_code=422,
            detail=f"Opción activa inválida para el catálogo {catalog_type}",
        )
    return option


def _catalog_id(db: Session, catalog_type: str, code: str) -> int:
    return require_catalog_option(
        db, catalog_type, code=code, required=True
    ).id_catalogo_opcion


def create_catalog_option(
    db: Session, data: schemas.CatalogoOperativoCreate, user: models.Usuario
) -> models.CatalogoOperativo:
    entity = models.CatalogoOperativo(
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El código de catálogo ya existe")


def update_catalog_option(
    db: Session,
    entity: models.CatalogoOperativo,
    data: schemas.CatalogoOperativoUpdate,
    user: models.Usuario,
) -> models.CatalogoOperativo:
    values = data.model_dump(exclude_unset=True, exclude={"observaciones", "motivo_baja"})
    set_audit_context(db, user.id_usuario)
    if values.pop("activo", None) is False and entity.activo:
        mark_inactive(entity, user.id_usuario, data.motivo_baja or "Desactivación administrativa")
    for key, value in values.items():
        setattr(entity, key, value)
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(db, "No fue posible actualizar el catálogo")
    db.refresh(entity)
    return entity


def _audit_values(user_id: int, data: schemas.BaseModel | None = None) -> dict[str, Any]:
    values = {"creado_por": user_id}
    if data is not None and hasattr(data, "observaciones"):
        values["observaciones"] = data.observaciones
    return values


def _persist(db: Session, entity: T, user_id: int, detail: str) -> T:
    set_audit_context(db, user_id)
    db.add(entity)
    commit_or_conflict(db, detail)
    db.refresh(entity)
    return entity


def _update(db: Session, entity: T, data: schemas.BaseModel, user_id: int) -> T:
    set_audit_context(db, user_id)
    apply_update(entity, data, user_id)
    commit_or_conflict(db)
    db.refresh(entity)
    return entity


def logical_delete(db: Session, entity: Any, user_id: int, motivo: str) -> None:
    set_audit_context(db, user_id)
    mark_inactive(entity, user_id, motivo)
    commit_or_conflict(db, "No es posible dar de baja el recurso")


def create_project(
    db: Session, data: schemas.ProyectoCreate, user: models.Usuario
) -> models.Proyecto:
    entity = models.Proyecto(
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "La clave de proyecto ya existe")


def create_nucleus(
    db: Session, data: schemas.NucleoAgrarioCreate, user: models.Usuario
) -> models.NucleoAgrario:
    option = require_catalog_option(
        db,
        "tipo_tenencia",
        option_id=data.id_tipo_tenencia,
        required=True,
    )
    values = data.model_dump(exclude={"observaciones", "id_tipo_tenencia"})
    entity = models.NucleoAgrario(
        **values,
        id_tipo_tenencia=option.id_catalogo_opcion,
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El núcleo agrario ya existe")


def update_nucleus(
    db: Session,
    entity: models.NucleoAgrario,
    data: schemas.NucleoAgrarioUpdate,
    user: models.Usuario,
) -> models.NucleoAgrario:
    values = data.model_dump(exclude_unset=True, exclude={"observaciones"})
    if "id_tipo_tenencia" in values:
        option = require_catalog_option(
            db, "tipo_tenencia",
            option_id=values.pop("id_tipo_tenencia", None),
            required=True,
        )
        values["id_tipo_tenencia"] = option.id_catalogo_opcion
    set_audit_context(db, user.id_usuario)
    for key, value in values.items():
        setattr(entity, key, value)
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(db, "El núcleo o su tenencia no son válidos")
    db.refresh(entity)
    return entity


def update_nucleus_geometry(
    db: Session,
    nucleus: models.NucleoAgrario,
    data: schemas.GeometriaPoligonoUpdate,
    user: models.Usuario,
) -> models.NucleoAgrario:
    set_audit_context(db, user.id_usuario)
    nucleus.geometria_poligono = (
        WKTElement(data.geometria_wkt, srid=4326)
        if data.geometria_wkt
        else None
    )
    nucleus.fuente_geometria = data.fuente_geometria
    nucleus.fecha_fuente_geometria = data.fecha_fuente_geometria
    nucleus.actualizado_en = datetime.now(timezone.utc)
    nucleus.actualizado_por = user.id_usuario
    commit_or_conflict(db, "La geometría del núcleo no es válida")
    db.refresh(nucleus)
    return nucleus


def create_project_nucleus(
    db: Session,
    project_id: int,
    data: schemas.ProyectoNucleoCreate,
    user: models.Usuario,
) -> models.ProyectoNucleo:
    require_project_access(db, user, project_id, mode="capture")
    nucleus = db.query(models.NucleoAgrario).filter(
        models.NucleoAgrario.id_nucleo == data.id_nucleo,
        models.NucleoAgrario.activo.is_(True),
    ).first()
    if nucleus is None:
        raise HTTPException(status_code=404, detail="Núcleo no encontrado")
    set_audit_context(db, user.id_usuario)
    residence = require_catalog_option(
        db, "residencia", option_id=data.id_residencia, required=False
    )
    record = models.ProyectoNucleo(
        id_proyecto=project_id,
        id_nucleo=data.id_nucleo,
        id_residencia=residence.id_catalogo_opcion if residence else None,
        total_cops_planeados=data.total_cops_planeados,
        afecta_tuc=data.afecta_tuc,
        id_motivo_no_afecta_tuc=data.id_motivo_no_afecta_tuc,
        motivo_no_afecta_tuc_detalle=data.motivo_no_afecta_tuc_detalle,
        tuc_revision_pendiente=data.tuc_revision_pendiente,
        tuc_revision_detalle=data.tuc_revision_detalle,
        **_audit_values(user.id_usuario, data),
    )
    db.add(record)
    try:
        db.flush()
        for reference in data.referencias:
            db.add(
                models.ProyectoNucleoReferencia(
                    id_proyecto_nucleo=record.id_proyecto_nucleo,
                    **reference.model_dump(exclude={"observaciones"}),
                    **_audit_values(user.id_usuario, reference),
                )
            )
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Ya existe un ProyectoNucleo activo o sus referencias se duplican",
        ) from exc
    db.refresh(record)
    return record


def update_project_nucleus(
    db: Session,
    entity: models.ProyectoNucleo,
    data: schemas.ProyectoNucleoUpdate,
    user: models.Usuario,
) -> models.ProyectoNucleo:
    values = data.model_dump(exclude_unset=True, exclude={"observaciones"})
    if "id_residencia" in values:
        option = require_catalog_option(
            db, "residencia", option_id=values.pop("id_residencia"), required=False
        )
        values["id_residencia"] = option.id_catalogo_opcion if option else None
    set_audit_context(db, user.id_usuario)
    for key, value in values.items():
        setattr(entity, key, value)
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(db, "El expediente o su residencia no son válidos")
    db.refresh(entity)
    return entity


def add_reference(
    db: Session,
    project_nucleus_id: int,
    data: schemas.ProyectoNucleoReferenciaCreate,
    user: models.Usuario,
) -> models.ProyectoNucleoReferencia:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    set_audit_context(db, user.id_usuario)
    if data.es_principal:
        now = datetime.now(timezone.utc)
        db.query(models.ProyectoNucleoReferencia).filter(
            models.ProyectoNucleoReferencia.id_proyecto_nucleo
            == project_nucleus_id,
            models.ProyectoNucleoReferencia.tipo_referencia
            == data.tipo_referencia,
            models.ProyectoNucleoReferencia.es_principal.is_(True),
            models.ProyectoNucleoReferencia.activo.is_(True),
        ).update(
            {
                models.ProyectoNucleoReferencia.es_principal: False,
                models.ProyectoNucleoReferencia.actualizado_en: now,
                models.ProyectoNucleoReferencia.actualizado_por: user.id_usuario,
            },
            synchronize_session=False,
        )
    reference = models.ProyectoNucleoReferencia(
        id_proyecto_nucleo=project_nucleus_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    db.add(reference)
    commit_or_conflict(db, "La referencia activa ya existe")
    db.refresh(reference)
    return reference


def create_responsible(
    db: Session,
    project_nucleus_id: int,
    data: schemas.ProyectoNucleoResponsableCreate,
    user: models.Usuario,
) -> models.ProyectoNucleoResponsable:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    set_audit_context(db, user.id_usuario)
    if data.es_principal:
        now = datetime.now(timezone.utc)
        db.query(models.ProyectoNucleoResponsable).filter(
            models.ProyectoNucleoResponsable.id_proyecto_nucleo == project_nucleus_id,
            models.ProyectoNucleoResponsable.activo.is_(True),
            models.ProyectoNucleoResponsable.es_principal.is_(True),
        ).update(
            {
                models.ProyectoNucleoResponsable.es_principal: False,
                models.ProyectoNucleoResponsable.actualizado_en: now,
                models.ProyectoNucleoResponsable.actualizado_por: user.id_usuario,
            },
            synchronize_session=False,
        )
    entity = models.ProyectoNucleoResponsable(
        id_proyecto_nucleo=project_nucleus_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El responsable no es válido")


def search_persons(
    db: Session, criteria: schemas.PersonaBusquedaParametros, user: models.Usuario,
):
    """Search a minimal projection of readable active people in one SQL query."""
    person = models.Persona
    query = db.query(person.id_persona, person.nombre, person.apellido_paterno,
                     person.apellido_materno, person.curp, person.rfc)
    query = filter_persons_by_read_access(query, db, user)
    if criteria.curp is not None:
        query = query.filter(func.upper(func.btrim(person.curp)) == criteria.curp)
    elif criteria.rfc is not None:
        query = query.filter(func.upper(func.btrim(person.rfc)) == criteria.rfc)
    else:
        for word in criteria.q.split():
            # Explicit escape character; %, _ and backslash are literal input.
            literal = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            pattern = f"%{literal}%"
            query = query.filter(or_(*(column.ilike(pattern, escape="\\") for column in (
                person.nombre, person.apellido_paterno, person.apellido_materno,
            ))))
    return query.order_by(
        func.lower(person.apellido_paterno).asc().nulls_last(),
        func.lower(person.apellido_materno).asc().nulls_last(),
        func.lower(person.nombre), person.id_persona,
    ).offset(criteria.skip).limit(criteria.limit).all()


def create_person(
    db: Session, data: schemas.PersonaCreate, user: models.Usuario
) -> models.Persona:
    entity = models.Persona(
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "La persona ya existe")


def _require_person_references(db: Session, records: list, user: models.Usuario) -> dict[int, int | None]:
    """Authorize new identity references before any link can grant visibility.

    Lock a batch in identifier order, matching migration 018's relation locks.
    A link only requires legitimate reading plus capture on its target resource;
    it does not authorize changes to the person's globally shared fields.
    """
    person_ids = set()
    holders: dict[int, int | None] = {}
    for record in records:
        for field in ("id_persona", "id_persona_beneficiaria"):
            value = getattr(record, field, None)
            if value is not None:
                person_ids.add(value)
        holder_id = getattr(record, "id_parcela_titular", None)
        if holder_id is not None:
            holders[holder_id] = None
    if holders:
        holder = models.ParcelaTitular
        for key, person in db.query(holder.id_parcela_titular, holder.id_persona).filter(
            holder.id_parcela_titular.in_(holders.keys()), holder.activo.is_(True),
        ):
            holders[key] = person
            person_ids.add(person)
        # For admins leave missing references to the existing domain/FK checks.
        if user.rol != "admin" and None in holders.values():
            raise HTTPException(status_code=409, detail="Titularidad inexistente o inactiva")
    for person_id in sorted(person_ids):
        lock_person_relations(db, person_id)
    if user.rol != "admin":
        for person_id in sorted(person_ids):
            require_person_access(db, user, person_id, mode="link", lock=True)
    return holders


def get_person(db: Session, person_id: int, user: models.Usuario) -> models.Persona:
    return require_person_access(db, user, person_id)


def update_person(
    db: Session,
    person: models.Persona,
    data: schemas.PersonaUpdate,
    user: models.Usuario,
) -> models.Persona:
    person = require_person_access(db, user, person.id_persona, mode="capture", lock=True)
    return _update(db, person, data, user.id_usuario)


def deactivate_person(
    db: Session, person: models.Persona, user: models.Usuario, reason: str
) -> None:
    # This is deliberately a separate statement: under READ COMMITTED, once a
    # concurrent relation releases the same DB advisory lock, the following
    # query receives a fresh snapshot and cannot miss the committed relation.
    db.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended('software-pa:persona-relaciones:' || :person_id, 0))"
        ),
        {"person_id": str(person.id_persona)},
    )
    has_active_relations = db.execute(
        text("SELECT fn_persona_tiene_relaciones_activas(:person_id)"),
        {"person_id": person.id_persona},
    ).scalar_one()
    if has_active_relations:
        raise HTTPException(
            status_code=409,
            detail="La persona mantiene relaciones activas y no puede darse de baja",
        )
    logical_delete(db, person, user.id_usuario, reason)


def reactivate_person(
    db: Session, person_id: int, user: models.Usuario
) -> models.Persona:
    person = db.query(models.Persona).filter(
        models.Persona.id_persona == person_id
    ).with_for_update().first()
    if person is None:
        raise HTTPException(status_code=404, detail="Persona no encontrada")
    if person.activo:
        db.rollback()
        raise HTTPException(status_code=409, detail="La persona ya está activa")
    set_audit_context(db, user.id_usuario)
    person.activo = True
    person.fecha_baja = None
    person.id_usuario_baja = None
    person.motivo_baja = None
    person.actualizado_en = datetime.now(timezone.utc)
    person.actualizado_por = user.id_usuario
    commit_or_conflict(db, "No fue posible reactivar la persona")
    db.refresh(person)
    return person


def create_orv(
    db: Session,
    project_nucleus_id: int,
    data: schemas.OrvCreate,
    user: models.Usuario,
) -> models.Orv:
    project_nucleus = require_project_nucleus_access(
        db, user, project_nucleus_id, mode="capture"
    )
    state_id = data.id_estado_registral
    if state_id is not None:
        state_id = require_catalog_option(
            db, "estado_registral_orv", option_id=state_id, required=True
        ).id_catalogo_opcion
    values = data.model_dump(exclude={"observaciones", "id_estado_registral"})
    entity = models.Orv(
        id_nucleo=project_nucleus.id_nucleo,
        **values,
        id_estado_registral=state_id,
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El ORV activo se duplica")


def update_orv(
    db: Session,
    entity: models.Orv,
    data: schemas.OrvUpdate,
    user: models.Usuario,
) -> models.Orv:
    values = data.model_dump(exclude_unset=True, exclude={"observaciones"})
    if "id_estado_registral" in values:
        option = require_catalog_option(
            db, "estado_registral_orv", option_id=values["id_estado_registral"], required=False
        )
        values["id_estado_registral"] = option.id_catalogo_opcion if option else None
    set_audit_context(db, user.id_usuario)
    for key, value in values.items():
        setattr(entity, key, value)
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(db, "El ORV o su estado registral no son válidos")
    db.refresh(entity)
    return entity


def add_orv_member(
    db: Session,
    orv: models.Orv,
    data: schemas.OrvIntegranteCreate,
    user: models.Usuario,
) -> models.OrvIntegrante:
    require_nucleus_access(db, user, orv.id_nucleo, mode="capture")
    require_person_access(db, user, data.id_persona, mode="link", lock=True)
    entity = models.OrvIntegrante(
        id_orv=orv.id_orv,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "El cargo ORV se duplica o traslapa con otra participación activa",
    )


def update_orv_member(
    db: Session,
    entity: models.OrvIntegrante,
    data: schemas.OrvIntegranteUpdate,
    user: models.Usuario,
) -> models.OrvIntegrante:
    values = data.model_dump(exclude_unset=True, exclude={"observaciones"})
    catalog_types = {
        "id_organo": "organo_orv",
        "id_cargo": "cargo_orv",
        "id_calidad": "calidad_integrante_orv",
    }
    for field, catalog_type in catalog_types.items():
        if field in values:
            values[field] = require_catalog_option(
                db, catalog_type, option_id=values[field], required=True
            ).id_catalogo_opcion
    set_audit_context(db, user.id_usuario)
    for key, value in values.items():
        setattr(entity, key, value)
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(
        db, "El cargo ORV se duplica, traslapa o contiene fechas inválidas"
    )
    db.refresh(entity)
    return entity


def _lock_orv_member(db: Session, member_id: int) -> models.OrvIntegrante | None:
    return db.query(models.OrvIntegrante).filter(
        models.OrvIntegrante.id_orv_integrante == member_id
    ).with_for_update().first()


def finalize_orv_member(
    db: Session,
    member_id: int,
    data: schemas.OrvIntegranteFinalizarRequest,
    user: models.Usuario,
) -> models.OrvIntegrante:
    entity = _lock_orv_member(db, member_id)
    if entity is None or not entity.activo:
        raise HTTPException(status_code=404, detail="Integrante ORV no encontrado")
    orv = db.query(models.Orv).filter(
        models.Orv.id_orv == entity.id_orv,
        models.Orv.activo.is_(True),
    ).first()
    if orv is None:
        raise HTTPException(status_code=404, detail="ORV no encontrado")
    require_nucleus_access(db, user, orv.id_nucleo, mode="capture")
    if entity.fecha_fin is not None:
        raise HTTPException(status_code=409, detail="La participación ORV ya está finalizada")
    if entity.fecha_inicio is not None and data.fecha_fin < entity.fecha_inicio:
        raise HTTPException(
            status_code=422,
            detail="La fecha de fin no puede ser anterior a la fecha de inicio",
        )
    finish_type = require_catalog_option(
        db,
        "tipo_fin_orv_integrante",
        option_id=data.id_tipo_fin,
        required=True,
    )
    if finish_type.codigo == "sin_clasificar":
        raise HTTPException(
            status_code=422,
            detail="sin_clasificar se reserva para datos históricos migrados",
        )
    if finish_type.codigo == "otro" and not data.detalle_fin:
        raise HTTPException(
            status_code=422,
            detail="El tipo de finalización otro requiere detalle",
        )
    set_audit_context(db, user.id_usuario)
    entity.fecha_fin = data.fecha_fin
    entity.id_tipo_fin = finish_type.id_catalogo_opcion
    entity.detalle_fin = data.detalle_fin
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(db, "La finalización del integrante ORV no es válida")
    db.refresh(entity)
    return entity


def deactivate_orv_member(
    db: Session,
    member_id: int,
    user: models.Usuario,
    reason: str,
) -> None:
    entity = _lock_orv_member(db, member_id)
    if entity is None or not entity.activo:
        raise HTTPException(status_code=404, detail="Integrante ORV no encontrado")
    logical_delete(db, entity, user.id_usuario, reason)


def reactivate_orv_member(
    db: Session, member_id: int, user: models.Usuario
) -> models.OrvIntegrante:
    entity = _lock_orv_member(db, member_id)
    if entity is None:
        raise HTTPException(status_code=404, detail="Integrante ORV no encontrado")
    if entity.activo:
        db.rollback()
        raise HTTPException(status_code=409, detail="El integrante ORV ya está activo")
    orv = db.query(models.Orv).filter(
        models.Orv.id_orv == entity.id_orv,
        models.Orv.activo.is_(True),
    ).first()
    if orv is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="El ORV no está administrativamente activo")
    set_audit_context(db, user.id_usuario)
    entity.activo = True
    entity.fecha_baja = None
    entity.id_usuario_baja = None
    entity.motivo_baja = None
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(
        db, "La reactivación traslapa con otra participación ORV activa"
    )
    db.refresh(entity)
    return entity


def current_validity_expression(model: Any, start: Any, end: Any):
    """SQL equivalent of models.is_currently_effective using CURRENT_DATE."""
    return and_(
        model.activo.is_(True),
        or_(start.is_(None), start <= func.current_date()),
        or_(end.is_(None), end >= func.current_date()),
    )


def list_orv_members(
    db: Session, orv_id: int, *, include_history: bool, include_deactivated: bool = False
) -> list[dict[str, Any]]:
    query = db.query(models.OrvIntegrante, models.Persona).join(
        models.Persona,
        models.Persona.id_persona == models.OrvIntegrante.id_persona,
    ).filter(
        models.OrvIntegrante.id_orv == orv_id,
        models.Persona.activo.is_(True),
    )
    if not include_deactivated:
        query = query.filter(models.OrvIntegrante.activo.is_(True))
    if not include_history:
        validity = current_validity_expression(
            models.OrvIntegrante,
            models.OrvIntegrante.fecha_inicio,
            models.OrvIntegrante.fecha_fin,
        )
        if include_deactivated:
            validity = or_(models.OrvIntegrante.activo.is_(False), validity)
        query = query.filter(validity)
    rows = query.order_by(
        models.OrvIntegrante.id_organo,
        models.OrvIntegrante.id_cargo,
        models.Persona.nombre,
    ).all()
    return [
        {
            **schemas.OrvIntegranteResponse.model_validate(link).model_dump(),
            "nombre": person.nombre,
            "apellido_paterno": person.apellido_paterno,
            "apellido_materno": person.apellido_materno,
            "telefono": person.telefono,
            "correo_electronico": person.correo_electronico,
        }
        for link, person in rows
    ]


def create_register(
    db: Session,
    project_nucleus_id: int,
    data: schemas.PadronHistorialCreate,
    user: models.Usuario,
) -> models.PadronHistorial:
    project_nucleus = require_project_nucleus_access(
        db, user, project_nucleus_id, mode="capture"
    )
    entity = models.PadronHistorial(
        id_nucleo=project_nucleus.id_nucleo,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El padrón ya existe")


def create_parcel(
    db: Session,
    project_nucleus_id: int,
    data: schemas.ParcelaCreate,
    user: models.Usuario,
) -> models.Parcela:
    project_nucleus = require_project_nucleus_access(
        db, user, project_nucleus_id, mode="capture"
    )
    entity = models.Parcela(
        id_nucleo=project_nucleus.id_nucleo,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "La parcela ya existe")


def update_parcel_geometry(
    db: Session,
    parcel: models.Parcela,
    data: schemas.GeometriaPoligonoUpdate,
    user: models.Usuario,
) -> models.Parcela:
    set_audit_context(db, user.id_usuario)
    parcel.geometria_poligono = (
        WKTElement(data.geometria_wkt, srid=4326)
        if data.geometria_wkt
        else None
    )
    parcel.fuente_geometria = data.fuente_geometria
    parcel.fecha_fuente_geometria = data.fecha_fuente_geometria
    parcel.actualizado_en = datetime.now(timezone.utc)
    parcel.actualizado_por = user.id_usuario
    commit_or_conflict(db, "La geometría de parcela no es válida")
    db.refresh(parcel)
    return parcel


def add_parcel_holder(
    db: Session,
    parcel: models.Parcela,
    data: schemas.ParcelaTitularCreate,
    user: models.Usuario,
) -> models.ParcelaTitular:
    require_parcel_access(db, user, parcel.id_parcela, mode="capture")
    require_person_access(db, user, data.id_persona, mode="link", lock=True)
    entity = models.ParcelaTitular(
        id_parcela=parcel.id_parcela,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "La titularidad ya existe")


def create_activity(
    db: Session,
    project_nucleus_id: int,
    data: schemas.ActividadCampoCreate,
    user: models.Usuario,
) -> models.ActividadCampo:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    if data.id_tipo_cop_operativo is not None:
        require_catalog_option(db, "tipo_cop_operativo", option_id=data.id_tipo_cop_operativo, required=True)
    entity = models.ActividadCampo(
        id_proyecto_nucleo=project_nucleus_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "Actividad inválida")


def create_seguimiento_evento(
    db: Session,
    project_nucleus_id: int,
    data: schemas.SeguimientoEventoCreate,
    user: models.Usuario,
) -> models.SeguimientoEvento:
    """Append a functional history event; it does not overwrite prior events."""
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    require_catalog_option(
        db, "tipo_evento_seguimiento", option_id=data.id_tipo_evento, required=True
    )
    if data.id_motivo is not None:
        require_catalog_option(
            db, "motivo_seguimiento", option_id=data.id_motivo, required=True
        )
    entity = models.SeguimientoEvento(
        id_proyecto_nucleo=project_nucleus_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "Evento de seguimiento inválido")


def create_affectation(
    db: Session,
    project_nucleus_id: int,
    data: schemas.AfectacionCreate,
    user: models.Usuario,
) -> models.Afectacion:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    entity = models.Afectacion(
        id_proyecto_nucleo=project_nucleus_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "La afectación no cumple el ámbito o la parcela pertenece a otro núcleo",
    )


def create_assembly(
    db: Session,
    project_nucleus_id: int,
    data: schemas.AsambleaCreate,
    user: models.Usuario,
) -> models.Asamblea:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    type_option = require_catalog_option(
        db,
        "tipo_asamblea",
        option_id=data.id_tipo_asamblea,
        required=True,
    )
    context_option = require_catalog_option(
        db,
        "contexto_asamblea",
        option_id=data.id_contexto_asamblea,
        required=False,
    )
    cop_option = require_catalog_option(
        db, "tipo_cop_operativo", option_id=data.id_tipo_cop_operativo, required=False
    )
    values = data.model_dump(
        exclude={
            "observaciones", "convocatorias", "id_tipo_asamblea",
            "id_contexto_asamblea", "id_tipo_cop_operativo",
        }
    )
    entity = models.Asamblea(
        id_proyecto_nucleo=project_nucleus_id,
        **values,
        id_tipo_asamblea=type_option.id_catalogo_opcion,
        id_contexto_asamblea=(context_option.id_catalogo_opcion if context_option else None),
        id_tipo_cop_operativo=(cop_option.id_catalogo_opcion if cop_option else None),
        **_audit_values(user.id_usuario, data),
    )
    set_audit_context(db, user.id_usuario)
    db.add(entity)
    try:
        db.flush()
        for convocation in data.convocatorias:
            db.add(models.AsambleaConvocatoria(
                id_asamblea=entity.id_asamblea,
                **convocation.model_dump(exclude={"observaciones"}),
                **_audit_values(user.id_usuario, convocation),
            ))
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="La asamblea, padrón o convocatorias no son válidos") from exc
    db.refresh(entity)
    return entity


def add_convocation(
    db: Session,
    assembly_id: int,
    data: schemas.AsambleaConvocatoriaCreate,
    user: models.Usuario,
) -> models.AsambleaConvocatoria:
    require_assembly_access(db, user, assembly_id, mode="capture")
    entity = models.AsambleaConvocatoria(
        id_asamblea=assembly_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "La convocatoria no es válida o repite ordinal")


def update_assembly(
    db: Session,
    entity: models.Asamblea,
    data: schemas.AsambleaUpdate,
    user: models.Usuario,
) -> models.Asamblea:
    values = data.model_dump(exclude_unset=True, exclude={"convocatorias", "observaciones"})
    if "id_tipo_asamblea" in values:
        option = require_catalog_option(
            db, "tipo_asamblea",
            option_id=values.pop("id_tipo_asamblea", None),
            required=True,
        )
        values["id_tipo_asamblea"] = option.id_catalogo_opcion
    if "id_contexto_asamblea" in values:
        option = require_catalog_option(
            db, "contexto_asamblea",
            option_id=values.pop("id_contexto_asamblea", None),
            required=False,
        )
        values["id_contexto_asamblea"] = option.id_catalogo_opcion if option else None
    if "id_tipo_cop_operativo" in values:
        option = require_catalog_option(db, "tipo_cop_operativo", option_id=values.pop("id_tipo_cop_operativo", None), required=False)
        values["id_tipo_cop_operativo"] = option.id_catalogo_opcion if option else None
    set_audit_context(db, user.id_usuario)
    for key, value in values.items():
        setattr(entity, key, value)
    entity.actualizado_en = datetime.now(timezone.utc)
    entity.actualizado_por = user.id_usuario
    commit_or_conflict(db, "La asamblea o su contexto no son válidos")
    db.refresh(entity)
    return entity


def create_ran_procedure(
    db: Session,
    data: schemas.TramiteRanCreate,
    user: models.Usuario,
) -> models.TramiteRan:
    id_pn: int | None = None
    id_nuc: int | None = None

    if data.id_asamblea is not None:
        asamblea = require_assembly_access(db, user, data.id_asamblea, mode="capture")
        id_pn = asamblea.id_proyecto_nucleo
        id_nuc = None
    elif data.id_convenio is not None:
        convenio = require_agreement_access(db, user, data.id_convenio, mode="capture")
        id_pn = convenio.id_proyecto_nucleo
        id_nuc = None
    elif data.id_orv is not None:
        orv = db.query(models.Orv).filter(
            models.Orv.id_orv == data.id_orv,
            models.Orv.activo.is_(True),
        ).first()
        if orv is None:
            raise HTTPException(status_code=404, detail="ORV no encontrado")
        require_nucleus_access(db, user, orv.id_nucleo, mode="capture")
        id_nuc = orv.id_nucleo
        id_pn = None
    else:
        raise HTTPException(status_code=422, detail="Se requiere un objetivo para el trámite RAN")

    set_audit_context(db, user.id_usuario)
    procedure = models.TramiteRan(
        id_proyecto_nucleo=id_pn,
        id_nucleo=id_nuc,
        **data.model_dump(exclude={"eventos", "observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    db.add(procedure)
    try:
        db.flush()
        for event in data.eventos:
            db.add(models.TramiteRanEvento(
                id_tramite_ran=procedure.id_tramite_ran,
                **event.model_dump(exclude={"observaciones"}),
                **_audit_values(user.id_usuario, event),
            ))
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="El trámite RAN o sus eventos no son válidos") from exc
    db.refresh(procedure)
    return procedure


def add_ran_event(
    db: Session,
    procedure: models.TramiteRan,
    data: schemas.TramiteRanEventoCreate,
    user: models.Usuario,
) -> models.TramiteRanEvento:
    require_ran_procedure_access(db, user, procedure.id_tramite_ran, mode="capture")
    entity = models.TramiteRanEvento(
        id_tramite_ran=procedure.id_tramite_ran,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El evento RAN no es válido o repite ordinal")


def _guard_signed_original(db: Session, affectation_id: int, data: schemas.ConvenioCreate):
    if data.tipo_convenio != "cop_original" or data.fecha_firma is None:
        return
    # Serialize captures only for this affectation. Under READ COMMITTED the
    # next statement sees the preceding writer, including its signatories.
    locked = db.query(models.Afectacion.id_afectacion).filter_by(
        id_afectacion=affectation_id, activo=True
    ).with_for_update().one_or_none()
    if locked is None:
        raise HTTPException(status_code=409, detail="La afectación ya no está activa")
    c, link = models.Convenio, models.ConvenioAfectacion
    criteria = []
    for key, value in data.model_dump(exclude={"comparecientes", "estado_antecedente"}).items():
        column = getattr(c, key)
        if value is not None and isinstance(column.type, Numeric):
            value = cast(value, column.type)
        criteria.append(column == value)
    ids = [row[0] for row in db.query(c.id_convenio).join(
        link, link.id_convenio == c.id_convenio
    ).filter(link.id_afectacion == affectation_id, link.rol == "principal",
             link.activo.is_(True), c.activo.is_(True), *criteria)]
    if not ids:
        return
    fields = tuple(schemas.ConvenioComparecienteCreate.model_fields)
    expected = Counter(tuple(getattr(p, f) for f in fields) for p in data.comparecientes)
    actual = {key: Counter() for key in ids}
    party = models.ConvenioCompareciente
    rows = db.query(party.id_convenio, *(getattr(party, f) for f in fields)).filter(
        party.id_convenio.in_(ids), party.activo.is_(True)
    )
    for row in rows:
        actual[row[0]][tuple(row[1:])] += 1
    if expected in actual.values():
        raise HTTPException(status_code=409, detail=(
            "Ya existe un COP original firmado con los mismos datos y comparecientes "
            "en esta afectación. Revisa los convenios registrados."
        ))


def create_agreement(
    db: Session,
    initial_affectation_id: int,
    data: schemas.ConvenioCreate,
    user: models.Usuario,
) -> models.Convenio:
    affectation = require_affectation_access(
        db, user, initial_affectation_id, mode="capture"
    )
    holders = _require_person_references(db, data.comparecientes, user)
    _guard_signed_original(db, initial_affectation_id, data)
    set_audit_context(db, user.id_usuario)
    agreement = models.Convenio(
        id_proyecto_nucleo=affectation.id_proyecto_nucleo,
        ambito=affectation.tipo_afectacion,
        **data.model_dump(exclude={"observaciones", "comparecientes"}),
        **_audit_values(user.id_usuario, data),
    )
    db.add(agreement)
    try:
        db.flush()
        db.add(
            models.ConvenioAfectacion(
                id_convenio=agreement.id_convenio,
                id_afectacion=affectation.id_afectacion,
                rol="principal",
                creado_por=user.id_usuario,
            )
        )
        db.flush()
        if holders:
            # Recheck both membership and identity after acquiring the person locks.
            holder = models.ParcelaTitular
            unit = models.UnidadAgraria
            link = models.AfectacionUnidadAgraria
            valid = db.query(holder.id_parcela_titular, holder.id_persona).join(
                unit, unit.id_parcela == holder.id_parcela,
            ).join(link, link.id_unidad_agraria == unit.id_unidad_agraria).filter(
                holder.id_parcela_titular.in_(holders.keys()),
                holder.activo.is_(True), unit.activo.is_(True), link.activo.is_(True),
                link.id_afectacion == affectation.id_afectacion,
            ).all()
            if dict(valid) != holders:
                raise HTTPException(status_code=409, detail="La ParcelaTitular no corresponde a una unidad afectada por el convenio")
        for compareciente in data.comparecientes:
            db.add(models.ConvenioCompareciente(
                id_convenio=agreement.id_convenio,
                **compareciente.model_dump(exclude={"observaciones"}),
                **_audit_values(user.id_usuario, compareciente),
            ))
        if data.id_convenio_padre is not None:
            parent = require_agreement_access(
                db, user, data.id_convenio_padre, mode="capture"
            )
            if (
                parent.id_proyecto_nucleo != affectation.id_proyecto_nucleo
                or parent.ambito != affectation.tipo_afectacion
            ):
                raise HTTPException(
                    status_code=409,
                    detail="El convenio padre no comparte ProyectoNucleo y ámbito",
                )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="El convenio y su afectación principal no son válidos",
        ) from exc
    db.refresh(agreement)
    return agreement


def add_agreement_compareciente(
    db: Session,
    agreement_id: int,
    data: schemas.ConvenioComparecienteCreate,
    user: models.Usuario,
) -> models.ConvenioCompareciente:
    agreement = require_agreement_access(db, user, agreement_id, mode="capture")
    _require_person_references(db, [data], user)
    entity = models.ConvenioCompareciente(
        id_convenio=agreement.id_convenio,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El compareciente no es válido")


def add_agreement_affectation(
    db: Session,
    agreement_id: int,
    data: schemas.ConvenioAfectacionCreate,
    user: models.Usuario,
) -> models.ConvenioAfectacion:
    agreement = require_agreement_access(db, user, agreement_id, mode="capture")
    require_affectation_access(db, user, data.id_afectacion, mode="capture")
    entity = models.ConvenioAfectacion(
        id_convenio=agreement.id_convenio,
        id_afectacion=data.id_afectacion,
        rol="adicional",
        efecto_superficie=data.efecto_superficie,
        superficie_impacto_ha=data.superficie_impacto_ha,
        creado_por=user.id_usuario,
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "La afectación adicional no comparte ProyectoNucleo/ámbito o ya está asociada",
    )


def create_fifonafe(
    db: Session,
    project_nucleus_id: int,
    data: schemas.TramiteFifonafeCreate,
    user: models.Usuario,
) -> models.TramiteFifonafe:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    affectations = [
        require_affectation_access(db, user, item, mode="capture")
        for item in data.ids_afectacion
    ]
    scopes = {
        (item.id_proyecto_nucleo, item.tipo_afectacion) for item in affectations
    }
    if len(scopes) != 1 or next(iter(scopes))[0] != project_nucleus_id:
        raise HTTPException(
            status_code=409,
            detail="Todas las afectaciones FIFONAFE deben compartir ProyectoNucleo y ámbito",
        )
    ambito = affectations[0].tipo_afectacion
    set_audit_context(db, user.id_usuario)
    procedure = models.TramiteFifonafe(
        id_proyecto_nucleo=project_nucleus_id,
        ambito=ambito,
        **data.model_dump(exclude={"ids_afectacion", "eventos", "observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    db.add(procedure)
    try:
        db.flush()
        for affectation in affectations:
            db.add(
                models.TramiteFifonafeAfectacion(
                    id_tramite_fifonafe=procedure.id_tramite_fifonafe,
                    id_afectacion=affectation.id_afectacion,
                    creado_por=user.id_usuario,
                )
            )
        for event in data.eventos:
            db.add(models.TramiteFifonafeEvento(
                id_tramite_fifonafe=procedure.id_tramite_fifonafe,
                **event.model_dump(exclude={"observaciones"}),
                **_audit_values(user.id_usuario, event),
            ))
        db.commit()
    except Exception as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="El trámite FIFONAFE o sus afectaciones no son válidos",
        ) from exc
    db.refresh(procedure)
    return procedure


def add_fifonafe_event(
    db: Session,
    procedure: models.TramiteFifonafe,
    data: schemas.TramiteFifonafeEventoCreate,
    user: models.Usuario,
) -> models.TramiteFifonafeEvento:
    require_project_nucleus_access(db, user, procedure.id_proyecto_nucleo, mode="capture")
    entity = models.TramiteFifonafeEvento(
        id_tramite_fifonafe=procedure.id_tramite_fifonafe,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El evento FIFONAFE no es válido o repite ordinal")


def create_document_requirement(
    db: Session,
    project_nucleus_id: int,
    data: schemas.ExpedienteRequisitoCreate,
    user: models.Usuario,
) -> models.ExpedienteRequisito:
    require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    entity = models.ExpedienteRequisito(
        id_proyecto_nucleo=project_nucleus_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El requisito documental no es válido o está duplicado")


def add_fifonafe_affectation(
    db: Session,
    procedure_id: int,
    affectation_id: int,
    user: models.Usuario,
) -> models.TramiteFifonafeAfectacion:
    procedure = require_fifonafe_access(db, user, procedure_id, mode="capture")
    require_affectation_access(db, user, affectation_id, mode="capture")
    entity = models.TramiteFifonafeAfectacion(
        id_tramite_fifonafe=procedure.id_tramite_fifonafe,
        id_afectacion=affectation_id,
        creado_por=user.id_usuario,
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "La afectación no comparte ProyectoNucleo/ámbito o ya está asociada",
    )


def validate_fifonafe_interviniente(
    db: Session,
    procedure: models.TramiteFifonafe,
    data: schemas.TramiteFifonafeIntervinienteCreate,
) -> None:
    # 1. Si se proporciona id_orv_integrante, debe existir id_evento_fifonafe
    if data.id_orv_integrante is not None and data.id_evento_fifonafe is None:
        raise HTTPException(
            status_code=422,
            detail="La acreditación de integrante ORV requiere especificar un evento FIFONAFE (id_evento_fifonafe)",
        )

    # 2. Validar persona activa
    person = db.query(models.Persona).filter(
        models.Persona.id_persona == data.id_persona,
        models.Persona.activo.is_(True),
    ).first()
    if person is None:
        raise HTTPException(
            status_code=409,
            detail="Persona inexistente o inactiva",
        )

    # 3. Validar evento FIFONAFE si se especifica
    event = None
    event_date = None
    if data.id_evento_fifonafe is not None:
        event = db.query(models.TramiteFifonafeEvento).filter(
            models.TramiteFifonafeEvento.id_evento_fifonafe == data.id_evento_fifonafe,
            models.TramiteFifonafeEvento.activo.is_(True),
        ).first()
        if event is None or event.id_tramite_fifonafe != procedure.id_tramite_fifonafe:
            raise HTTPException(
                status_code=409,
                detail="Evento ajeno o inactivo",
            )
        event_date = event.fecha_evento or event.fecha_oficio

    # 4. Validar ORV / integrante si se especifica
    if data.id_orv_integrante is not None:
        if event is None or event_date is None:
            raise HTTPException(
                status_code=409,
                detail="La representación ORV histórica requiere un acto FIFONAFE con fecha de negocio",
            )

        member = db.query(models.OrvIntegrante).filter(
            models.OrvIntegrante.id_orv_integrante == data.id_orv_integrante,
            models.OrvIntegrante.activo.is_(True),
        ).first()
        if member is None:
            raise HTTPException(
                status_code=409,
                detail="Integrante ORV no acredita persona, nucleo o vigencia a la fecha del acto: integrante inactivo o inexistente",
            )

        if member.id_persona != data.id_persona:
            raise HTTPException(
                status_code=409,
                detail="Integrante ORV no acredita persona, nucleo o vigencia a la fecha del acto: la persona no coincide",
            )

        orv = db.query(models.Orv).filter(
            models.Orv.id_orv == member.id_orv,
            models.Orv.activo.is_(True),
        ).first()
        if orv is None:
            raise HTTPException(
                status_code=409,
                detail="Integrante ORV no acredita persona, nucleo o vigencia a la fecha del acto: ORV inactivo o inexistente",
            )

        pn = db.query(models.ProyectoNucleo).filter(
            models.ProyectoNucleo.id_proyecto_nucleo == procedure.id_proyecto_nucleo,
            models.ProyectoNucleo.activo.is_(True),
        ).first()
        if pn is None or pn.id_nucleo != orv.id_nucleo:
            raise HTTPException(
                status_code=409,
                detail="Integrante ORV no acredita persona, nucleo o vigencia a la fecha del acto: núcleo agrario incompatible",
            )

        if (member.fecha_inicio is not None and member.fecha_inicio > event_date) or (
            member.fecha_fin is not None and member.fecha_fin < event_date
        ):
            raise HTTPException(
                status_code=409,
                detail="Integrante ORV no acredita persona, nucleo o vigencia a la fecha del acto: fuera de vigencia a la fecha del acto",
            )


def add_fifonafe_interviniente(
    db: Session,
    procedure_id: int,
    data: schemas.TramiteFifonafeIntervinienteCreate,
    user: models.Usuario,
) -> models.TramiteFifonafeInterviniente:
    procedure = require_fifonafe_access(db, user, procedure_id, mode="capture")
    validate_fifonafe_interviniente(db, procedure, data)
    _require_person_references(db, [data], user)
    entity = models.TramiteFifonafeInterviniente(
        id_tramite_fifonafe=procedure.id_tramite_fifonafe,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "El interviniente, acto o acreditación histórica FIFONAFE no son válidos",
    )


def create_indemnity(
    db: Session,
    affectation_id: int,
    data: schemas.IndemnizacionCreate,
    user: models.Usuario,
) -> models.Indemnizacion:
    require_affectation_access(db, user, affectation_id, mode="capture")
    entity = models.Indemnizacion(
        id_afectacion=affectation_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "La afectación ya tiene una indemnización activa",
    )


def create_payment(
    db: Session,
    indemnity_id: int,
    data: schemas.PagoCreate,
    user: models.Usuario,
) -> models.Pago:
    require_indemnity_access(db, user, indemnity_id, mode="capture")
    _require_person_references(db, [data], user)
    entity = models.Pago(
        id_indemnizacion=indemnity_id,
        **data.model_dump(exclude={"observaciones"}),
        **_audit_values(user.id_usuario, data),
    )
    return _persist(db, entity, user.id_usuario, "El pago no es válido")


def create_trace(
    db: Session,
    project_id: int,
    data: schemas.TrazoProyectoCreate,
    user: models.Usuario,
) -> models.TrazoProyecto:
    require_project_access(db, user, project_id, mode="gis")
    values = data.model_dump(exclude={"geometria_wkt", "observaciones"})
    entity = models.TrazoProyecto(
        id_proyecto=project_id,
        geometria_linea=WKTElement(data.geometria_wkt, srid=4326),
        **values,
        **_audit_values(user.id_usuario, data),
    )
    return _persist(
        db,
        entity,
        user.id_usuario,
        "El trazo no es MULTILINESTRING 4326 válido o ya existe una versión activa",
    )


def assign_user_to_project(
    db: Session,
    project_id: int,
    data: schemas.UsuarioProyectoCreate,
    user: models.Usuario,
) -> models.UsuarioProyecto:
    require_project_access(db, user, project_id, lock=True)
    target = db.query(models.Usuario).filter(
        models.Usuario.id_usuario == data.id_usuario,
    ).with_for_update(key_share=True).populate_existing().first()
    # Validate the state returned after acquiring NO KEY UPDATE, including when
    # the principal was already present in SQLAlchemy's identity map.
    if target is None or not target.activo:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    if target.rol != "operador":
        raise HTTPException(status_code=422, detail="Solo se pueden asignar operadores a un proyecto")
    entity = models.UsuarioProyecto(
        id_usuario=data.id_usuario,
        id_proyecto=project_id,
        asignado_por=user.id_usuario,
        creado_por=user.id_usuario,
    )
    return _persist(db, entity, user.id_usuario, "La asignación ya existe")


def unassign_user_from_project(
    db: Session,
    project_id: int,
    user_id: int,
    data: schemas.BajaRequest,
    user: models.Usuario,
) -> None:
    require_project_access(db, user, project_id, lock=True)
    # Serialize with account administration, without requiring an active account.
    target = db.query(models.Usuario).filter(
        models.Usuario.id_usuario == user_id,
    ).with_for_update(key_share=True).populate_existing().first()
    if target is None:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    assignment = db.query(models.UsuarioProyecto).filter(
        models.UsuarioProyecto.id_usuario == user_id,
        models.UsuarioProyecto.id_proyecto == project_id,
        models.UsuarioProyecto.activo.is_(True),
    ).with_for_update().first()
    if assignment is None:
        raise HTTPException(status_code=404, detail="Asignación activa no encontrada")
    set_audit_context(db, user.id_usuario)
    mark_inactive(assignment, user.id_usuario, data.motivo)
    assignment.actualizado_en = assignment.fecha_baja
    assignment.actualizado_por = user.id_usuario
    commit_or_conflict(db, "No fue posible desactivar la asignación")


def update_entity(
    db: Session,
    entity: T,
    data: schemas.BaseModel,
    user: models.Usuario,
) -> T:
    if isinstance(entity, models.Persona):
        return update_person(db, entity, data, user)
    _require_person_references(db, [data], user)
    return _update(db, entity, data, user.id_usuario)


def create_unidad_agraria(
    db: Session,
    nucleo_id: int,
    data: schemas.UnidadAgrariaCreate,
    user: models.Usuario,
) -> models.UnidadAgraria:
    require_nucleus_access(db, user, nucleo_id, mode="capture")
    entity = models.UnidadAgraria(
        id_nucleo=nucleo_id,
        **data.model_dump(exclude_unset=True),
        creado_por=user.id_usuario,
    )
    return _persist(db, entity, user.id_usuario, "La unidad agraria ya existe")


def create_unidad_agraria_for_project_nucleus(db: Session, project_nucleus_id: int, data: schemas.UnidadAgrariaCreate, user: models.Usuario) -> models.UnidadAgraria:
    pn = require_project_nucleus_access(db, user, project_nucleus_id, mode="capture")
    return create_unidad_agraria(db, pn.id_nucleo, data, user)


def add_unidad_agraria_titular(db: Session, unit_id: int, data: schemas.UnidadAgrariaTitularCreate, user: models.Usuario) -> models.UnidadAgrariaTitular:
    unit = require_agricultural_unit_access(db, user, unit_id, mode="capture")
    if data.id_parcela_titular is not None:
        holder = db.query(models.ParcelaTitular).join(models.Parcela).filter(
            models.ParcelaTitular.id_parcela_titular == data.id_parcela_titular,
            models.ParcelaTitular.activo.is_(True), models.Parcela.activo.is_(True),
        ).first()
        if holder is None or holder.parcela.id_nucleo != unit.id_nucleo or (unit.id_parcela is not None and holder.id_parcela != unit.id_parcela):
            raise HTTPException(status_code=409, detail="La titularidad no corresponde a la unidad agraria")
    _require_person_references(db, [data], user)
    entity = models.UnidadAgrariaTitular(id_unidad_agraria=unit.id_unidad_agraria, **data.model_dump(exclude={"observaciones"}), **_audit_values(user.id_usuario, data))
    return _persist(db, entity, user.id_usuario, "La titularidad de unidad no es válida")


def get_unidades_agrarias_by_nucleo(
    db: Session, nucleo_id: int, user: models.Usuario
) -> list[models.UnidadAgraria]:
    require_nucleus_access(db, user, nucleo_id, mode="read")
    return (
        db.query(models.UnidadAgraria)
        .filter(
            models.UnidadAgraria.id_nucleo == nucleo_id,
            models.UnidadAgraria.activo.is_(True),
        )
        .all()
    )


def update_unidad_agraria(
    db: Session, unidad_id: int, data: schemas.UnidadAgrariaUpdate, user: models.Usuario
) -> models.UnidadAgraria:
    entity = (
        db.query(models.UnidadAgraria)
        .filter(
            models.UnidadAgraria.id_unidad_agraria == unidad_id,
            models.UnidadAgraria.activo.is_(True),
        )
        .first()
    )
    if entity is None:
        raise HTTPException(status_code=404, detail="Unidad agraria no encontrada")
    require_nucleus_access(db, user, entity.id_nucleo, mode="capture")
    return _update(db, entity, data, user.id_usuario)


def delete_unidad_agraria(
    db: Session, unidad_id: int, motivo: str, user: models.Usuario
) -> None:
    entity = require_agricultural_unit_access(db, user, unidad_id, mode="capture")

    has_titular = (
        db.query(models.UnidadAgrariaTitular.id_unidad_titular)
        .filter(
            models.UnidadAgrariaTitular.id_unidad_agraria == unidad_id,
            models.UnidadAgrariaTitular.activo.is_(True),
        )
        .first()
    )
    if has_titular:
        raise HTTPException(
            status_code=409,
            detail="La unidad agraria tiene relaciones activas y no puede darse de baja",
        )

    has_afectacion_unidad = (
        db.query(models.AfectacionUnidadAgraria.id_afectacion_unidad)
        .filter(
            models.AfectacionUnidadAgraria.id_unidad_agraria == unidad_id,
            models.AfectacionUnidadAgraria.activo.is_(True),
        )
        .first()
    )
    if has_afectacion_unidad:
        raise HTTPException(
            status_code=409,
            detail="La unidad agraria tiene relaciones activas y no puede darse de baja",
        )

    logical_delete(db, entity, user.id_usuario, motivo)


def associate_afectacion_unidad_agraria(
    db: Session,
    afectacion_id: int,
    data: schemas.AfectacionUnidadAgrariaCreate,
    user: models.Usuario,
) -> models.AfectacionUnidadAgraria:
    require_affectation_access(db, user, afectacion_id, mode="capture")

    afectacion = (
        db.query(models.Afectacion)
        .filter(
            models.Afectacion.id_afectacion == afectacion_id,
            models.Afectacion.activo.is_(True),
        )
        .first()
    )
    if not afectacion:
        raise HTTPException(status_code=404, detail="Afectación no encontrada")

    unidad = (
        db.query(models.UnidadAgraria)
        .filter(
            models.UnidadAgraria.id_unidad_agraria == data.id_unidad_agraria,
            models.UnidadAgraria.activo.is_(True),
        )
        .first()
    )
    if not unidad:
        raise HTTPException(status_code=404, detail="Unidad agraria no encontrada")

    # Validate nucleus match
    proyecto_nucleo = (
        db.query(models.ProyectoNucleo)
        .filter(models.ProyectoNucleo.id_proyecto_nucleo == afectacion.id_proyecto_nucleo)
        .first()
    )
    if proyecto_nucleo.id_nucleo != unidad.id_nucleo:
        raise HTTPException(
            status_code=409,
            detail="La unidad agraria pertenece a un núcleo diferente al de la afectación",
        )

    # Check for duplicate association
    existing = (
        db.query(models.AfectacionUnidadAgraria)
        .filter(
            models.AfectacionUnidadAgraria.id_afectacion == afectacion_id,
            models.AfectacionUnidadAgraria.id_unidad_agraria == data.id_unidad_agraria,
            models.AfectacionUnidadAgraria.activo.is_(True),
        )
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail="La asociación ya existe")

    entity = models.AfectacionUnidadAgraria(
        id_afectacion=afectacion_id,
        **data.model_dump(exclude_unset=True),
        creado_por=user.id_usuario,
    )
    set_audit_context(db, user.id_usuario)
    db.add(entity)
    commit_or_conflict(db, "Conflicto de integridad")
    db.refresh(entity)
    return entity


def get_unidades_agrarias_by_afectacion(
    db: Session, afectacion_id: int, user: models.Usuario
) -> list[models.AfectacionUnidadAgraria]:
    require_affectation_access(db, user, afectacion_id, mode="read")
    return (
        db.query(models.AfectacionUnidadAgraria)
        .filter(
            models.AfectacionUnidadAgraria.id_afectacion == afectacion_id,
            models.AfectacionUnidadAgraria.activo.is_(True),
        )
        .all()
    )
