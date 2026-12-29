"""Conversión conservadora para la prevalidación. No evalúa expresiones."""
import math
import re
from datetime import date, datetime
from decimal import Decimal

from app.services.identifiers import normalize_parcel_number, normalize_text


def label(value):
    return re.sub(r"[^a-z0-9%]+", " ", normalize_text(value)).strip()


# Solo equivalencias explícitas. Los encabezados genéricos se asignan por perfil.
ALIASES = {
    "proyecto": ("proyecto", "clave proyecto", "clave de proyecto"),
    "entidad": ("entidad", "estado de la republica", "entidad federativa"),
    "municipio": ("municipio",),
    "nucleo": ("núcleo agrario", "ejido", "nombre del núcleo", "núcleo"),
    "consecutivo": ("consecutivo",),
    "parcela": ("parcela", "no de parcela", "no parcela", "número de parcela", "parcela afectada"),
    "parcela_ppt": ("no de parcela ppt", "no parcela ppt"),
    "titular": ("titular", "nombre del titular", "nombre de la persona titular de la parcela"),
    "certificado": ("certificado parcelario",),
    "folio": ("folio de derechos",),
    "tipo_cop": ("tipo cop", "tipo de cop"),
    "tipo_convenio": ("tipo convenio", "tipo de convenio"),
    "antecedente": ("referencia convenio padre", "convenio antecedente"),
    "tipo_actividad": ("tipo actividad", "tipo de actividad"),
    "tipo_afectacion": ("tipo de afectación", "tipo afectación"),
    "tipo_asamblea": ("tipo de asamblea",),
    "fecha_firma_programada": ("fecha programada para firma", "fecha programada de firma"),
    "fecha_firma": ("fecha firma", "firma cop", "fecha de firma", "convenio firmado fecha"),
    "fecha_programada": ("fecha programada",),
    "fecha_realizada": ("fecha realizada",),
    "fecha_reunion": ("reunión realizada fecha",),
    "fecha_caminamiento": ("fecha de caminamiento", "caminamiento realizado fecha"),
    "fecha_asamblea": ("asamblea realizada fecha",),
    "fecha_inicio_orv": ("inicio vigencia orv", "inicio de vigencia orv"),
    "fecha_ingreso_ran": ("fecha de ingreso al ran", "convenio ingresado al ran fecha"),
    "fecha_inscripcion_ran": ("fecha de inscripción ran", "convenio inscrito en el ran fecha"),
    "objetivo_ran": ("objetivo ran", "trámite ran de"),
    "fecha_pago": ("fecha pago", "fecha de pago"),
    "monto_pago": ("importe pagado", "monto pago", "monto pagado"),
    "beneficiario": ("beneficiario del pago", "nombre del beneficiario"),
    "indemnizacion": ("referencia indemnización",),
    "fecha_resolucion": ("fecha resolución indemnización",),
    "estatus_indemnizacion": ("estatus indemnización", "estado de indemnización"),
    "fecha_padron": ("fecha de padrón", "fecha padrón", "fecha de padrón emisión"),
    "fecha_fin_orv": ("fecha de vencimiento de orv", "fin vigencia orv"),
    "superficie_ha": ("superficie ha", "superficie total ha", "superficie afectada ha",
                      "superficie total real afectada ha", "superficie total real afectada ha 2"),
    "superficie_m2": ("superficie m2", "superficie afectada m2", "superficie total real afectada m2"),
    "monto_90": ("convenio monto 90%", "monto 90%"),
    "monto_100": ("convenio monto 100%", "monto 100%"),
    "monto_bdt": ("monto bdt",),
}
HEADERS = {label(alias): field for field, aliases in ALIASES.items() for alias in aliases}
MISSING = {"sin dato", "sin datos", "s/d", "pendiente", "no aplica", "n/a"}
IDENTIFIERS = {"consecutivo", "proyecto", "parcela", "parcela_ppt", "certificado", "folio",
               "indemnizacion", "antecedente"}


def date_states(profile):
    aliases = profile.get("estados_fecha", {})
    if not isinstance(aliases, dict):
        raise ValueError("Se esperaba un objeto de estados")
    states = {"para entrega": "por_entregar", "para entregar": "por_entregar",
              "entregado": "entregado"}
    for raw, state in aliases.items():
        if not raw.strip() or any(c.isdigit() for c in raw) or not isinstance(state, str) or not state.strip():
            raise ValueError("Estado de fecha no válido")
        states[normalize_text(raw)] = state.strip()
    return states


def precision_hint(raw):
    # Una unidad de representación como máximo, con tope absoluto para importes grandes.
    if isinstance(raw, float) and 0 < abs(raw - round(raw, 2)) <= min(math.ulp(raw), 1e-7):
        return "posible_ruido_decimal"
    return "decimales_adicionales"


def number(value):
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    s = value.strip().removeprefix("$").strip()
    if re.fullmatch(r"\d{1,3}(,\d{3})+\.\d+", s):
        s = s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+,\d+", s):
        s = s.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+,\d{1,2}", s):
        s = s.replace(",", ".")
    elif not re.fullmatch(r"\d+(\.\d+)?", s):
        raise ValueError("numero_ambiguo")
    return Decimal(s)


def normalize(field, value, fmt=""):
    """Devuelve el valor de comparación o una causa de revisión estable."""
    if value is None or not str(value).strip():
        return None
    if isinstance(value, bool):
        raise ValueError("tipo_incompatible")
    s = str(value).strip()
    if field == "estatus_indemnizacion" and normalize_text(s) == "pendiente":
        return "pendiente"
    if normalize_text(s) in MISSING:
        raise ValueError("no_aplica" if normalize_text(s) in {"no aplica", "n/a"} else "sin_dato")
    if field.startswith("fecha_"):
        if isinstance(value, date):
            return value.isoformat()[:10]
        if not re.search(r"\d", s):
            raise ValueError("texto_en_fecha")
        if len(re.findall(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}", s)) > 1:
            raise ValueError("varias_fechas")
        if not re.fullmatch(r"(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}([/-])\d{1,2}\1\d{4})", s):
            raise ValueError("fecha_por_aclarar")
        for pattern in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
            try:
                return datetime.strptime(s, pattern).date().isoformat()
            except ValueError:
                pass
        raise ValueError("fecha_invalida")
    if isinstance(value, date):
        raise ValueError("tipo_incompatible")
    if field.startswith(("superficie_", "monto_")):
        agrarian = re.fullmatch(r"(\d+)-(\d{1,2})-(\d{1,2}(?:[.,]\d+)?)", s)
        if field == "superficie_ha" and agrarian:
            h, a, c = agrarian.groups()
            result = Decimal(h) + Decimal(a)/100 + Decimal(c.replace(",", "."))/10000
        else:
            result = number(value)
        if field == "superficie_m2":
            result /= 10000
        digits, scale = (8, 7) if field.startswith("superficie_") else (16, 2)
        if not result.is_finite() or not 0 <= result < 10**digits:
            raise ValueError("fuera_de_rango")
        if result != round(result, scale):
            raise ValueError("precision_excesiva")
        return result
    if field in IDENTIFIERS and isinstance(value, (int, float)):
        # Un consecutivo decimal requiere confirmar la convención de la fuente.
        if abs(value) >= 10**15 or isinstance(value, float) and (
            not value.is_integer() or field == "consecutivo"
        ):
            raise ValueError("identificador_numerico_ambiguo")
        s = str(int(value))
        if re.fullmatch("0+", fmt):
            s = s.zfill(len(fmt))
    if field in {"parcela", "parcela_ppt"}:
        return normalize_parcel_number(s)
    return normalize_text(s)
