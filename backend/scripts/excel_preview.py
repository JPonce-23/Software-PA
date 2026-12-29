"""Propuestas de lectura por fila. No crean registros ni suman importes."""
from openpyxl.utils import column_index_from_string

from .excel_values import label, normalize


# Un grupo sin datos no genera propuesta. Los campos de contexto, por sí
# solos, no acreditan un convenio, una afectación o un pago.
GROUPS = {
    "parcela": ("parcela", "certificado", "folio", "titular"),
    "padron": ("fecha_padron",),
    "orv": ("fecha_inicio_orv", "fecha_fin_orv"),
    "reunion": ("fecha_reunion",),
    "caminamiento": ("fecha_caminamiento",),
    "actividad": ("tipo_actividad", "fecha_programada", "fecha_realizada"),
    "asamblea": ("fecha_asamblea", "tipo_asamblea"),
    "afectacion": ("tipo_afectacion", "superficie_ha"),
    "convenio": ("tipo_convenio", "fecha_firma_programada", "fecha_firma",
                 "monto_90", "monto_100", "monto_bdt"),
    "tramite_ran": ("fecha_ingreso_ran", "fecha_inscripcion_ran"),
    "indemnizacion": ("estatus_indemnizacion", "fecha_resolucion"),
    "pago": ("fecha_pago", "monto_pago"),
}
CONTEXT = {
    "convenio": ("tipo_cop", "antecedente"),
    "tramite_ran": ("objetivo_ran",),
    "pago": ("beneficiario", "indemnizacion"),
}
CONTRACTS = {"cop original", "modificatorio", "ampliacion", "ampliacion remanente",
             "obras complementarias"}


PRIMARY_FIELDS = {field for fields in GROUPS.values() for field in fields}
FIELD_KIND = {field: kind for kind, fields in GROUPS.items()
              for field in fields + CONTEXT.get(kind, ())}
CANONICAL = {"parcela_ppt": "parcela", "superficie_m2": "superficie_ha"}


def scope(key):
    """Las claves de bloque son internas. Los nombres de dominio no cambian."""
    prefix, _, field = key.rpartition(":")
    kind = FIELD_KIND.get(CANONICAL.get(field, field))
    return f"{prefix}:{kind}" if prefix and kind else kind


CLASSIFICATIONS = {
    "tipo_convenio": CONTRACTS,
    "tipo_afectacion": {"individual", "colectivo"},
    "objetivo_ran": {"asamblea", "convenio", "orv"},
    "tipo_actividad": {"sensibilizacion", "caminamiento"},
}


def profile_defaults(profile, grouped, assembly_types):
    defaults = profile.get("predeterminados", {})
    if not isinstance(defaults, dict):
        raise ValueError("Se esperaba un objeto de clasificaciones")
    targets = {scope(key) for key in grouped}
    result = {}
    for key, raw in defaults.items():
        field = key.split(":")[-1]
        allowed = assembly_types if field == "tipo_asamblea" else CLASSIFICATIONS.get(field)
        if not isinstance(raw, str) or scope(key) not in targets or not allowed:
            raise ValueError("Clasificación sin bloque o campo válido")
        value = normalize(field, raw)
        if value not in allowed:
            raise ValueError("Clasificación desconocida")
        result[key] = value
    return result


def apply_defaults(values, defaults, grouped, row):
    # Una clasificación no crea eventos ni sustituye datos explícitos o inválidos.
    if not defaults:
        return {}
    active = {scope(k) for k in values if k.split(":")[-1] in PRIMARY_FIELDS}
    applied = {}
    for key, value in defaults.items():
        if scope(key) not in active or key in values:
            continue
        if key in grouped:
            columns = grouped[key]
            if len(columns) != 1:
                continue
            index = column_index_from_string(columns[0])
            if index <= len(row) and row[index-1].value is not None:
                continue
        applied[key] = value
    values.update(applied)
    return applied


def interpret(values, report, assembly_types):
    groups = {}
    for key, value in values.items():
        target = scope(key)
        if target:
            groups.setdefault(target, {})[key.split(":")[-1]] = value
    proposals = {}
    for target, fields in groups.items():
        kind = target.split(":")[-1]
        if any(field in fields for field in GROUPS[kind]):
            proposals[target] = [k for k in GROUPS[kind] + CONTEXT.get(kind, ()) if k in fields]
            if kind == "asamblea" and fields.get("tipo_asamblea") not in assembly_types:
                report("tipo_asamblea_por_aclarar", target=target)
            validate(kind, fields, lambda reason, **info: report(reason, target=target, **info))
    return proposals


def validate(record, values, report):
    if record == "parcela" and "parcela" not in values:
        report("parcela_por_identificar")
    if record == "actividad":
        if values.get("tipo_actividad") not in CLASSIFICATIONS["tipo_actividad"]:
            report("tipo_actividad_por_aclarar")
        if not {"fecha_programada", "fecha_realizada"}.intersection(values):
            report("actividad_sin_fecha")
    if record == "reunion":
        report("reunion_por_clasificar")
    if record == "afectacion" and values.get("tipo_afectacion") not in CLASSIFICATIONS["tipo_afectacion"]:
        report("ambito_afectacion_por_aclarar")
    if "fecha_inicio_orv" in values and "fecha_fin_orv" in values:
        if values["fecha_fin_orv"] < values["fecha_inicio_orv"]:
            report("vigencia_orv_invertida")
    if record == "convenio":
        kind = label(values.get("tipo_convenio"))
        if kind not in CONTRACTS:
            report("tipo_convenio_por_aclarar")
        elif kind == "cop original":
            if "antecedente" in values:
                report("original_con_antecedente")
        else:
            report("antecedente_por_verificar" if "antecedente" in values else "antecedente_pendiente")
        if "monto_90" in values and "monto_100" in values and values["monto_90"] > values["monto_100"]:
            part, total = values["monto_90"], values["monto_100"]
            hint = None
            if total > 0 and part * 9 == total * 10:
                hint = "posible_inversion_90_100"
            elif total > 0 and part == total * 9:
                hint = "posible_desglose_90_10"
            report("monto_90_supera_100", diagnostico=hint)
    if record == "tramite_ran":
        if values.get("objetivo_ran") not in CLASSIFICATIONS["objetivo_ran"]:
            report("objetivo_ran_por_aclarar")
        if "fecha_ingreso_ran" in values and "fecha_inscripcion_ran" in values:
            if values["fecha_inscripcion_ran"] < values["fecha_ingreso_ran"]:
                report("revisar_secuencia_ran")
    if "estatus_indemnizacion" in values and label(values["estatus_indemnizacion"]) not in {
        "pendiente", "programado", "en proceso", "completo", "pagado", "cancelado"
    }:
        report("estatus_indemnizacion_por_aclarar")
    if record == "pago":
        if not {"fecha_pago", "monto_pago", "beneficiario"}.issubset(values):
            report("pago_incompleto")
        if values.get("monto_pago") == 0:
            report("pago_sin_importe_positivo")
        if "indemnizacion" not in values:
            report("indemnizacion_por_vincular")


def severity(reason):
    if reason.startswith(("contradiccion_", "error_excel:", "error_formula:", "fuera_de_rango:",
                          "fecha_invalida:", "tipo_incompatible:")) or reason in {
        "monto_90_supera_100", "original_con_antecedente", "vigencia_orv_invertida",
        "pago_sin_importe_positivo", "consecutivo_contradictorio",
    }:
        return "bloqueo"
    if reason in {"propuesta_parcial", "inversion_confirmada"} or reason.startswith(("sin_dato:", "no_aplica:", "estado_en_fecha:", "precision_normalizada:")):
        return "advertencia"
    return "revision"


def decision(proposals, reasons):
    if any(severity(reason) == "bloqueo" for reason in reasons):
        return "error"
    if reasons:
        return "revisar"
    return "candidata" if proposals else "solo_referencia"


def evaluate(proposals, issues):
    """Los problemas de identidad son compartidos. Los demás viajan con su registro."""
    result = {}
    for key in proposals:
        relevant = [i for i in issues if i["ambito"] in ("fila", key)]
        if key.split(":")[-1] in {"afectacion", "convenio", "pago", "indemnizacion", "tramite_ran"}:
            relevant.extend(i for i in issues if i["ambito"] == "parcela")
        blockers = [i["motivo"] for i in relevant if i["nivel"] != "advertencia"]
        result[key] = {"decision": decision(True, blockers), "incidencias": relevant}
    return result
