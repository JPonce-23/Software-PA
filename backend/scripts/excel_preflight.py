"""Desde backend: python -m scripts.excel_preflight --help. Solo lectura."""
import argparse
import hashlib
import json
import sys
from collections import Counter, defaultdict
from contextlib import closing
from itertools import chain, islice
from pathlib import Path
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from app.services.identifiers import normalize_text

from .excel_matching import Comparison
from .excel_preview import (CANONICAL, apply_defaults, decision, evaluate, interpret,
                            profile_defaults, scope, severity)
from .excel_values import ALIASES, HEADERS, date_states, label, normalize, precision_hint


def block_columns(profile):
    """Las columnas compartidas de identidad quedan fuera de los bloques."""
    blocks = profile.get("bloques", {})
    if not isinstance(blocks, dict):
        raise ValueError("Se esperaba un objeto de bloques")
    result = {}
    for name, fields in blocks.items():
        if not name.strip() or ":" in name or not isinstance(fields, dict) or not fields:
            raise ValueError("Bloque no válido")
        for letter, field in fields.items():
            if letter in result or letter in profile.get("columnas", {}):
                raise ValueError("Columna repetida entre bloques")
            if not isinstance(field, str) or field not in ALIASES or scope(field) in (None, "parcela"):
                raise ValueError("Campo de bloque no válido")
            result[letter] = f"{name}:{field}"
    return result


def valid_column(key):
    if not isinstance(key, str):
        return False
    block, sep, field = key.rpartition(":")
    return field in ALIASES and (not sep or (
        bool(block.strip()) and ":" not in block and scope(field) not in (None, "parcela")))


def columns(row, profile, parents=()):
    aliases = {label(k): v for k, v in profile.get("alias", {}).items()}
    if len(aliases) != len(profile.get("alias", {})):
        raise ValueError("Alias ambiguos tras normalizar encabezados")
    explicit = profile.get("columnas", {})
    result = {}
    for i in range(1, max(len(row), len(parents)) + 1):
        letter = get_column_letter(i)
        parent = parents[i-1] if i <= len(parents) else ""
        name = label(row[i-1].value) if i <= len(row) else ""
        name = name or parent
        field = aliases.get(f"{parent} {name}", aliases.get(name, HEADERS.get(name)))
        if field in explicit.values():
            field = None
        field = explicit.get(letter, field)
        if field is not None:
            if not valid_column(field):
                raise ValueError(f"Campo de perfil desconocido: {field}")
            result[letter] = field
    return result


def header(rows, profile):
    # Se busca la línea de etiquetas, sin propagar títulos combinados a los datos.
    target = profile.get("fila")
    if target is not None and (type(target) is not int or target < 1):
        raise ValueError("fila debe ser un entero positivo")
    if "grupo" in profile and not (target and 0 < profile["grupo"] < target):
        raise ValueError("grupo debe preceder a fila")
    best, pending, score, parents = None, [], 0, []
    for n, row in rows:
        if n == profile.get("grupo"):
            # Solo se extienden títulos en una banda de grupos declarada.
            for cell in row:
                parents.append(label(cell.value) or (parents[-1] if parents else ""))
        if target and n < target:
            continue
        fields = columns(row, profile, parents)
        distinct = set(fields.values())
        if target or ("nucleo" in distinct and len(distinct) > max(1, score)):
            best, score, pending = (n, row, fields), len(distinct), []
        elif best:
            pending.append((n, row))
        if target or n >= 30:
            break
    return best, chain(pending, rows)


def read_row(row, mapping, report, states, cache=(), trace=None):
    values, invalid = {}, set()
    pending = None
    for i, cell in enumerate(row, 1):
        letter = get_column_letter(i)
        key = mapping.get(letter)
        prefix, sep, field = (key or "").rpartition(":")
        target = (scope(key) or "fila") if key else "sin_asignar"
        if trace is not None and cell.value is not None:
            trace[letter] = {"campo": field or None, "bloque": prefix or None, "original": cell.value, "formato": cell.number_format,
                             "tratamiento": "sin_asignar" if not field else "revisar"}
        if cell.data_type in ("f", "e"):
            if trace is not None:
                trace[letter]["tratamiento"] = "formula_excluida" if cell.data_type == "f" else "error_excel"
            report(("formula" if cell.data_type == "f" else "error_excel") + ":" + letter, target=target)
            if i <= len(cache) and cell.data_type == "f" and cache[i-1].data_type == "e":
                report("error_formula:" + letter, target=target)
            continue
        if not field:
            continue
        raw = cell.value
        if field.startswith("fecha_") and isinstance(raw, str):
            state = states.get(normalize_text(raw))
            if state:
                report("estado_en_fecha:" + letter, target=target, diagnostico=state)
                if trace is not None:
                    trace[letter].update(tratamiento="estado_sin_fecha", estado=state)
                continue
        if field == "consecutivo" and type(raw) in (int, float) and abs(raw) < 10**15 and int(raw) == raw:
            pending = (letter, normalize(field, int(raw), cell.number_format or ""))
            continue
        try:
            value = normalize(field, cell.value, cell.number_format or "")
        except ValueError as exc:
            hint = precision_hint(raw) if str(exc) == "precision_excesiva" and field.startswith("monto_") else None
            if hint != "posible_ruido_decimal":
                report(f"{exc}:{letter}", target=target, diagnostico=hint)
                continue
            value = normalize(field, round(raw, 2))
            report("precision_normalizada:" + letter, target=target, diagnostico=hint)
        if value is None:
            continue
        field = prefix + sep + CANONICAL.get(field, field)
        if trace is not None:
            trace[letter].update(destino=field, normalizado=value, tratamiento="interpretado")
        if field in invalid:
            continue
        if field in values and value != values[field]:
            report("contradiccion_" + field, target=target)
            values.pop(field)
            invalid.add(field)
        else:
            values[field] = value
    if trace is not None:
        for item in trace.values():
            if item.get("destino") in invalid:
                item["tratamiento"] = "contradiccion"
    return values, pending


def inspect_sheet(path, sheet, cached, profile, comparison, project, detail=None, preview=None, trace=False):
    sheet.reset_dimensions()
    rows = enumerate(sheet.iter_rows(), 1)
    selected, data = header(rows, profile)
    summary = {"hoja": sheet.title}
    if not selected:
        return dict(summary, estado="revisar_perfil" if profile else "sin_encabezado_operativo")
    first, cells, mapping = selected
    titles = {get_column_letter(i): cell.value for i, cell in enumerate(cells, 1)}
    blocks = block_columns(profile)
    if blocks.keys() - titles.keys():
        return dict(summary, estado="revisar_perfil", fila=first)
    mapping.update(blocks)
    missing = {col for col, field in profile.get("columnas", {}).items() if field and col not in mapping}
    if missing or "nucleo" not in mapping.values():
        return dict(summary, estado="revisar_perfil", fila=first)
    grouped = defaultdict(list)
    for letter, field in mapping.items():
        grouped[field].append(letter)
    defaults = profile_defaults(profile, grouped, comparison.assembly_types)
    states = date_states(profile)
    ambiguous = {field: cols for field, cols in grouped.items() if len(cols) > 1}
    mapping = {k: v for k, v in mapping.items() if v not in ambiguous}
    corrections = profile.get("inversiones_confirmadas", {})
    if not isinstance(corrections, dict):
        raise ValueError("Se esperaba una asignación por fila")
    unknown = [get_column_letter(i) for i, c in enumerate(cells, 1)
               if c.value is not None and get_column_letter(i) not in mapping]
    summary.update(fila=first, columnas=mapping, sin_asignar=unknown, ambiguas=ambiguous)
    if ambiguous.keys() & {"proyecto", "entidad", "municipio", "nucleo", "parcela", "parcela_ppt"}:
        return dict(summary, estado="revisar_perfil")
    cached.reset_dimensions()
    cache = islice(cached.iter_rows(), first, None)
    counts = Counter()
    decisions, proposals = Counter(), Counter()
    per_record, severity_counts = Counter(), Counter()
    territories = set()
    parcel_states = Counter()
    issue_groups = {}
    for (number, row), saved in zip(data, cache, strict=True):
        if not any(c.value is not None for c in row):
            continue
        source = (str(path), sheet.title, number)
        partial = any(cell.value is not None and get_column_letter(i) not in mapping
                      for i, cell in enumerate(row, 1))
        if partial:
            counts["filas_con_datos_sin_asignar"] += 1
        reasons = []
        issues = []
        related = {}
        history = {} if trace else None

        parcel_key = None
        link = comparison.approved_links.get(source)
        equivalences = {}

        def report(reason, other=None, *, target="fila", diagnostico=None, **extra):
            if reason == "antecedente_pendiente" and link and target == link[1]:
                counts["ampliaciones_confirmadas"] += 1
                return
            counts[reason] += 1
            if reason in {"nucleo_candidato", "parcela_candidata", "titular_candidato", "consecutivo_confirmado"}:
                return
            reasons.append(reason)
            level = severity(reason)
            severity_counts[level] += 1
            issue = {"ambito": target, "motivo": reason, "nivel": level}
            if diagnostico:
                issue["diagnostico"] = diagnostico
            # Se agrupan las causas por hoja. Las repeticiones comparten el primer origen.
            anchor = other if reason == "posible_repeticion" else None
            group = issue_groups.setdefault((target, reason, diagnostico, anchor),
                                            {**issue, "filas": [], "cantidad": 0})
            if anchor:
                group["comparar_con"] = anchor
            group["cantidad"] += 1
            if not group["filas"] or group["filas"][-1] != number:
                group["filas"].append(number)
            issues.append({**issue, **extra})
            if other:
                related[reason] = other
            if detail:
                detail({"origen": source, **issues[-1], "comparar_con": other})

        row_mapping = mapping
        if str(number) in corrections:
            left, right = corrections[str(number)]
            part, total = mapping.get(left, ""), mapping.get(right, "")
            if part.split(":")[-1] != "monto_90" or total != part.removesuffix("90") + "100":
                raise ValueError("Las columnas no corresponden al mismo convenio")
            row_mapping = {**mapping, left: total, right: part}
        values, pending = read_row(row, row_mapping, report, states, saved, history)
        if row_mapping is not mapping:
            if not (0 < values.get(part, 0) < values.get(total, 0) and values[part] * 10 == values[total] * 9):
                raise ValueError("La inversión confirmada no coincide con los importes")
            report("inversion_confirmada", target=scope(part), columnas=[left, right])
        reference = pending[1] if pending else values.get("consecutivo")
        records = {}
        applied = {}
        if "nucleo" not in values:
            report("sin_nucleo")
        elif project and "proyecto" in grouped and values.get("proyecto") != project:
            report("proyecto_por_revisar")
        else:
            counts["filas_con_nucleo"] += 1
            if values.get("municipio") and values.get("entidad"):
                territories.add((values["entidad"], values["municipio"], values["nucleo"]))
            if project:
                values["proyecto"] = project
            if ("parcela" in grouped or "parcela_ppt" in grouped) and "parcela" not in values:
                report("sin_identificador_parcelario", target="parcela")
            equivalences = comparison.resolve(values, reference, report)
            if trace and pending and "consecutivo" in values:
                history[pending[0]].update(destino="consecutivo", normalizado=reference,
                                          tratamiento="confirmado_por_territorio")
            applied = apply_defaults(values, defaults, grouped, row)
            if "consecutivo_contradictorio" not in reasons:
                parcel_key = comparison.check(values, source, report, row, row_mapping, titles)
            if link and (parcel_key != link[0] or values != link[3]):
                raise ValueError("Cambió la ampliación desde la revisión del lote")
            records = interpret(values, report, comparison.assembly_types)
            for field in ambiguous:
                report("columnas_ambiguas", target=scope(field) or "fila")
            if partial and records:
                report("propuesta_parcial")
            if not comparison.projects:
                report("sin_catalogo")
        proposals.update(records.keys())
        results = evaluate(records, issues)
        if link:
            _, child, parent, _ = link
            if any(results.get(k, {}).get("decision") != "candidata" for k in (child, parent)):
                raise ValueError("El vínculo ya no es válido")
            results[child]["antecedente_confirmado"] = {"origen": source, "convenio": parent}
        comparison.group_review(values, reference, reasons, source, results)
        comparison.reconcile(parcel_key, source, values, results, issues)
        status = decision(records, reasons)
        if results.get("parcela", {}).get("decision") == "referencia":
            status = "referencia"
        decisions[status] += 1
        parcel_state, parcel_origin = comparison.parcel_state(parcel_key, values, reasons, results, source)
        if parcel_state:
            parcel_states[parcel_state] += 1
        per_record.update(r["decision"] for r in results.values())
        if preview:
            item = {"origen": source, "decision": status, "propuestas": records, "motivos": reasons,
                    "comparar_con": related, "parcial": partial,
                    "registros": results, "incidencias": issues,
                    "estado_parcela": parcel_state, "origen_parcela": parcel_origin,
                    "predeterminados_aplicados": applied, "equivalencias_aplicadas": equivalences}
            if trace:
                for letter, entry in history.items():
                    entry["encabezado"] = titles.get(letter)
                item.update(celdas=history, proyecto=values.get("proyecto"))
            preview(item)
    state = "prevalidada"
    if not counts["filas_con_nucleo"]:
        state = "sin_filas_de_nucleo"
    elif not (set(mapping.values()) - {"entidad", "municipio", "nucleo", "proyecto"}):
        state = "solo_identificacion"
    elif ambiguous:
        state = "revisar_perfil"
    return dict(summary, estado=state, territorios_distintos=len(territories), conteos=counts,
                decisiones=decisions, propuestas=proposals, decisiones_registros=per_record,
                niveles=severity_counts, estados_parcela=parcel_states,
                grupos_incidencias=sorted(issue_groups.values(), key=lambda g: -g["cantidad"]))


def inspect_book(path, comparison, project=None, profiles=None, detail=None, preview=None, trace=False):
    profiles = profiles or {}
    if not isinstance(profiles, dict):
        raise ValueError("El perfil debe contener hojas")
    fingerprint = None
    with (closing(load_workbook(path, read_only=True, keep_links=False)) as book,
          closing(load_workbook(path, read_only=True, data_only=True, keep_links=False)) as cached):
        for sheet in book.worksheets:
            config = profiles.get(sheet.title, profiles.get("*", {}))
            if not isinstance(config, dict) or set(config) - {"omitir", "fila", "grupo", "columnas", "alias", "bloques", "predeterminados", "estados_fecha", "inversiones_confirmadas", "sha256"}:
                raise ValueError("Opciones de perfil no reconocidas")
            if config.get("inversiones_confirmadas"):
                if fingerprint is None:
                    if hasattr(path, "getbuffer"):
                        fingerprint = hashlib.sha256(path.getbuffer()).hexdigest()
                    else:
                        with open(path, "rb") as source:
                            fingerprint = hashlib.file_digest(source, "sha256").hexdigest()
                if config is profiles.get("*") or config.get("sha256") != fingerprint:
                    raise ValueError("La confirmación requiere el libro y la hoja exactos")
            for key in ("alias", "columnas"):
                fields = config.get(key, {})
                if not isinstance(fields, dict) or any(f is not None and not valid_column(f) for f in fields.values()):
                    raise ValueError("Asignación no reconocida")
            if config.get("omitir"):
                yield {"hoja": sheet.title, "estado": "omitida_por_perfil"}
            else:
                yield inspect_sheet(path, sheet, cached[sheet.title], config, comparison, project,
                                    detail, preview, trace)


def prepare_expansions(books, comparison, project):
    """Primera lectura sin emitir decisiones parciales ni escribir en la base."""
    for path, profile in books:
        for _ in inspect_book(path, comparison, project, profile):
            pass
    return comparison.expansion_batch()


def file_versions(paths):
    return [(s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns) for s in map(Path.stat, paths)]


def main():
    parser = argparse.ArgumentParser(
        description="Prevalidación XLSX sin escritura. JSON por línea, sin valores de celdas por defecto.",
        epilog='Perfil JSON por hoja o "*", por ejemplo {"*":{"grupo":2,"fila":3,"alias":{"poblado":"nucleo","visita fecha":"visita:fecha_realizada"},'
               '"columnas":{"H":"parcela"},"bloques":{"base":{"I":"fecha_firma"},'
               '"adicional":{"J":"fecha_firma"}},'
               '"predeterminados":{"base:tipo_convenio":"COP original","visita:tipo_actividad":"sensibilizacion"},'
               '"estados_fecha":{"listo para entregar":"por_entregar"}}}. Campos: ' + ", ".join(ALIASES))
    parser.add_argument("archivos", nargs="+", type=Path)
    parser.add_argument("--proyecto", help="Clave de proyecto común al lote")
    parser.add_argument("--perfil", type=Path)
    parser.add_argument("--catalogo", help=(
        "Lista JSON u objeto con referencias y tipos_asamblea (códigos activos), o - para stdin. Por fila: proyecto, entidad, municipio, nucleo, id_nucleo. "
        "Opcionales: consecutivo, parcela con id_parcela, titular con id_persona. El objeto admite equivalencias_confirmadas con proyecto, entidad, municipio, nucleo, id_nucleo y, opcionalmente, consecutivo. "
        "parcelas_completas=true solo para un inventario completo del núcleo y proyecto."))
    parser.add_argument("--confirmar-ampliaciones", action="store_true",
                        help="Confirmar en esta vista las ampliaciones con un único original anterior. "
                             "Las filas con remanentes u otros convenios siguen en revisión.")
    parser.add_argument("--conciliacion", action="store_true",
                        help="Agrupar por territorio y consecutivo. Incluye identificadores y orígenes.")
    parser.add_argument("--detalle", action="store_true", help="Incluir ubicación de las incidencias")
    parser.add_argument("--vista", action="store_true", help="Mostrar propuestas, decisión y motivos por fila")
    parser.add_argument("--trazabilidad", action="store_true",
                        help="Añadir valores originales y normalizados a la vista. Puede contener datos personales.")
    args = parser.parse_args()
    try:
        profile = json.loads(args.perfil.read_text(encoding="utf8")) if args.perfil else {}
        catalog = []
        assembly_types = []
        confirmed = []
        if args.catalogo:
            catalog = json.load(sys.stdin) if args.catalogo == "-" else json.loads(Path(args.catalogo).read_text(encoding="utf8"))
            if isinstance(catalog, dict):
                assembly_types = catalog.get("tipos_asamblea", [])
                confirmed = catalog.get("equivalencias_confirmadas", [])
                catalog = catalog["referencias"]
            if not isinstance(catalog, list) or not catalog:
                parser.error("Se esperaba una lista de referencias no vacía")
        comparison = Comparison(catalog, assembly_types, confirmed)
        project = normalize("proyecto", args.proyecto)
        if args.confirmar_ampliaciones:
            if not catalog:
                parser.error("Se necesita un catálogo para confirmar ampliaciones")
            versions = file_versions(args.archivos)
            if len(set(versions)) != len(args.archivos):
                parser.error("Archivo repetido en el lote")
            books = ((p, profile) for p in args.archivos)
            links = prepare_expansions(books, comparison, project)
            if versions != file_versions(args.archivos):
                parser.error("El lote cambió durante la revisión")
            comparison = Comparison(catalog, assembly_types, confirmed)
            comparison.approved_links = links
    except (BadZipFile, InvalidFileException) as exc:
        parser.error(f"No se pudo revisar el lote ({type(exc).__name__})")
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(f"Revisar el perfil, el proyecto o el catálogo ({type(exc).__name__})")
    def emit(item):
        print(json.dumps(item, ensure_ascii=False, default=str))

    failed = False
    applied = 0
    for path in args.archivos:
        try:
            for result in inspect_book(path, comparison, project, profile,
                                       detail=emit if args.detalle else None,
                                       preview=emit if args.vista or args.trazabilidad else None,
                                       trace=args.trazabilidad):
                applied += result.get("conteos", {}).get("ampliaciones_confirmadas", 0)
                emit({"archivo": str(path), **result})
        except (BadZipFile, InvalidFileException, OSError, ValueError, TypeError) as exc:
            print(f"{path}: {type(exc).__name__}", file=sys.stderr)
            failed = True
    if args.conciliacion and not failed:
        for group in comparison.review.values():
            emit({"conciliacion": group})
    if args.confirmar_ampliaciones and not failed:
        if applied != len(comparison.approved_links) or versions != file_versions(args.archivos):
            parser.error("El lote cambió. Descartar la vista y repetir la revisión")
        for source, (_, child, parent, _) in comparison.approved_links.items():
            emit({"ampliacion_confirmada": {"origen": source, "convenio": child, "antecedente": parent}})
        emit({"total_ampliaciones_confirmadas": applied})
    if not failed and (args.vista or args.trazabilidad or args.detalle):
        for suggestion in comparison.suggestions():
            emit({"antecedente_sugerido": suggestion})
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
