"""Normalización compartida por las lecturas GIS y tabulares."""
import re
import unicodedata


def normalize_parcel_number(value: str) -> str:
    """Coincide con el índice actual (espacios/caja) y el único formato Excel auditado.

    No elimina sufijos ni signos generales: sólo P.-<dígitos> equivale a P-<dígitos>.
    """
    normalized = re.sub(r"\s+", " ", value.strip()).lower()
    if re.fullmatch(r"p\.-[0-9]+", normalized):
        return "p-" + normalized[3:]
    return normalized


def normalize_text(value) -> str:
    value = unicodedata.normalize('NFKD', str(value or ''))
    return ' '.join(''.join(c for c in value if not unicodedata.combining(c)).casefold().split())
