"""Pydantic contracts for the ProyectoNucleo target API."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema, field_validator, model_validator

from .passwords import is_within_bcrypt_limit


Role = Literal["admin", "operador", "visualizador", "geografo"]
Ambito = Literal["colectivo", "individual"]
EfectoMonto = Literal["adicion", "sustitucion", "correccion", "sin_cambio", "pendiente"]
EfectoSuperficie = Literal["adicion", "sustitucion", "correccion", "sin_cambio", "pendiente"]
EstadoAntecedente = Literal["no_aplica", "vinculado", "referido_sin_soporte", "pendiente_identificar"]
NaturalezaConvenioReporte = Literal[
    "cop_original", "modificatorio", "obras_complementarias",
    "ampliacion", "ampliacion_remanente",
]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AuditInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observaciones: str | None = None


class AuditRead(ORMModel):
    activo: bool
    creado_en: datetime
    creado_por: int | None = None
    actualizado_en: datetime | None = None
    actualizado_por: int | None = None
    fecha_baja: datetime | None = None
    id_usuario_baja: int | None = None
    motivo_baja: str | None = None
    observaciones: str | None = None


class BajaRequest(BaseModel):
    motivo: str = Field(min_length=3, max_length=500)

    @field_validator("motivo")
    @classmethod
    def normalizar_motivo(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("El motivo es obligatorio")
        return value


class AuthUserResponse(ORMModel):
    id_usuario: int
    nombre: str
    apellido_paterno: str
    correo: str
    rol: Role


class AuthSessionResponse(BaseModel):
    user: AuthUserResponse
    expira_en: datetime


class AuthActionRequest(BajaRequest):
    """Administrative authentication action.

    The 100-character maximum matches ``sesion_usuario.motivo_revocacion``
    and prevents silent truncation before the reason is persisted.
    """

    model_config = ConfigDict(extra="forbid")

    motivo: str = Field(min_length=3, max_length=100)


class AuthOperationResponse(BaseModel):
    detail: str


class SessionRevocationResponse(AuthOperationResponse):
    sesiones_revocadas: int


class UsuarioBase(BaseModel):
    nombre: str = Field(min_length=1, max_length=250)
    apellido_paterno: str = Field(min_length=1, max_length=250)
    apellido_materno: str | None = Field(default=None, max_length=250)
    correo: str = Field(max_length=320)
    rol: Role

    @field_validator("correo")
    @classmethod
    def normalizar_correo(cls, value: str) -> str:
        value = value.strip().lower()
        local, separator, domain = value.partition("@")
        if not separator or not local or "." not in domain:
            raise ValueError("El correo electrónico no es válido")
        return value


class UsuarioCreate(UsuarioBase):
    contrasena: str

    @field_validator("contrasena")
    @classmethod
    def validar_contrasena(cls, value: str) -> str:
        return validar_politica_contrasena(value)


def validar_politica_contrasena(value: str) -> str:
    if (
        len(value) < 8
        or not is_within_bcrypt_limit(value)
        or not any(char.isalpha() for char in value)
        or not any(char.isdigit() for char in value)
    ):
        raise ValueError(
            "La contraseña debe tener al menos 8 caracteres, una letra y un número, "
            "y no superar 72 bytes UTF-8"
        )
    return value


class UserEmailChangeRequest(AuthActionRequest):
    correo: str = Field(max_length=320)

    @field_validator("correo")
    @classmethod
    def normalizar_correo(cls, value: str) -> str:
        return UsuarioBase.normalizar_correo(value)


class ChangeOwnPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contrasena_actual: str = Field(min_length=1)
    contrasena_nueva: str

    @field_validator("contrasena_nueva")
    @classmethod
    def validar_contrasena_nueva(cls, value: str) -> str:
        return validar_politica_contrasena(value)

    @field_validator("contrasena_actual")
    @classmethod
    def validar_contrasena_actual(cls, value: str) -> str:
        if not is_within_bcrypt_limit(value):
            raise ValueError("La contraseña actual no puede superar 72 bytes UTF-8")
        return value


class AdminPasswordResetRequest(AuthActionRequest):
    contrasena_nueva: str

    @field_validator("contrasena_nueva")
    @classmethod
    def validar_contrasena_nueva(cls, value: str) -> str:
        return validar_politica_contrasena(value)


class UsuarioUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str | None = Field(default=None, min_length=1, max_length=250)
    apellido_paterno: str | None = Field(default=None, min_length=1, max_length=250)
    apellido_materno: str | None = Field(default=None, max_length=250)
    rol: Role | None = None


class UsuarioResponse(UsuarioBase, ORMModel):
    id_usuario: int
    activo: bool
    fecha_alta: datetime


class UsuarioAdminResponse(UsuarioResponse):
    bloqueado: bool
    bloqueado_hasta: datetime | None = None
    ultimo_acceso_en: datetime | None = None


class EntidadFederativaResponse(ORMModel):
    id_entidad: int
    clave_inegi: str
    nombre: str
    activo: bool


class MunicipioResponse(ORMModel):
    id_municipio: int
    id_entidad: int
    clave_inegi: str
    nombre: str
    activo: bool


class CatalogoOperativoCreate(AuditInput):
    tipo_catalogo: str = Field(min_length=1, max_length=50)
    codigo: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$", max_length=80)
    nombre: str = Field(min_length=1, max_length=250)
    descripcion: str | None = None
    orden: int = 0
    fuente: str | None = Field(default=None, max_length=250)
    vigencia_inicio: date | None = None
    vigencia_fin: date | None = None


class CatalogoOperativoUpdate(AuditInput):
    nombre: str | None = Field(default=None, min_length=1, max_length=250)
    descripcion: str | None = None
    orden: int | None = None
    fuente: str | None = Field(default=None, max_length=250)
    vigencia_inicio: date | None = None
    vigencia_fin: date | None = None
    activo: bool | None = None
    motivo_baja: str | None = Field(default=None, max_length=500)


class CatalogoOperativoResponse(CatalogoOperativoCreate, AuditRead):
    id_catalogo_opcion: int


class ProyectoCreate(AuditInput):
    clave_proyecto: str = Field(min_length=1, max_length=30)
    nombre_proyecto: str = Field(min_length=1, max_length=200)
    descripcion: str | None = None
    fecha_inicio: date | None = None
    fecha_fin: date | None = None

    @model_validator(mode="after")
    def validar_fechas(self):
        if self.fecha_inicio and self.fecha_fin and self.fecha_fin < self.fecha_inicio:
            raise ValueError("fecha_fin no puede ser anterior a fecha_inicio")
        return self


class ProyectoUpdate(AuditInput):
    nombre_proyecto: str | None = Field(default=None, min_length=1, max_length=200)
    descripcion: str | None = None
    fecha_inicio: date | None = None
    fecha_fin: date | None = None


class ProyectoResponse(ProyectoCreate, AuditRead):
    id_proyecto: int


class NucleoAgrarioCreate(AuditInput):
    id_municipio: int = Field(gt=0)
    nombre_nucleo: str = Field(min_length=1, max_length=300)
    id_tipo_tenencia: int = Field(gt=0)
    comunidad_indigena: bool | None = None
    fuente_datos: str | None = Field(default=None, max_length=120)
    id_entidad_fuente: str | None = Field(default=None, max_length=120)
    id_municipio_fuente: str | None = Field(default=None, max_length=120)
    id_nucleo_fuente: str | None = Field(default=None, max_length=120)
    alcance_identidad_fuente: str | None = Field(default=None, max_length=20)

class NucleoAgrarioUpdate(AuditInput):
    nombre_nucleo: str | None = Field(default=None, min_length=1, max_length=300)
    id_tipo_tenencia: int | None = Field(default=None, gt=0)
    comunidad_indigena: bool | None = None
    fuente_datos: str | None = Field(default=None, max_length=120)


class GeometriaPoligonoUpdate(BaseModel):
    geometria_wkt: str | None = None
    fuente_geometria: str | None = Field(default=None, max_length=250)
    fecha_fuente_geometria: date | None = None


class NucleoAgrarioResponse(NucleoAgrarioCreate, AuditRead):
    id_nucleo: int
    geometria_wkt: str | None = None


class NucleoRanCatalogoResponse(BaseModel):
    id_nucleo: int
    nombre_nucleo: str
    id_tipo_tenencia: int
    codigo_tipo_tenencia: Literal["ejido", "comunidad"]
    tipo_tenencia: Literal["Ejido", "Comunidad"]
    id_municipio: int
    municipio: str
    id_entidad: int
    entidad: str
    id_nucleo_fuente: str


class ProyectoNucleoReferenciaCreate(AuditInput):
    tipo_referencia: Literal["consecutivo", "clave_tramo", "numero_tramo", "otro"]
    valor: str = Field(min_length=1, max_length=150)
    es_principal: bool = False


class ProyectoNucleoReferenciaResponse(ProyectoNucleoReferenciaCreate, AuditRead):
    id_referencia: int
    id_proyecto_nucleo: int


class ProyectoNucleoReferenciaUpdate(AuditInput):
    valor: str | None = Field(default=None, min_length=1, max_length=150)
    es_principal: bool | None = None


class ProyectoNucleoCreate(AuditInput):
    id_nucleo: int = Field(gt=0)
    id_residencia: int | None = Field(default=None, gt=0)
    total_cops_planeados: int | None = Field(default=None, ge=0)
    referencias: list[ProyectoNucleoReferenciaCreate] = Field(default_factory=list)
    afecta_tuc: bool | None = None
    id_motivo_no_afecta_tuc: int | None = Field(default=None, gt=0)
    motivo_no_afecta_tuc_detalle: str | None = None
    tuc_revision_pendiente: bool = False
    tuc_revision_detalle: str | None = None


class ProyectoNucleoUpdate(AuditInput):
    id_residencia: int | None = Field(default=None, gt=0)
    total_cops_planeados: int | None = Field(default=None, ge=0)
    afecta_tuc: bool | None = None
    id_motivo_no_afecta_tuc: int | None = Field(default=None, gt=0)
    motivo_no_afecta_tuc_detalle: str | None = None
    tuc_revision_pendiente: bool | None = None
    tuc_revision_detalle: str | None = None


class ProyectoNucleoResponse(ProyectoNucleoUpdate, AuditRead):
    id_proyecto_nucleo: int
    id_proyecto: int
    id_nucleo: int
    nombre_proyecto: str | None = None
    nombre_nucleo: str | None = None
    id_tipo_tenencia: int
    tipo_tenencia_codigo: str
    tipo_tenencia_nombre: str
    residencia_codigo: str | None = None
    residencia_nombre: str | None = None
    id_entidad: int | None = None
    entidad: str | None = None
    id_municipio: int | None = None
    municipio: str | None = None
    responsable_nombre: str | None = None
    responsable_cargo: str | None = None
    responsable_contacto: str | None = None
    tipo_referencia: str | None = None
    referencia_principal: str | None = None
    total_parcelas: int = 0
    total_afectaciones: int = 0
    afectaciones_colectivas: int = 0
    afectaciones_individuales: int = 0
    superficie_preliminar_ha: Decimal = Decimal("0")
    superficie_afectada_ha: Decimal = Decimal("0")
    superficie_resumen_ha: Decimal | None = None
    afectaciones_superficie_incompleta: int | None = None
    total_asambleas: int = 0
    total_convenios: int = 0
    total_unidades_afectadas: int = 0


class ProyectoNucleoResponsableCreate(AuditInput):
    nombre: str = Field(min_length=1, max_length=300)
    cargo: str | None = Field(default=None, max_length=200)
    contacto: str | None = Field(default=None, max_length=200)
    vigencia_inicio: date | None = None
    vigencia_fin: date | None = None
    es_principal: bool = False


class ProyectoNucleoResponsableUpdate(AuditInput):
    nombre: str | None = Field(default=None, min_length=1, max_length=300)
    cargo: str | None = Field(default=None, max_length=200)
    contacto: str | None = Field(default=None, max_length=200)
    vigencia_inicio: date | None = None
    vigencia_fin: date | None = None
    es_principal: bool | None = None


class ProyectoNucleoResponsableResponse(ProyectoNucleoResponsableCreate, AuditRead):
    id_responsable: int
    id_proyecto_nucleo: int


class PersonaCreate(AuditInput):
    curp: str | None = Field(default=None, max_length=18)
    rfc: str | None = Field(default=None, max_length=13)
    nombre: str = Field(min_length=1, max_length=300)
    apellido_paterno: str | None = Field(default=None, max_length=200)
    apellido_materno: str | None = Field(default=None, max_length=200)
    telefono: str | None = Field(default=None, max_length=30)
    correo_electronico: str | None = Field(default=None, max_length=320)
    datos_identidad_incompletos: bool = False
    origen_registro: Literal["captura_sistema", "excel", "qa", "otro"] = "captura_sistema"


class PersonaUpdate(AuditInput):
    curp: str | None = Field(default=None, max_length=18)
    rfc: str | None = Field(default=None, max_length=13)
    nombre: str | None = Field(default=None, min_length=1, max_length=300)
    apellido_paterno: str | None = Field(default=None, max_length=200)
    apellido_materno: str | None = Field(default=None, max_length=200)
    telefono: str | None = Field(default=None, max_length=30)
    correo_electronico: str | None = Field(default=None, max_length=320)
    datos_identidad_incompletos: bool | None = None


class PersonaBusquedaParametros(BaseModel):
    q: str | None = Field(default=None, min_length=2, max_length=300,
                         description="Nombre/apellidos; longitud tras retirar espacios exteriores. Exactamente un criterio.")
    curp: str | None = Field(default=None, min_length=1, max_length=18,
                            description="Igualdad en mayúsculas sin espacios exteriores; no exige 18 caracteres.")
    rfc: str | None = Field(default=None, min_length=1, max_length=13,
                           description="Igualdad en mayúsculas sin espacios exteriores; no implica unicidad.")
    limit: int = Field(default=20, ge=1, le=100)
    skip: int = Field(default=0, ge=0)

    @field_validator("q", "curp", "rfc", mode="before")
    @classmethod
    def normalize_search(cls, value, info):
        if not isinstance(value, str):
            return value
        value = value.strip(" ")
        if info.field_name == "q":
            if not value.split():
                raise ValueError("q debe contener al menos una palabra")
            return value
        return value.upper()

    @model_validator(mode="after")
    def require_one_criterion(self):
        if sum(value is not None for value in (self.q, self.curp, self.rfc)) != 1:
            raise ValueError("Debe proporcionar exactamente uno de q, curp o rfc")
        return self


class PersonaBusquedaResponse(ORMModel):
    id_persona: int
    nombre: str
    apellido_paterno: str | None
    apellido_materno: str | None
    curp: str | None
    rfc: str | None


class PersonaResponse(PersonaCreate, AuditRead):
    id_persona: int


class OrvCreate(AuditInput):
    numero_orv: str | None = Field(default=None, max_length=50)
    inicio_vigencia: date | None = None
    fin_vigencia: date | None = None
    estatus_fuente: str | None = Field(default=None, max_length=80)
    id_estado_registral: int | None = Field(default=None, gt=0)


class OrvUpdate(OrvCreate):
    pass


class OrvResponse(OrvCreate, AuditRead):
    id_orv: int
    id_nucleo: int
    vigente: bool


class OrvIntegranteCreate(AuditInput):
    id_persona: int = Field(gt=0)
    id_organo: int = Field(gt=0)
    id_cargo: int = Field(gt=0)
    id_calidad: int = Field(gt=0)
    fecha_inicio: date | None = None


class OrvIntegranteResponse(OrvIntegranteCreate, AuditRead):
    id_orv_integrante: int
    id_orv: int
    fecha_fin: date | None = None
    id_tipo_fin: int | None = None
    detalle_fin: str | None = None
    vigente: bool


class OrvIntegranteDetailResponse(OrvIntegranteResponse):
    nombre: str
    apellido_paterno: str | None = None
    apellido_materno: str | None = None
    telefono: str | None = None
    correo_electronico: str | None = None


class OrvIntegranteUpdate(AuditInput):
    id_organo: int | None = Field(default=None, gt=0)
    id_cargo: int | None = Field(default=None, gt=0)
    id_calidad: int | None = Field(default=None, gt=0)
    fecha_inicio: date | None = None


class OrvIntegranteFinalizarRequest(BaseModel):
    fecha_fin: date
    id_tipo_fin: int = Field(gt=0)
    detalle_fin: str | None = Field(default=None, max_length=2000)

    @field_validator("detalle_fin")
    @classmethod
    def normalizar_detalle_fin(cls, value: str | None) -> str | None:
        normalized = value.strip() if value else None
        return normalized or None


class PadronHistorialCreate(AuditInput):
    fecha_padron: date | None = None
    numero_ejidatarios_comuneros: int | None = Field(default=None, ge=0)
    fuente: str | None = Field(default=None, max_length=250)
    id_documento: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validar_datos(self):
        if self.fecha_padron is None and self.numero_ejidatarios_comuneros is None:
            raise ValueError("Se requiere fecha o cantidad del padrón")
        return self


class PadronHistorialResponse(PadronHistorialCreate, AuditRead):
    id_padron: int
    id_nucleo: int


class PadronHistorialUpdate(AuditInput):
    fecha_padron: date | None = None
    numero_ejidatarios_comuneros: int | None = Field(default=None, ge=0)
    fuente: str | None = Field(default=None, max_length=250)
    id_documento: int | None = Field(default=None, gt=0)


class ParcelaCreate(AuditInput):
    tipo_parcela: Literal["individual", "copropiedad", "otro", "no_determinado"]
    no_parcela: str | None = Field(default=None, max_length=80)
    certificado_parcelario: str | None = Field(default=None, max_length=120)
    folio_derechos: str | None = Field(default=None, max_length=120)
    constancia_vigencia_fecha: date | None = None


class ParcelaUpdate(AuditInput):
    tipo_parcela: Literal["individual", "copropiedad", "otro", "no_determinado"] | None = None
    no_parcela: str | None = Field(default=None, max_length=80)
    certificado_parcelario: str | None = Field(default=None, max_length=120)
    folio_derechos: str | None = Field(default=None, max_length=120)
    constancia_vigencia_fecha: date | None = None


class ParcelaResponse(ParcelaCreate, AuditRead):
    id_parcela: int
    id_nucleo: int
    geometria_wkt: str | None = None


class ParcelaTitularCreate(AuditInput):
    id_persona: int = Field(gt=0)
    tipo_derecho: str = Field(min_length=1, max_length=50)
    porcentaje_participacion: Decimal | None = Field(default=None, gt=0, le=100)
    fecha_inicio: date | None = None
    fecha_fin: date | None = None


class ParcelaTitularResponse(ParcelaTitularCreate, AuditRead):
    id_parcela_titular: int
    id_parcela: int


class ParcelaTitularDetailResponse(ParcelaTitularResponse):
    nombre: str
    apellido_paterno: str | None = None
    apellido_materno: str | None = None
    telefono: str | None = None
    correo_electronico: str | None = None


class ParcelaTitularUpdate(AuditInput):
    tipo_derecho: str | None = Field(default=None, min_length=1, max_length=50)
    porcentaje_participacion: Decimal | None = Field(default=None, gt=0, le=100)
    fecha_inicio: date | None = None
    fecha_fin: date | None = None


class ActividadCampoCreate(AuditInput):
    id_afectacion: int | None = Field(default=None, gt=0)
    id_tipo_cop_operativo: int | None = Field(default=None, gt=0)
    tipo_actividad: Literal["sensibilizacion", "caminamiento"]
    contexto_actividad: Literal[
        "general", "superficie_adicional", "obras_complementarias", "transversal", "otro"
    ] = "general"
    fecha_programada: date | None = None
    fecha_realizada: date | None = None
    responsable: str | None = Field(default=None, max_length=300)
    resultado: str | None = None


class ActividadCampoUpdate(ActividadCampoCreate):
    tipo_actividad: Literal["sensibilizacion", "caminamiento"] | None = None
    contexto_actividad: Literal[
        "general", "superficie_adicional", "obras_complementarias", "transversal", "otro"
    ] | None = None


class ActividadCampoResponse(ActividadCampoCreate, AuditRead):
    id_actividad: int
    id_proyecto_nucleo: int


SeguimientoObjetivo = Literal[
    "proyecto_nucleo", "afectacion", "parcela", "parcela_titular",
    "unidad_agraria", "asamblea", "asamblea_convocatoria", "convenio",
    "tramite_ran", "tramite_ran_evento", "tramite_fifonafe",
    "tramite_fifonafe_evento", "tramite_fifonafe_interviniente",
    "orv", "padron_historial", "indemnizacion",
]


class SeguimientoEventoCreate(AuditInput):
    entidad_tipo: SeguimientoObjetivo | None = None
    entidad_id: int | None = Field(default=None, gt=0)
    ambito: Literal["general", "colectivo", "individual"]
    id_tipo_evento: int = Field(gt=0)
    id_motivo: int | None = Field(default=None, gt=0)
    fecha_evento: date | None = None
    detalle: str | None = None
    id_documento: int | None = Field(default=None, gt=0)
    fuente: str | None = Field(default=None, max_length=250)

    @model_validator(mode="after")
    def validar_objetivo_y_reglas(self):
        if (self.entidad_tipo is None) != (self.entidad_id is None):
            raise ValueError("entidad_tipo y entidad_id deben indicarse juntos")
        # Las reglas que dependen de códigos de catálogo se validan en PostgreSQL.
        return self


class SeguimientoEventoUpdate(AuditInput):
    model_config = ConfigDict(extra="forbid")
    fecha_evento: date | None = None
    detalle: str | None = None
    id_documento: int | None = Field(default=None, gt=0)
    fuente: str | None = Field(default=None, max_length=250)


class SeguimientoEventoResponse(SeguimientoEventoCreate, AuditRead):
    id_seguimiento_evento: int
    id_proyecto_nucleo: int


class UnidadAgrariaTitularBase(BaseModel):
    id_persona: int | None = Field(default=None, gt=0)
    id_parcela_titular: int | None = Field(default=None, gt=0)
    porcentaje_participacion: Decimal | None = Field(default=None, ge=0, le=100)
    es_principal: bool = False

class UnidadAgrariaTitularCreate(UnidadAgrariaTitularBase, AuditInput):
    @model_validator(mode="after")
    def validar_identidad(self):
        if (self.id_persona is None) == (self.id_parcela_titular is None):
            raise ValueError("Debe indicar exactamente id_persona o id_parcela_titular")
        return self

class UnidadAgrariaTitularUpdate(UnidadAgrariaTitularBase, AuditInput):
    pass

class UnidadAgrariaTitularResponse(UnidadAgrariaTitularBase, AuditRead):
    id_unidad_titular: int
    id_unidad_agraria: int

class UnidadAgrariaBase(BaseModel):
    id_tipo_tierra: int = Field(gt=0)
    id_tipo_gestion: int | None = Field(default=None, gt=0)
    id_destino_superficie: int | None = Field(default=None, gt=0)
    id_tipo_titularidad: int = Field(gt=0)
    id_parcela: int | None = Field(default=None, gt=0)
    referencia_alfanumerica: str | None = Field(default=None, max_length=150)
    detalle: str | None = None
    fuente: str | None = Field(default=None, max_length=250)
    requiere_revision: bool = False
    motivo_revision: str | None = None

class UnidadAgrariaCreate(UnidadAgrariaBase, AuditInput):
    pass

class UnidadAgrariaUpdate(BaseModel):
    id_tipo_tierra: int | None = Field(default=None, gt=0)
    id_tipo_gestion: int | None = Field(default=None, gt=0)
    id_destino_superficie: int | None = Field(default=None, gt=0)
    id_tipo_titularidad: int | None = Field(default=None, gt=0)
    id_parcela: int | None = Field(default=None, gt=0)
    referencia_alfanumerica: str | None = Field(default=None, max_length=150)
    detalle: str | None = None
    fuente: str | None = Field(default=None, max_length=250)
    requiere_revision: bool | None = None
    motivo_revision: str | None = None
    actualizado_por: int | None = Field(default=None, gt=0)

class UnidadAgrariaResponse(UnidadAgrariaBase, AuditRead):
    id_unidad_agraria: int
    id_nucleo: int
    referencia_normalizada: str | None = None
    titulares: list[UnidadAgrariaTitularResponse] = []

class AfectacionUnidadAgrariaBase(BaseModel):
    id_unidad_agraria: int = Field(gt=0)
    superficie_preliminar_ha: Decimal | None = Field(default=None, ge=0)
    superficie_afectada_ha: Decimal | None = Field(default=None, ge=0)
    superficie_valor_original: str | None = Field(default=None, max_length=120)
    superficie_formato_origen: str | None = Field(default=None, max_length=50)
    fuente: str | None = Field(default=None, max_length=250)

class AfectacionUnidadAgrariaCreate(AfectacionUnidadAgrariaBase, AuditInput):
    pass

class AfectacionUnidadAgrariaUpdate(AuditInput):
    superficie_preliminar_ha: Decimal | None = Field(default=None, ge=0)
    superficie_afectada_ha: Decimal | None = Field(default=None, ge=0)
    superficie_valor_original: str | None = Field(default=None, max_length=120)
    superficie_formato_origen: str | None = Field(default=None, max_length=50)
    fuente: str | None = Field(default=None, max_length=250)

class AfectacionUnidadAgrariaResponse(AfectacionUnidadAgrariaBase, AuditRead):
    id_afectacion_unidad: int
    id_afectacion: int
    unidad_agraria: UnidadAgrariaResponse | None = None

class AfectacionCreate(AuditInput):
    tipo_afectacion: Ambito
    superficie_preliminar_ha: Decimal | None = Field(default=None, ge=0)
    superficie_afectada_ha: Decimal | None = Field(default=None, ge=0)
    situacion: str | None = Field(default=None, max_length=100)
    condicion_especial: Literal[
        "expropiacion_directa",
        "comunidad_indigena",
        "otro",
    ] | None = None
    descripcion_condicion: str | None = None
    avaluo_monto: Decimal | None = Field(default=None, ge=0)
    avaluo_fecha: date | None = None
    avaluo_referencia: str | None = Field(default=None, max_length=150)
    avaluo_institucion: str | None = Field(default=None, max_length=150)

    id_tipo_cop_operativo: int | None = Field(default=None, gt=0)
    tipo_cop_revision_pendiente: bool = False
    tipo_cop_revision_detalle: str | None = None
    @model_validator(mode="after")
    def validar_ambito(self):
        if self.condicion_especial == "otro" and not (
            self.descripcion_condicion and self.descripcion_condicion.strip()
        ):
            raise ValueError("La condición 'otro' requiere descripción")
        return self


class AfectacionUpdate(AuditInput):
    superficie_preliminar_ha: Decimal | None = Field(default=None, ge=0)
    superficie_afectada_ha: Decimal | None = Field(default=None, ge=0)
    situacion: str | None = Field(default=None, max_length=100)
    condicion_especial: Literal[
        "expropiacion_directa",
        "comunidad_indigena",
        "otro",
    ] | None = None
    descripcion_condicion: str | None = None
    avaluo_monto: Decimal | None = Field(default=None, ge=0)
    avaluo_fecha: date | None = None
    avaluo_referencia: str | None = Field(default=None, max_length=150)
    avaluo_institucion: str | None = Field(default=None, max_length=150)
    id_tipo_cop_operativo: int | None = Field(default=None, gt=0)
    tipo_cop_revision_pendiente: bool | None = None
    tipo_cop_revision_detalle: str | None = None


class AfectacionResponse(AfectacionCreate, AuditRead):
    id_afectacion: int
    id_proyecto_nucleo: int
    id_tipo_cop_operativo: int | None = None
    tipo_cop_revision_pendiente: bool = False
    tipo_cop_revision_detalle: str | None = None
    unidades_agrarias: list[AfectacionUnidadAgrariaResponse] = Field(default_factory=list)


class AsambleaConvocatoriaCreate(AuditInput):
    ordinal: int = Field(gt=0)
    fecha_expedicion: date | None = None
    fecha_programada: date | None = None
    fecha_realizacion: date | None = None
    id_resultado: int | None = Field(default=None, gt=0)
    observaciones_resultado: str | None = None
    id_documento: int | None = Field(default=None, gt=0)


class AsambleaConvocatoriaUpdate(AuditInput):
    fecha_expedicion: date | None = None
    fecha_programada: date | None = None
    fecha_realizacion: date | None = None
    id_resultado: int | None = Field(default=None, gt=0)
    observaciones_resultado: str | None = None
    id_documento: int | None = Field(default=None, gt=0)


class AsambleaConvocatoriaResponse(AsambleaConvocatoriaCreate, AuditRead):
    id_convocatoria: int
    id_asamblea: int


class AsambleaCreate(AuditInput):
    id_padron: int | None = Field(default=None, gt=0)
    id_tipo_asamblea: int = Field(gt=0)
    id_contexto_asamblea: int | None = Field(default=None, gt=0)
    id_tipo_cop_operativo: int | None = Field(default=None, gt=0)
    proposito: str | None = None
    resultado: str | None = Field(default=None, max_length=50)
    convocatorias: list[AsambleaConvocatoriaCreate] = Field(default_factory=list)

    @model_validator(mode="after")
    def validar_tipo_catalogado(self):
        if len({item.ordinal for item in self.convocatorias}) != len(self.convocatorias):
            raise ValueError("Los ordinales de convocatoria no pueden repetirse")
        return self


class AsambleaUpdate(AuditInput):
    id_padron: int | None = Field(default=None, gt=0)
    id_tipo_asamblea: int | None = Field(default=None, gt=0)
    id_contexto_asamblea: int | None = Field(default=None, gt=0)
    id_tipo_cop_operativo: int | None = Field(default=None, gt=0)
    proposito: str | None = None
    resultado: str | None = Field(default=None, max_length=50)


class AsambleaResponse(AsambleaCreate, AuditRead):
    id_asamblea: int
    id_proyecto_nucleo: int
    convocatorias: list[AsambleaConvocatoriaResponse] = Field(default_factory=list)


class ConvenioComparecienteCreate(AuditInput):
    id_persona: int = Field(gt=0)
    id_parcela_titular: int | None = Field(default=None, gt=0)
    id_tipo_calidad: int = Field(gt=0)
    id_tipo_acreditacion: int | None = Field(default=None, gt=0)
    referencia_acreditacion: str | None = Field(default=None, max_length=200)
    fecha_acreditacion: date | None = None
    nombre_en_instrumento: str = Field(min_length=1, max_length=300)
    es_firmante: bool = True
    es_beneficiario_pago: bool = False
    requiere_revision: bool = False
    motivo_revision: str | None = None


class ConvenioComparecienteUpdate(AuditInput):
    id_tipo_calidad: int | None = Field(default=None, gt=0)
    id_tipo_acreditacion: int | None = Field(default=None, gt=0)
    referencia_acreditacion: str | None = Field(default=None, max_length=200)
    fecha_acreditacion: date | None = None
    nombre_en_instrumento: str | None = Field(default=None, min_length=1, max_length=300)
    es_firmante: bool | None = None
    es_beneficiario_pago: bool | None = None
    requiere_revision: bool | None = None
    motivo_revision: str | None = None


class ConvenioComparecienteResponse(ConvenioComparecienteCreate, AuditRead):
    id_compareciente: int
    id_convenio: int


class ConvenioCreate(AuditInput):
    tipo_instrumento: Literal["convenio", "otro"] = "convenio"
    tipo_convenio: Literal[
        "cop_original",
        "modificatorio",
        "obras_complementarias",
        "ampliacion",
        "ampliacion_remanente",
    ] | None = None
    modalidad_especial: Literal["permuta", "otra"] | None = None
    descripcion_modalidad: str | None = None
    descripcion_instrumento: str | None = None
    consecutivo: int = Field(default=1, gt=0)
    id_convenio_padre: int | None = Field(default=None, gt=0)
    id_asamblea_autorizacion: int | None = Field(default=None, gt=0)
    fecha_programada_firma: date | None = None
    fecha_firma: date | None = None
    monto_90: Decimal | None = Field(default=None, ge=0)
    monto_100: Decimal | None = Field(default=None, ge=0)
    monto_bdt: Decimal | None = Field(default=None, ge=0)
    superficie_ha: Decimal | None = Field(default=None, ge=0)
    efecto_monto: EfectoMonto = "pendiente"
    monto_90_impacto: Decimal | None = None
    monto_100_impacto: Decimal | None = None
    monto_bdt_impacto: Decimal | None = None
    estado_antecedente: EstadoAntecedente | None = None
    comparecientes: list[ConvenioComparecienteCreate] = Field(default_factory=list)

    @model_validator(mode="after")
    def validar_instrumento(self):
        if self.tipo_instrumento == "convenio" and self.tipo_convenio is None:
            raise ValueError("Un convenio requiere tipo_convenio")
        if self.tipo_instrumento == "otro" and not (
            self.descripcion_instrumento and self.descripcion_instrumento.strip()
        ):
            raise ValueError("Un instrumento 'otro' requiere descripción")
        if self.modalidad_especial == "permuta" and self.tipo_convenio != "cop_original":
            raise ValueError("Permuta sólo es modalidad de cop_original")
        if self.modalidad_especial == "otra" and not (
            self.descripcion_modalidad and self.descripcion_modalidad.strip()
        ):
            raise ValueError("La modalidad 'otra' requiere descripción")
        if self.monto_90 is not None and self.monto_100 is not None:
            if self.monto_90 > self.monto_100:
                raise ValueError("monto_90 no puede exceder monto_100")
        if self.tipo_convenio == "cop_original":
            if self.id_convenio_padre is not None:
                raise ValueError("cop_original no puede tener convenio padre")
            if self.estado_antecedente not in (None, "no_aplica"):
                raise ValueError("cop_original sólo admite estado_antecedente no_aplica")
        if self.estado_antecedente == "vinculado" and self.id_convenio_padre is None:
            raise ValueError("estado_antecedente 'vinculado' requiere id_convenio_padre")
        if self.id_convenio_padre is not None and self.estado_antecedente not in (None, "vinculado"):
            raise ValueError("Un instrumento con padre requiere antecedente vinculado")

        impactos = (self.monto_90_impacto, self.monto_100_impacto, self.monto_bdt_impacto)
        if self.efecto_monto == "pendiente":
            if any(v is not None for v in impactos):
                raise ValueError("Efecto monto 'pendiente' requiere impactos NULL")
        elif self.efecto_monto == "sin_cambio":
            if not any(v is not None for v in impactos):
                raise ValueError("Efecto monto 'sin_cambio' requiere al menos un impacto definido")
            if any(v != Decimal("0") for v in impactos if v is not None):
                raise ValueError("Efecto monto 'sin_cambio' requiere impactos iguales a 0")
        elif self.efecto_monto == "adicion":
            if not any(v is not None for v in impactos):
                raise ValueError("Efecto monto 'adicion' requiere al menos un impacto definido")
            if any(v < Decimal("0") for v in impactos if v is not None):
                raise ValueError("Efecto monto 'adicion' no admite impactos negativos")
            if not any(v > Decimal("0") for v in impactos if v is not None):
                raise ValueError("Efecto monto 'adicion' requiere al menos un impacto mayor a 0")
        elif self.efecto_monto in ("sustitucion", "correccion"):
            if not any(v is not None for v in impactos):
                raise ValueError(f"Efecto monto '{self.efecto_monto}' requiere al menos un impacto definido")
        return self


class ConvenioUpdate(AuditInput):
    tipo_instrumento: Literal["convenio", "otro"] | None = None
    tipo_convenio: Literal[
        "cop_original",
        "modificatorio",
        "obras_complementarias",
        "ampliacion",
        "ampliacion_remanente",
    ] | None = None
    modalidad_especial: Literal["permuta", "otra"] | None = None
    descripcion_modalidad: str | None = None
    descripcion_instrumento: str | None = None
    consecutivo: int | None = Field(default=None, gt=0)
    id_convenio_padre: int | None = Field(default=None, gt=0)
    id_asamblea_autorizacion: int | None = Field(default=None, gt=0)
    fecha_programada_firma: date | None = None
    fecha_firma: date | None = None
    monto_90: Decimal | None = Field(default=None, ge=0)
    monto_100: Decimal | None = Field(default=None, ge=0)
    monto_bdt: Decimal | None = Field(default=None, ge=0)
    superficie_ha: Decimal | None = Field(default=None, ge=0)
    efecto_monto: EfectoMonto | None = None
    monto_90_impacto: Decimal | None = None
    monto_100_impacto: Decimal | None = None
    monto_bdt_impacto: Decimal | None = None
    estado_antecedente: EstadoAntecedente | None = None

    @model_validator(mode="after")
    def validar_instrumento(self):
        if self.modalidad_especial == "permuta" and self.tipo_convenio not in (
            None,
            "cop_original",
        ):
            raise ValueError("Permuta sólo es modalidad de cop_original")
        if self.modalidad_especial == "otra" and self.descripcion_modalidad is not None:
            if not self.descripcion_modalidad.strip():
                raise ValueError("La descripción de modalidad no puede estar vacía")
        if self.tipo_instrumento == "otro" and self.descripcion_instrumento is not None:
            if not self.descripcion_instrumento.strip():
                raise ValueError("La descripción del instrumento no puede estar vacía")
        if self.monto_90 is not None and self.monto_100 is not None:
            if self.monto_90 > self.monto_100:
                raise ValueError("monto_90 no puede exceder monto_100")
        if self.tipo_convenio == "cop_original":
            if self.id_convenio_padre is not None:
                raise ValueError("cop_original no puede tener convenio padre")
            if self.estado_antecedente not in (None, "no_aplica"):
                raise ValueError("cop_original sólo admite estado_antecedente no_aplica")
        if self.estado_antecedente == "vinculado" and self.id_convenio_padre is None:
            raise ValueError("estado_antecedente 'vinculado' requiere id_convenio_padre")
        if self.id_convenio_padre is not None and self.estado_antecedente not in (None, "vinculado"):
            raise ValueError("Un instrumento con padre requiere antecedente vinculado")
        return self


class ConvenioAfectacionCreate(BaseModel):
    id_afectacion: int = Field(gt=0)
    efecto_superficie: EfectoSuperficie = "pendiente"
    superficie_impacto_ha: Decimal | None = None

    @model_validator(mode="after")
    def validar_impacto(self):
        if self.efecto_superficie == "pendiente" and self.superficie_impacto_ha is not None:
            raise ValueError("Efecto pendiente requiere superficie_impacto_ha NULL")
        elif self.efecto_superficie == "sin_cambio" and self.superficie_impacto_ha != Decimal("0"):
            raise ValueError("Efecto sin_cambio requiere superficie_impacto_ha igual a 0")
        elif self.efecto_superficie == "adicion" and (self.superficie_impacto_ha is None or self.superficie_impacto_ha <= Decimal("0")):
            raise ValueError("Efecto adicion requiere superficie_impacto_ha mayor a 0")
        elif self.efecto_superficie in ("sustitucion", "correccion") and self.superficie_impacto_ha is None:
            raise ValueError(f"Efecto {self.efecto_superficie} requiere superficie_impacto_ha no nulo")
        return self


class ConvenioAfectacionUpdate(AuditInput):
    efecto_superficie: EfectoSuperficie | None = None
    superficie_impacto_ha: Decimal | None = None

    @model_validator(mode="after")
    def validar_impacto(self):
        if self.efecto_superficie == "pendiente" and self.superficie_impacto_ha is not None:
            raise ValueError("Efecto pendiente requiere superficie_impacto_ha NULL")
        elif self.efecto_superficie == "sin_cambio" and self.superficie_impacto_ha is not None and self.superficie_impacto_ha != Decimal("0"):
            raise ValueError("Efecto sin_cambio requiere superficie_impacto_ha igual a 0")
        elif self.efecto_superficie == "adicion" and self.superficie_impacto_ha is not None and self.superficie_impacto_ha <= Decimal("0"):
            raise ValueError("Efecto adicion requiere superficie_impacto_ha mayor a 0")
        elif self.efecto_superficie in ("sustitucion", "correccion") and self.superficie_impacto_ha is None:
            raise ValueError(f"Efecto {self.efecto_superficie} requiere superficie_impacto_ha no nulo")
        return self


class ConvenioAfectacionResponse(AuditRead):
    id_convenio_afectacion: int
    id_convenio: int
    id_afectacion: int
    rol: Literal["principal", "adicional"]
    efecto_superficie: EfectoSuperficie = "pendiente"
    superficie_impacto_ha: Decimal | None = None


class ConvenioResponse(ConvenioCreate, AuditRead):
    id_convenio: int
    id_proyecto_nucleo: int
    ambito: Ambito
    efecto_monto: EfectoMonto = "pendiente"
    monto_90_impacto: Decimal | None = None
    monto_100_impacto: Decimal | None = None
    monto_bdt_impacto: Decimal | None = None
    estado_antecedente: EstadoAntecedente | None = None
    afectaciones: list[ConvenioAfectacionResponse] = Field(default_factory=list)
    comparecientes: list[ConvenioComparecienteResponse] = Field(default_factory=list)


class TramiteRanEventoCreate(AuditInput):
    ordinal: int = Field(gt=0)
    id_tipo_evento: int = Field(gt=0)
    fecha_evento: date | None = None
    numero_solicitud: str | None = Field(default=None, max_length=150)
    resultado: str | None = Field(default=None, max_length=250)
    calificacion: str | None = None
    folio_referencia: str | None = Field(default=None, max_length=200)
    id_documento: int | None = Field(default=None, gt=0)


class TramiteRanEventoUpdate(AuditInput):
    id_tipo_evento: int | None = Field(default=None, gt=0)
    fecha_evento: date | None = None
    numero_solicitud: str | None = Field(default=None, max_length=150)
    resultado: str | None = Field(default=None, max_length=250)
    calificacion: str | None = None
    folio_referencia: str | None = Field(default=None, max_length=200)
    id_documento: int | None = Field(default=None, gt=0)


class TramiteRanEventoResponse(TramiteRanEventoCreate, AuditRead):
    id_evento_ran: int
    id_tramite_ran: int


class TramiteRanCreate(AuditInput):
    id_asamblea: int | None = Field(default=None, gt=0)
    id_convenio: int | None = Field(default=None, gt=0)
    id_orv: int | None = Field(default=None, gt=0)
    fecha_programada_ingreso: date | None = None
    referencia_expediente: str | None = Field(default=None, max_length=150)
    eventos: list[TramiteRanEventoCreate] = Field(default_factory=list)

    @model_validator(mode="after")
    def validar_objetivo(self):
        if sum(item is not None for item in (self.id_asamblea,self.id_convenio,self.id_orv)) != 1:
            raise ValueError("El trámite RAN requiere exactamente un objetivo tipado")
        if len({item.ordinal for item in self.eventos}) != len(self.eventos):
            raise ValueError("Los ordinales RAN no pueden repetirse")
        return self


class TramiteRanUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fecha_programada_ingreso: date | None = None


class TramiteRanResponse(TramiteRanCreate, AuditRead):
    id_tramite_ran: int
    id_proyecto_nucleo: int | None = None
    id_nucleo: int | None = None
    eventos: list[TramiteRanEventoResponse] = Field(default_factory=list)


class TramiteFifonafeEventoCreate(AuditInput):
    ordinal: int = Field(gt=0)
    id_tipo_evento: int = Field(gt=0)
    origen: str | None = Field(default=None, max_length=200)
    destino: str | None = Field(default=None, max_length=200)
    numero_oficio: str | None = Field(default=None, max_length=150)
    fecha_oficio: date | None = None
    id_documento: int | None = Field(default=None, gt=0)
    ciclo_consulta: int | None = Field(default=None, gt=0)
    fecha_evento: date | None = None
    conflicto_impide_retiro: bool | None = None


class TramiteFifonafeEventoUpdate(AuditInput):
    id_tipo_evento: int | None = Field(default=None, gt=0)
    origen: str | None = Field(default=None, max_length=200)
    destino: str | None = Field(default=None, max_length=200)
    numero_oficio: str | None = Field(default=None, max_length=150)
    fecha_oficio: date | None = None
    id_documento: int | None = Field(default=None, gt=0)
    ciclo_consulta: int | None = Field(default=None, gt=0)
    fecha_evento: date | None = None
    conflicto_impide_retiro: bool | None = None


class TramiteFifonafeEventoResponse(TramiteFifonafeEventoCreate, AuditRead):
    id_evento_fifonafe: int
    id_tramite_fifonafe: int


class TramiteFifonafeCreate(AuditInput):
    ids_afectacion: list[int] = Field(min_length=1)
    estatus: Literal["programado", "pendiente", "completo", "cancelado", "otro"] = "pendiente"
    acuse_fifonafe_fecha: date | None = None
    hay_conflictos: bool | None = None
    resultado_no_conflictos: str | None = None
    referencia_expediente: str | None = Field(default=None, max_length=200)
    id_asamblea_retiro: int | None = Field(default=None, gt=0)
    eventos: list[TramiteFifonafeEventoCreate] = Field(default_factory=list)

    @field_validator("ids_afectacion")
    @classmethod
    def validar_ids(cls, value: list[int]) -> list[int]:
        if any(item <= 0 for item in value) or len(value) != len(set(value)):
            raise ValueError("Las afectaciones deben ser IDs positivos únicos")
        return value


class TramiteFifonafeUpdate(AuditInput):
    estatus: Literal["programado", "pendiente", "completo", "cancelado", "otro"] | None = None
    acuse_fifonafe_fecha: date | None = None
    hay_conflictos: bool | None = None
    resultado_no_conflictos: str | None = None
    referencia_expediente: str | None = Field(default=None, max_length=200)
    id_asamblea_retiro: int | None = Field(default=None, gt=0)


class TramiteFifonafeAfectacionResponse(AuditRead):
    id_tramite_fifonafe_afectacion: int
    id_tramite_fifonafe: int
    id_afectacion: int


class TramiteFifonafeAfectacionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_afectacion: int = Field(gt=0)


RolIntervinienteFifonafe = Literal[
    "solicitante", "representante", "titular", "beneficiario", "receptor_designado"
]


class TramiteFifonafeIntervinienteCreate(AuditInput):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "allOf": [
                {
                    "if": {
                        "required": ["id_orv_integrante"],
                        "properties": {
                            "id_orv_integrante": {"not": {"type": "null"}}
                        },
                    },
                    "then": {
                        "required": ["id_evento_fifonafe"],
                        "properties": {
                            "id_evento_fifonafe": {"not": {"type": "null"}}
                        },
                    },
                }
            ]
        },
    )

    id_persona: int = Field(gt=0)
    rol: RolIntervinienteFifonafe
    id_evento_fifonafe: int | None = Field(default=None, gt=0)
    id_orv_integrante: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validar_orv_evento(self):
        if self.id_orv_integrante is not None and self.id_evento_fifonafe is None:
            raise ValueError(
                "La acreditación de integrante ORV requiere especificar un evento FIFONAFE (id_evento_fifonafe)"
            )
        return self


class TramiteFifonafeIntervinienteResponse(
    TramiteFifonafeIntervinienteCreate, AuditRead
):
    id_interviniente_fifonafe: int
    id_tramite_fifonafe: int


class TramiteFifonafeResponse(TramiteFifonafeUpdate, AuditRead):
    id_tramite_fifonafe: int
    id_proyecto_nucleo: int
    ambito: Ambito
    estatus: str
    version_flujo: int
    afectaciones: list[TramiteFifonafeAfectacionResponse] = Field(default_factory=list)
    eventos: list[TramiteFifonafeEventoResponse] = Field(default_factory=list)
    intervinientes: list[TramiteFifonafeIntervinienteResponse] = Field(default_factory=list)


class IndemnizacionCreate(AuditInput):
    estatus: Literal["pendiente", "programado", "en_proceso", "completo", "pagado", "cancelado", "otro"] = "pendiente"
    descripcion_estatus: str | None = None
    fecha_programada: date | None = None
    fecha_resolucion: date | None = None
    fecha_entrega_expediente_pa: date | None = None

    @model_validator(mode="after")
    def validar_otro(self):
        if self.estatus == "otro" and not (
            self.descripcion_estatus and self.descripcion_estatus.strip()
        ):
            raise ValueError("El estatus 'otro' requiere descripción")
        return self


class IndemnizacionUpdate(IndemnizacionCreate):
    estatus: Literal["pendiente", "programado", "en_proceso", "completo", "pagado", "cancelado", "otro"] | None = None


class IndemnizacionResponse(IndemnizacionCreate, AuditRead):
    id_indemnizacion: int
    id_afectacion: int


class PagoCreate(AuditInput):
    fecha_pago: date
    monto: Decimal = Field(gt=0)
    id_persona_beneficiaria: int | None = Field(default=None, gt=0)
    beneficiario_nombre: str = Field(min_length=1, max_length=300)
    referencia: str | None = Field(default=None, max_length=150)
    medio_pago: Literal[
        "transferencia", "cheque", "efectivo", "deposito", "otro"
    ] | None = None


class PagoUpdate(AuditInput):
    fecha_pago: date | None = None
    monto: Decimal | None = Field(default=None, gt=0)
    id_persona_beneficiaria: int | None = Field(default=None, gt=0)
    beneficiario_nombre: str | None = Field(default=None, min_length=1, max_length=300)
    referencia: str | None = Field(default=None, max_length=150)
    medio_pago: Literal[
        "transferencia", "cheque", "efectivo", "deposito", "otro"
    ] | None = None


class PagoResponse(PagoCreate, AuditRead):
    id_pago: int
    id_indemnizacion: int


class DocumentoMetadata(AuditInput):
    estado: Literal["disponible", "faltante", "referenciado"]
    titulo: str | None = Field(default=None, max_length=250)
    fecha_documento: date | None = None
    numero_folio: str | None = Field(default=None, max_length=150)
    descripcion: str | None = None


def _document_selector_schema(schema: dict, model: type[BaseModel]) -> None:
    # Omisión y NULL tienen semánticas distintas; los selectores presentes no son nullable.
    for name in ("tipo_documento", "id_tipo_documento"):
        field = schema["properties"][name]
        options = field.pop("anyOf", [])
        if options:
            field.update(next(option for option in options if option.get("type") != "null"))
        field.pop("default", None)
    if model.__name__ == "DocumentoCreate":
        schema["oneOf"] = [
            {"required": ["tipo_documento"]}, {"required": ["id_tipo_documento"]}
        ]
    else:
        schema["not"] = {"required": ["tipo_documento", "id_tipo_documento"]}


class DocumentoCreate(DocumentoMetadata):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_document_selector_schema)
    tipo_documento: str | None = Field(
        default=None, min_length=1, max_length=80,
        description="Texto legado no vacío; exactamente uno de texto o ID. Se conserva sin normalizar.",
    )
    id_tipo_documento: int | None = Field(
        default=None, gt=0,
        description="Tipo existente y activo; rellena tipo_documento con su nombre. OTRO exige descripcion.",
    )

    @field_validator("tipo_documento", "id_tipo_documento")
    @classmethod
    def validar_selector(cls, value):
        if value is None or (isinstance(value, str) and not value.strip(" ")):
            raise ValueError("El selector documental no puede ser NULL ni vacío")
        return value

    @model_validator(mode="after")
    def validar_un_selector(self):
        if len(self.model_fields_set & {"tipo_documento", "id_tipo_documento"}) != 1:
            raise ValueError("Proporcione exactamente uno de tipo_documento o id_tipo_documento")
        return self


class DocumentoClasificacionResponse(ORMModel):
    id_tipo_documento: int
    codigo: str
    nombre: str
    activo: bool


class TipoDocumentoResponse(DocumentoClasificacionResponse):
    descripcion: str | None = None
    orden: int


class DocumentoResponse(AuditRead):
    id_documento: int
    tipo_documento: str = Field(min_length=1, max_length=80)
    estado: Literal["disponible", "faltante", "referenciado"]
    titulo: str | None = Field(default=None, max_length=250)
    fecha_documento: date | None = None
    numero_folio: str | None = Field(default=None, max_length=150)
    descripcion: str | None = None
    id_tipo_documento: int | None = Field(default=None, description="NULL en documentos legados sin clasificar.")
    clasificacion: DocumentoClasificacionResponse | None = Field(
        default=None, description="Clasificación autoritativa por FK; incluye tipos inactivos ya asociados.",
    )


class DocumentoUpdate(AuditInput):
    model_config = ConfigDict(extra="forbid", json_schema_extra=_document_selector_schema)
    tipo_documento: str | None = Field(
        default=None, min_length=1, max_length=80,
        description="Sólo editable sin FK. Omisión conserva; NULL y sólo espacios se rechazan.",
    )
    id_tipo_documento: int | None = Field(
        default=None, gt=0,
        description="Clasifica/reclasifica con tipo activo preservando texto legado; NULL se rechaza.",
    )
    estado: Literal["disponible", "faltante", "referenciado"] | None = None
    titulo: str | None = Field(default=None, max_length=250)
    fecha_documento: date | None = None
    numero_folio: str | None = Field(default=None, max_length=150)
    descripcion: str | None = None

    _validar_selector = field_validator("tipo_documento", "id_tipo_documento")(
        DocumentoCreate.validar_selector.__func__
    )

    @model_validator(mode="after")
    def validar_selectores(self):
        if {"tipo_documento", "id_tipo_documento"} <= self.model_fields_set:
            raise ValueError("No combine tipo_documento con id_tipo_documento")
        return self


class DocumentoVinculoResponse(AuditRead):
    id_documento_vinculo: int
    id_documento: int
    entidad_tipo: str
    entidad_id: int


class DocumentoVersionResponse(ORMModel):
    id_documento_version: int
    id_documento: int
    numero_version: int
    hash_sha256: str
    tamano_bytes: int
    nombre_original: str
    tipo_mime: str | None = None
    fecha_carga: datetime


class DocumentoConsolidadoResponse(BaseModel):
    entidad_tipo: str
    entidad_id: int
    origen: str
    fuente_relacion: Literal["vinculo", "expediente_requisito"]
    id_documento_vinculo: int | None = None
    id_expediente_requisito: int | None = None
    documento: DocumentoResponse
    version_vigente: DocumentoVersionResponse | None = None


class TrazabilidadFuenteCreate(BaseModel):
    archivo: str = Field(min_length=1, max_length=255)
    hoja: str | None = Field(default=None, max_length=255)
    fila: int | None = Field(default=None, gt=0)
    columna: str | None = Field(default=None, max_length=120)
    valor_original: str | None = None
    valor_normalizado: str | None = None
    mensajes: list[Any] = Field(default_factory=list)
    id_importacion_tabular: int | None = Field(default=None, gt=0)
    tratamiento: Literal[
        "PERSISTIR",
        "DERIVAR",
        "REFERENCIA",
        "DOCUMENTAR",
        "REVISAR",
        "NO IMPLEMENTAR",
    ]


class TrazabilidadFuenteResponse(TrazabilidadFuenteCreate, ORMModel):
    id_trazabilidad: int
    entidad_tipo: str
    entidad_id: int
    registrado_en: datetime
    id_usuario_registro: int | None = None


class RequisitoDocumentalCreate(AuditInput):
    codigo: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=80)
    nombre: str = Field(min_length=1, max_length=250)
    descripcion: str | None = None
    contexto: str = Field(default="general", min_length=1, max_length=80)
    obligatorio: bool = False
    orden: int = 0
    fuente: str | None = Field(default=None, max_length=250)
    vigencia_inicio: date | None = None
    vigencia_fin: date | None = None


class RequisitoDocumentalResponse(RequisitoDocumentalCreate, AuditRead):
    id_requisito: int


class ExpedienteRequisitoCreate(AuditInput):
    entidad_tipo: Literal[
        "proyecto_nucleo", "afectacion", "parcela", "parcela_titular",
        "unidad_agraria", "unidad_agraria_titular", "convenio",
        "convenio_compareciente", "tramite_ran", "tramite_ran_evento",
        "tramite_fifonafe", "tramite_fifonafe_evento",
        "tramite_fifonafe_interviniente", "indemnizacion", "pago",
        "orv", "padron_historial", "actividad_campo", "asamblea", "asamblea_convocatoria",
    ]
    entidad_id: int = Field(gt=0)
    id_requisito: int = Field(gt=0)
    id_estado: int = Field(gt=0)
    id_documento: int | None = Field(default=None, gt=0)
    detalle: str | None = None


class ExpedienteRequisitoUpdate(AuditInput):
    id_estado: int | None = Field(default=None, gt=0)
    id_documento: int | None = Field(default=None, gt=0)
    detalle: str | None = None


class ExpedienteRequisitoResponse(ExpedienteRequisitoCreate, AuditRead):
    id_expediente_requisito: int
    id_proyecto_nucleo: int


class UsuarioProyectoCreate(BaseModel):
    id_usuario: int = Field(gt=0)


class UsuarioProyectoResponse(AuditRead):
    id_usuario_proyecto: int
    id_usuario: int
    id_proyecto: int
    asignado_por: int
    fecha_asignacion: datetime


class TrazoProyectoCreate(AuditInput):
    version: int = Field(gt=0)
    geometria_wkt: str = Field(min_length=1)
    fuente: str = Field(min_length=1, max_length=250)
    fecha_fuente: date | None = None
    fecha_vigencia_inicio: date
    fecha_vigencia_fin: date | None = None


class TrazoProyectoResponse(AuditRead):
    id_trazo: int
    id_proyecto: int
    version: int
    geometria_wkt: str | None = None
    fuente: str
    fecha_fuente: date | None = None
    fecha_vigencia_inicio: date
    fecha_vigencia_fin: date | None = None


class ImportacionArchivoResponse(AuditRead):
    id_importacion: int
    id_proyecto: int
    tipo_objetivo: Literal["trazo_proyecto", "nucleo_agrario", "parcela", "derecho_via_proyecto", "nucleo_agrario_gpkg", "parcela_gpkg"]
    nombre_original: str
    formato_detectado: str
    tamano_bytes: int
    sha256: str
    fuente: str
    fecha_fuente: date | None = None
    version_pipeline: str = "legacy-v1"
    alcance_entrega: Literal["completa", "parcial"]
    id_importacion_anterior: int | None = None
    srid_trabajo: int = 4326
    crs_original: str | None = None
    crs_destino: str
    estado: str
    total_features: int
    features_procesados: int
    validos: int
    advertencias: int
    errores: int
    importados: int
    descartados: int
    confirmacion_explicita: bool
    reporte: dict[str, Any]


CodigoDiagnosticoGis = Literal[
    "UNIVERSO_DESTINOS_VACIO", "IDENTIDAD_NUCLEO_INSUFICIENTE",
    "CLAVE_SIN_COINCIDENCIA_EN_UNIVERSO", "NOMBRE_SIN_COINCIDENCIA_EN_UNIVERSO",
    "MUNICIPIO_INCOMPATIBLE", "ENTIDAD_INCOMPATIBLE", "TIPO_NUCLEO_INCOMPATIBLE",
    "NUMERO_PARCELA_AUSENTE", "PARCELA_SIN_COINCIDENCIA_EN_UNIVERSO",
    "VARIANTE_FORMATO_PENDIENTE_REVISION", "MULTIPLES_DESTINOS_COMPATIBLES",
    "ID_ADMINISTRATIVO_SIN_COINCIDENCIA_EN_UNIVERSO",
    "DIAGNOSTICO_HISTORICO_NO_DISPONIBLE",
]


class DescartesTerritorialesGis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    municipio: int = Field(default=0, ge=0)
    entidad: int = Field(default=0, ge=0)
    tipo_nucleo: int = Field(default=0, ge=0)


class VarianteFormatoGis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    campo: Literal["PARCELA", "Num_parcela", "no_parcela"]
    regla: Literal["DIFERENCIA_CEROS_INICIALES_SEGMENTO_NUMERICO"]
    destinos_observados: int = Field(gt=0)


class EvidenciaDiagnosticoGis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destinos_evaluados: int | None = Field(default=None, ge=0)
    nucleos_evaluados: int | None = Field(default=None, ge=0)
    nucleos_compatibles: int | None = Field(default=None, ge=0)
    parcelas_evaluadas: int | None = Field(default=None, ge=0)
    candidatos: int | None = Field(default=None, ge=0)
    descartes_territoriales: DescartesTerritorialesGis | None = None
    variantes_formato: list[VarianteFormatoGis] = Field(default_factory=list)


class DiagnosticoConciliacionGisResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal["1"] = "1"
    origen: Literal["registrado", "no_disponible"]
    codigos: list[CodigoDiagnosticoGis]
    mensaje: str
    campos_evaluados: list[str]
    evidencia: EvidenciaDiagnosticoGis

    @model_validator(mode="after")
    def validar_disponibilidad(self):
        unavailable = "DIAGNOSTICO_HISTORICO_NO_DISPONIBLE"
        if self.origen == "no_disponible":
            if self.codigos != [unavailable] or self.campos_evaluados or self.evidencia != EvidenciaDiagnosticoGis():
                raise ValueError("Un diagnóstico no disponible no contiene causas ni evidencia inferida")
        elif unavailable in self.codigos:
            raise ValueError("Un diagnóstico registrado no es histórico no disponible")
        return self


class ImportacionFeatureResponse(ORMModel):
    id_importacion_feature: int
    id_importacion: int
    indice_feature: int
    capa_origen: str | None = None
    id_externo: str | None = None
    tipo_geometria: str | None = None
    atributos_originales: dict[str, Any]
    atributos_normalizados: dict[str, Any]
    estado: str
    errores: list[Any]
    advertencias: list[Any]
    transformaciones: list[Any]
    advertencias_aceptadas: bool
    registro_destino_id: int | None = None
    estado_conciliacion: str = "pendiente"
    crs_fuente: str | None = None
    dimension_fuente: str | None = None
    id_ciclo_conciliacion: int | None = None
    diagnostico: DiagnosticoConciliacionGisResponse | None = None

    @field_validator("atributos_originales", "atributos_normalizados")
    @classmethod
    def exclude_personal_attributes(cls, value):
        from .services.gis_attributes import sanitize_attributes
        return sanitize_attributes(value)


class ImportacionConfirmarRequest(BaseModel):
    confirmacion_explicita: Literal[True]
    aceptar_advertencias: bool = False


class DashboardConvenioDetalle(BaseModel):
    id_convenio: int
    ambito: Ambito
    tipo_convenio: str | None
    consecutivo: int
    fecha_firma: date | None


class ReporteNucleoReferencia(BaseModel):
    id_proyecto_nucleo: int
    nombre_nucleo: str


class ReporteAfectacionReferencia(BaseModel):
    id_afectacion: int
    id_proyecto_nucleo: int
    tipo_afectacion: Ambito
    situacion: str | None
    superficie_afectada_ha: Decimal | None


class ReporteConvenioReferencia(BaseModel):
    id_convenio: int
    id_proyecto_nucleo: int
    tipo_convenio: str | None
    consecutivo: int
    ambito: Ambito
    descripcion_instrumento: str | None
    fecha_firma: date | None


class ReporteConvenioEventoReferencia(ReporteConvenioReferencia):
    fecha_programada_firma: date | None


class ReporteConvenioEventoVinculoReferencia(BaseModel):
    item: ReporteConvenioEventoReferencia
    id_afectacion: int


class ReporteAsambleaReferencia(BaseModel):
    id_asamblea: int
    id_proyecto_nucleo: int
    proposito: str | None


class ReporteConvenioContextoReferencia(BaseModel):
    item: ReporteConvenioReferencia
    id_afectacion: int


class ReporteReferenciasResponse(BaseModel):
    """Solo IDs legibles; ausentes/inactivos/ajenos se omiten sin distinguirlos."""
    nucleos: list[ReporteNucleoReferencia]
    afectaciones: list[ReporteAfectacionReferencia]
    convenios: list[ReporteConvenioReferencia]


class ReporteContextoReferenciasResponse(BaseModel):
    nucleos: list[ReporteNucleoReferencia]
    afectaciones: list[ReporteAfectacionReferencia]
    convenios: list[ReporteConvenioContextoReferencia]
    asambleas: list[ReporteAsambleaReferencia]


class MapaResumenResponse(BaseModel):
    nucleos: int
    parcelas: int
    afectaciones: int
    superficie: Decimal | None
    sin_superficie: int


class MapaIndicadoresResponse(BaseModel):
    """Indicadores del mapa; null señala catálogo de celebración no disponible."""

    asambleas_realizadas: int | None = Field(ge=0)
    convenios_individuales: int = Field(ge=0)
    convenios_colectivos: int = Field(ge=0)
    convenios_firmados: int = Field(ge=0)


class DashboardConveniosResponse(BaseModel):
    """Active unique agreements reachable from the dashboard's first 100 nuclei."""
    individuales: int
    colectivos: int
    formalizados: int
    convenios: list[DashboardConvenioDetalle]


class DashboardResumenResponse(BaseModel):
    """COP operativo completo; independiente de KPI históricos e indicadores GIS."""
    total_nucleos: int = Field(ge=0)
    total_convenios: int = Field(ge=0)
    individuales: int = Field(ge=0)
    colectivos: int = Field(ge=0)
    formalizados: int = Field(ge=0)


class DashboardNucleoDetalle(BaseModel):
    id_proyecto_nucleo: int
    id_nucleo: int
    nombre_nucleo: str
    id_municipio: int
    municipio: str
    id_entidad: int
    entidad: str


class DashboardPaginaBase(BaseModel):
    total: int = Field(ge=0)
    revision: str = Field(pattern=r"^[0-9a-f]{32}$")
    hay_mas: bool
    siguiente_id: int | None


class DashboardNucleosPagina(DashboardPaginaBase):
    items: list[DashboardNucleoDetalle]


class DashboardConveniosPagina(DashboardPaginaBase):
    items: list[DashboardConvenioDetalle]


class DashboardKpiResponse(ORMModel):
    id_proyecto: int
    anio: int
    indicador: str
    programado: int
    realizado: int
    cantidad: int
    superficie_ha: Decimal | None = None
    monto: Decimal | None = None


class ReporteAvancePeriodoResponse(DashboardKpiResponse):
    id_entidad: int
    ambito: str | None = None
    tipo_cop_operativo: str | None = None
    tipo_convenio: str | None = None
    destino_superficie: str | None = None
    mes: int
    trimestre: int


class ReporteSnapshotActualResponse(ORMModel):
    id_proyecto: int
    id_entidad: int
    ambito: str
    indicador: str
    tipo_cop_operativo: str | None = None
    destino_superficie: str | None = None
    cantidad: int
    superficie_ha: Decimal | None = None
    monto: Decimal | None = None


class FifonafeCoberturaResponse(ORMModel):
    id_proyecto: int
    ambito: Ambito
    universo_solicitudes: int
    solicitudes_recibidas_acreditadas: int
    eventos_consulta_sin_ciclo: int
    respuestas_sin_soporte: int
    actuaciones_sin_soporte: int
    completos_integrales: int
    pendientes_integrales: int


class FifonafeIndicadorInstitucionalResponse(ORMModel):
    id_proyecto: int
    anio: int
    solicitudes_recibidas: int
    solicitudes_resueltas_positivas: int
    porcentaje: Decimal | None = None


# These aliases apply only to the new report. Keep Decimal in Python and emit
# fixed-point strings in JSON; Decimal's default serializer may emit "0E-7".
DecimalConvenioReporte = Annotated[
    Decimal,
    Field(allow_inf_nan=False),
    PlainSerializer(lambda value: format(value, "f"), return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?[0-9]+(?:\.[0-9]+)?$"}, mode="serialization"),
]
ImporteConvenioReporte = Annotated[
    Decimal,
    Field(decimal_places=2, allow_inf_nan=False),
    PlainSerializer(lambda value: format(value, ".2f"), return_type=str, when_used="json"),
    WithJsonSchema({"type": "string", "pattern": r"^-?[0-9]+\.[0-9]{2}$"}, mode="serialization"),
]


class SuperficieConvenioReporte(BaseModel):
    origen: str
    superficie_m2: DecimalConvenioReporte | None
    subtotal_conocido_m2: DecimalConvenioReporte | None
    registros: int
    registros_sin_superficie: int


class EventoRanConvenioReporte(BaseModel):
    id_tramite_ran: int
    id_evento_ran: int
    ordinal: int
    tipo_evento: str
    fecha_evento: date | None
    id_documento: int | None


class TramiteRanConvenioReporte(BaseModel):
    id_tramite_ran: int
    eventos: list[EventoRanConvenioReporte]


class ResumenRanConvenioReporte(BaseModel):
    criterio: Literal["primera_fecha_historica_por_tipo"] = "primera_fecha_historica_por_tipo"
    fecha_ingreso: date | None
    fecha_inscripcion: date | None
    ingreso: EventoRanConvenioReporte | None
    inscripcion: EventoRanConvenioReporte | None
    tramite_vigente_determinado: Literal[False] = False
    multiples_tramites: bool
    fechas_de_distintos_tramites: bool
    cantidad_reingresos: int
    eventos_sin_fecha: int
    tramites: list[TramiteRanConvenioReporte]


class UnidadConvenioReporte(BaseModel):
    id_afectacion_unidad: int
    id_afectacion: int
    id_unidad_agraria: int
    id_parcela: int | None
    no_parcela: str | None
    id_destino_superficie: int | None
    destino_codigo: str | None
    destino_nombre: str | None
    superficie_afectada_m2: DecimalConvenioReporte | None


class ParcelaConvenioReporte(BaseModel):
    id_parcela: int
    no_parcela: str | None
    ids_afectacion_unidad: list[int]


class AfectacionConvenioReporte(BaseModel):
    id_convenio_afectacion: int
    id_afectacion: int
    rol: str
    tipo_cop_operativo: str | None
    superficie_afectada_m2: DecimalConvenioReporte | None
    efecto_superficie: EfectoSuperficie
    superficie_impacto_m2: DecimalConvenioReporte | None


class DestinoConvenioReporte(BaseModel):
    id_destino_superficie: int | None
    codigo: str | None
    nombre: str | None
    superficie: SuperficieConvenioReporte
    ids_afectacion_unidad: list[int]


class ConvenioGeneralBaseReporte(BaseModel):
    no: int = Field(description="Ordinal del convenio en su ámbito y filtro, antes de paginar.")
    id_convenio: int
    id_proyecto_nucleo: int
    id_entidad: int
    estado: str
    id_municipio: int
    municipio: str
    id_nucleo: int
    nucleo_agrario: str
    ambito: Ambito
    tipo_instrumento: Literal["convenio", "otro"]
    tipo_convenio: NaturalezaConvenioReporte | None
    modalidad_especial: str | None
    tipo_cop_operativo: str | None
    clasificacion_cop_incompleta: bool
    id_convenio_padre: int | None
    estado_antecedente: EstadoAntecedente | None
    efecto_monto: EfectoMonto
    fecha_firma_cop: date | None = Field(description="Fecha capturada; no acredita firma documental.")
    monto_total_90: ImporteConvenioReporte | None = Field(description="convenio.monto_90, MXN; no prorrateable.")
    monto_total_100: ImporteConvenioReporte | None = Field(description="convenio.monto_100, MXN; no prorrateable.")
    superficie_declarada_m2: DecimalConvenioReporte | None
    superficie_administrativa_afectada: SuperficieConvenioReporte
    superficie_unidades: SuperficieConvenioReporte
    superficie_geometrica_m2: None = Field(default=None, description="No calculada por este reporte.")
    afectaciones: list[AfectacionConvenioReporte]
    unidades: list[UnidadConvenioReporte]
    ran_convenio: ResumenRanConvenioReporte
    fecha_ingreso_ran_convenio: date | None
    fecha_inscripcion_ran_convenio: date | None
    advertencias: list[str]


class ConvenioIndividualGeneralReporte(ConvenioGeneralBaseReporte):
    ambito: Literal["individual"]
    parcelas: list[ParcelaConvenioReporte]
    superficie_excel_m2: None = Field(default=None, description="Pendiente elegir entre candidatos; no se infiere.")


class ConvenioColectivoGeneralReporte(ConvenioGeneralBaseReporte):
    ambito: Literal["colectivo"]
    destinos: list[DestinoConvenioReporte]
    id_asamblea_autorizacion: int | None
    id_convocatoria_celebrada: int | None
    fecha_asamblea_realizada: date | None
    ran_asamblea: ResumenRanConvenioReporte
    fecha_ingreso_ran_asamblea: date | None
    fecha_inscripcion_ran_asamblea: date | None


class PaginaConveniosReporte(BaseModel):
    total: int
    pagina: int
    tamano_pagina: int | None
    hay_mas: bool


class ReporteGeneralConveniosResponse(BaseModel):
    version: Literal["1"] = "1"
    id_proyecto: int
    completo: bool
    orden: Literal["id_entidad,id_municipio,id_nucleo,id_convenio"] = "id_entidad,id_municipio,id_nucleo,id_convenio"
    individuales: list[ConvenioIndividualGeneralReporte]
    colectivos: list[ConvenioColectivoGeneralReporte]
    paginacion_individuales: PaginaConveniosReporte
    paginacion_colectivos: PaginaConveniosReporte


class EntidadConveniosReporte(BaseModel):
    id_entidad: int
    estado: str
    individuales: int
    colectivos: int


class EntidadesConveniosReporteResponse(BaseModel):
    id_proyecto: int
    entidades: list[EntidadConveniosReporte]


class LimiteConveniosReporteDetalle(BaseModel):
    codigo: Literal["REPORTE_EXCEDE_LIMITE"] = "REPORTE_EXCEDE_LIMITE"
    limite_convenios: int = Field(gt=0, description="Límite de cabeceras, no de parcelas o destinos.")
    total_convenios: int = Field(gt=0)
    mensaje: str = "Acote los filtros; no se devolvieron datos parciales."


class LimiteConveniosReporteResponse(BaseModel):
    detail: LimiteConveniosReporteDetalle


class ConvenioValorDeclaradoResponse(ORMModel):
    id_convenio: int
    concepto: str
    id_proyecto: int | None = None
    id_entidad: int | None = None
    id_proyecto_nucleo: int | None = None
    ambito: str | None = None
    tipo_cop_operativo: str | None = None
    tipo_convenio: str | None = None
    unidad: str | None = None
    valor_declarado: Decimal | None = None
    fecha_instrumento_reportada: date | None = None
    firma_acreditada: bool | None = None


class ConvenioImpactoResponse(ORMModel):
    clave_impacto: str
    id_proyecto: int | None = None
    id_entidad: int | None = None
    id_proyecto_nucleo: int | None = None
    id_convenio: int | None = None
    id_convenio_afectacion: int | None = None
    id_afectacion: int | None = None
    ambito: str | None = None
    tipo_cop_operativo: str | None = None
    tipo_convenio: str | None = None
    concepto: str | None = None
    unidad: str | None = None
    efecto: str | None = None
    fecha_efecto: date | None = None
    valor_impacto: Decimal | None = None
    pendiente: bool | None = None
    firma_acreditada: bool | None = None


class ReporteConvenioImpactoPeriodoResponse(ORMModel):
    id_proyecto: int
    id_entidad: int
    ambito: str
    tipo_cop_operativo: str | None = None
    tipo_convenio: str | None = None
    concepto: str
    unidad: str
    efecto: str
    anio: int
    mes: int
    trimestre: int | None = None
    cantidad: int
    valor_impacto: Decimal | None = None


class ConvenioCoberturaImpactoResponse(ORMModel):
    id_proyecto: int
    id_entidad: int
    ambito: str
    concepto: str
    unidad: str
    universo: int
    clasificados: int
    pendientes: int
    sin_firma_acreditada: int


class ConvenioColectivoDestinoResponse(ORMModel):
    id_proyecto: int
    id_entidad: int
    id_proyecto_nucleo: int
    id_convenio: int
    id_asamblea: int | None = None
    ambito: str
    tipo_convenio: str | None = None
    tipo_cop_operativo: str | None = None
    destino_superficie: str | None = None
    superficie_ha: Decimal | None = None
    superficie_declarada_ha: Decimal | None = None
    monto_declarado: Decimal | None = Field(
        default=None,
        description=(
            "Monto económico declarado del instrumento (c.monto_100). Es un atributo descriptivo "
            "NO ADITIVO que pertenece al convenio completo y no representa el monto del destino. "
            "Para agregados económicos oficiales debe contarse una sola vez por id_convenio."
        ),
    )
    fecha_firma: date | None = None
    anio: int | None = None
    mes: int | None = None
    trimestre: int | None = None


class BitacoraResponse(ORMModel):
    id_bitacora: int
    id_usuario: int | None = None
    id_proyecto: int | None = None
    id_proyecto_nucleo: int | None = None
    id_nucleo: int | None = None
    entidad_tipo: str
    entidad_id: int | None = None
    accion: str
    valor_anterior: dict[str, Any] | None = None
    valor_nuevo: dict[str, Any] | None = None
    fecha_hora: datetime
    ip_origen: str | None = None
    user_agent: str | None = None


class AuditUserSummary(ORMModel):
    id_usuario: int
    nombre: str
    apellido_paterno: str
    apellido_materno: str | None = None
    correo: str


class AuditFieldChange(BaseModel):
    campo: str
    anterior: Any = None
    nuevo: Any = None


class AuditNucleusOption(BaseModel):
    id_nucleo: int
    nombre_nucleo: str
    id_nucleo_fuente: str | None
    municipio: str
    entidad: str


class AuditNucleusPage(BaseModel):
    items: list[AuditNucleusOption]
    mas: bool


class AuditChangeItem(BaseModel):
    id_bitacora: int
    fecha_hora: datetime
    usuario: AuditUserSummary | None = None
    id_proyecto: int | None = None
    id_proyecto_nucleo: int | None = None
    id_nucleo: int | None = None
    nombre_nucleo: str | None = None
    entidad_tipo: str
    entidad_id: int | None = None
    accion: str
    accion_descripcion: str
    cambios: list[AuditFieldChange]


class AuditChangePageResponse(BaseModel):
    total: int
    items: list[AuditChangeItem]


class AuditAccessItem(BaseModel):
    id_evento: int
    fecha_hora: datetime
    usuario: AuditUserSummary | None = None
    usuario_actor: AuditUserSummary | None = None
    tipo_evento: str
    motivo_codigo: str
    detalle: str | None = None
    id_sesion: int | None = None
    ip_origen: str | None = None
    user_agent: str | None = None


class AuditAccessPageResponse(BaseModel):
    total: int
    items: list[AuditAccessItem]


class ConfiguracionGisRequest(BaseModel):
    srid_trabajo: int = Field(gt=0, le=998999)


class ConfiguracionGisResponse(ORMModel):
    id_proyecto: int
    srid_trabajo: int


class CandidatoGisResponse(ORMModel):
    id_candidato: int
    id_ciclo: int
    id_importacion_feature: int
    id_proyecto_nucleo: int
    id_parcela: int | None = None
    criterio: str
    clasificacion: str
    coincidencias: list[str]
    estado: str
    id_usuario_revision: int | None = None
    fecha_revision: datetime | None = None
    usuario_revision_nombre: str | None = None


class DecisionGisRequest(BaseModel):
    accion: Literal["seleccionar", "confirmar", "rechazar", "ignorar"]
    id_candidato: int | None = None
    confirmacion_explicita: bool = False
    aceptar_advertencias: bool = False
    motivo: str | None = Field(default=None, max_length=250)


class DecisionGisResponse(ORMModel):
    id_decision: int
    id_ciclo: int
    id_importacion_feature: int
    id_candidato: int | None = None
    accion: str
    motivo: str | None = None
    creado_por: int
    creado_en: datetime
    creado_por_nombre: str | None = None


class SolicitudGisRequest(BaseModel):
    motivo: str = Field(min_length=1, max_length=250)
    clave_solicitud: str = Field(description="UUID de idempotencia; reutilizarlo en reintentos")

    @field_validator("clave_solicitud")
    @classmethod
    def uuid_request(cls, value):
        from uuid import UUID
        return str(UUID(value))

    @field_validator("motivo")
    @classmethod
    def nonblank_reason(cls, value):
        if not value.strip():
            raise ValueError("El motivo es obligatorio")
        return value.strip()


class ReconciliarGisRequest(SolicitudGisRequest):
    incluir_ambiguos: bool = True
    reabrir_rechazados: bool = False


class AdvertenciaUniversoGisResponse(BaseModel):
    codigo: Literal["SIN_NUCLEOS_VINCULADOS", "SIN_PARCELAS_ELEGIBLES", "SIN_DESTINOS_APLICABLES"]
    mensaje: str


class UniversoAdministrativoGisResponse(BaseModel):
    version: Literal["1"] = "1"
    origen: Literal["actual", "ciclo"]
    disponibilidad: Literal["disponible", "parcial", "no_disponible"]
    tipo_objetivo: str | None = None
    id_ciclo: int | None = None
    fecha_evaluacion: datetime | None = None
    nucleos_vinculados_activos: int | None = Field(default=None, ge=0)
    parcelas_elegibles_vinculadas: int | None = Field(default=None, ge=0)
    destinos_aplicables: int | None = Field(default=None, ge=0)
    advertencias: list[AdvertenciaUniversoGisResponse] = Field(default_factory=list)


class CicloGisResponse(ORMModel):
    id_ciclo: int
    id_importacion: int
    numero_ciclo: int
    tipo_ciclo: str
    motivo: str
    estado: str
    fecha_inicio: datetime
    fecha_fin: datetime | None = None
    id_usuario: int
    version_algoritmo: str
    universo_destinos: list[dict[str, Any]]
    resumen: dict[str, Any]
    usuario_nombre: str | None = None
    universo_administrativo: UniversoAdministrativoGisResponse | None = None


class RevisionGisDecisionRequest(SolicitudGisRequest):
    accion: Literal["revisado", "no_aplica", "aplicado"]
    id_seguimiento_evento: int | None = Field(default=None, gt=0)


class RevisionGisDecisionResponse(ORMModel):
    id_decision: int
    id_revision: int
    accion: str
    motivo: str
    id_seguimiento_evento: int | None = None
    creado_por: int
    creado_en: datetime
    creado_por_nombre: str | None = None


class ResultadoCicloGisResponse(BaseModel):
    id_importacion_feature: int
    estado_matching: str
    estado_resultado: str
    candidatos: list[CandidatoGisResponse]
    decisiones: list[DecisionGisResponse]
    diagnostico: DiagnosticoConciliacionGisResponse | None = None


class DetalleCicloGisResponse(CicloGisResponse):
    features: list[ResultadoCicloGisResponse]


class DestinoGisResponse(BaseModel):
    nombre_nucleo: str | None = None
    municipio: str | None = None
    entidad: str | None = None
    numero_parcela: str | None = None


class RevisionGisResponse(BaseModel):
    id_revision: int
    id_proyecto: int
    objetivo: Literal['ddv','nucleo','parcela']
    id_proyecto_nucleo: int | None = None
    id_parcela: int | None = None
    id_feature_nueva: int | None = None
    id_importacion_anterior: int | None = None
    id_importacion_nueva: int
    id_nucleo_geometria_anterior: int | None = None
    id_nucleo_geometria_nueva: int | None = None
    id_parcela_geometria_anterior: int | None = None
    id_parcela_geometria_nueva: int | None = None
    id_ddv_anterior: int | None = None
    id_ddv_nueva: int | None = None
    tipo_cambio: str
    subtipo_cambio: str | None = None
    estado_revision: Literal['pendiente','revisado','no_aplica','aplicado']
    srid_medicion: int | None = None
    area_anterior_m2: float | None = None
    area_nueva_m2: float | None = None
    area_diferencia_m2: float | None = None
    porcentaje_diferencia: float | None = None
    metricas: dict[str,Any]
    creado_en: datetime
    creado_por: int
    creado_por_nombre: str | None = None
    destino: DestinoGisResponse | None = None


class DetalleRevisionGisResponse(RevisionGisResponse):
    decisiones: list[RevisionGisDecisionResponse]
