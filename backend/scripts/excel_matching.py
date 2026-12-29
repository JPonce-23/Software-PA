"""Índices efímeros para comparar propuestas, sin seleccionar ganadores."""
from collections import defaultdict
from difflib import SequenceMatcher

from .excel_preview import scope
from .excel_values import label, normalize


LOCATION = ("proyecto", "entidad", "municipio", "nucleo")


class Comparison:
    def __init__(self, catalog=(), assembly_types=(), confirmed=()):
        if not isinstance(assembly_types, (tuple, list)) or any(
            not isinstance(code, str) or not code.strip() for code in assembly_types
        ):
            raise ValueError("Se esperaba una lista de tipos de asamblea activos")
        self.assembly_types = {normalize("tipo_asamblea", code) for code in assembly_types}
        self.originals = defaultdict(set)
        self.pending_links = []
        self.expansions = {}
        self.approved_links = {}
        self.conflicts = set()
        self.accepted_parcels = set()
        self.areas = defaultdict(dict)
        self.aliases = {}
        self.confirmed_refs = {}
        self.review = {}
        self.territories = defaultdict(set)
        self.references = defaultdict(set)
        self.parcels = defaultdict(set)
        self.complete_parcels = set()
        self.people = defaultdict(set)
        self.projects = set()
        self.proposed_parcels = {}
        self.seen = {}
        self.previous = {}
        for row in catalog:
            project = normalize("proyecto", row["proyecto"])
            self.projects.add(project)
            nucleus = row["id_nucleo"]
            territory = tuple(normalize(k, row[k]) for k in ("entidad", "municipio", "nucleo"))
            if all(territory):
                self.territories[project, *territory].add(nucleus)
                self.areas[project, *territory[:2]][nucleus] = territory[2]
            if row.get("consecutivo") is not None:
                self.references[project, normalize("consecutivo", row["consecutivo"])].add(nucleus)
            if row.get("parcelas_completas") is True:
                self.complete_parcels.add((project, nucleus))
            if row.get("parcela"):
                key = project, nucleus, normalize("parcela", row["parcela"])
                self.parcels[key].add(row["id_parcela"])
                if row.get("titular"):
                    self.people[key, normalize("titular", row["titular"])].add(row["id_persona"])

        if not isinstance(confirmed, (list, tuple)):
            raise ValueError("Se esperaba una lista de equivalencias")
        for entry in confirmed:
            location = tuple(normalize(k, entry[k]) for k in LOCATION)
            target = entry["id_nucleo"]
            name = self.areas.get(location[:3], {}).get(target)
            ids = self.territories.get(location)
            if not all(location) or not name or (ids and ids != {target}):
                raise ValueError("Equivalencia territorial incompatible")
            if self.territories.get((*location[:3], name)) != {target}:
                raise ValueError("Destino territorial ambiguo")
            if "consecutivo" in entry:
                number = normalize("consecutivo", entry["consecutivo"])
                if not number or not ids or self.references.get((location[0], number)):
                    raise ValueError("Consecutivo reservado o territorio sin identificar")
                if self.confirmed_refs.setdefault((location[0], number), target) != target:
                    raise ValueError("Consecutivo asignado a dos núcleos")
            elif self.aliases.setdefault(location, name) != name:
                raise ValueError("Equivalencias contradictorias")

    def group_review(self, values, number, reasons, source, results):
        # Una fila aporta una sola causa territorial prioritaria, aunque incluya varios eventos.
        reason = next((k for k in ("consecutivo_contradictorio", "nucleo_sin_coincidencia",
                                  "nucleo_ambiguo", "consecutivo_por_verificar") if k in reasons), None)
        if not reason:
            return
        location = tuple(values.get(k) for k in LOCATION)
        if reason.startswith("nucleo_"):
            number = None
        key = (location, number, reason)
        if key not in self.review:
            group = dict(zip(LOCATION, location))
            group.update(motivo=reason, origenes=[], propuestas=0)
            if number:
                group["consecutivo"] = number
                group["ids_territorio"] = sorted(self.territories.get(location, ()), key=str)
                group["ids_consecutivo"] = sorted(self.reference_ids(location[0], number), key=str)
            elif reason == "nucleo_sin_coincidencia":
                # La similitud solo ordena opciones del mismo proyecto y municipio.
                scores = [(SequenceMatcher(None, location[-1], name).ratio(), nid, name)
                          for nid, name in self.areas.get(location[:3], {}).items()]
                group["sugerencias"] = [
                    {"id_nucleo": nid, "nombre": name, "similitud": round(score, 3)}
                    for score, nid, name in sorted(scores, key=lambda x: (-x[0], x[2]))[:3] if score >= 0.8]
            self.review[key] = group
        self.review[key]["origenes"].append(source)
        self.review[key]["propuestas"] += len(results)

    def reference_ids(self, project, number):
        key = project, number
        if key in self.confirmed_refs:
            return {self.confirmed_refs[key]}
        return self.references.get(key, set())

    def resolve(self, values, number, report):
        """Solo las equivalencias confirmadas pueden cambiar una identificación."""
        applied = {}
        location = tuple(values.get(k) for k in LOCATION)
        if location in self.aliases:
            values["nucleo"] = applied["nucleo"] = self.aliases[location]
            location = (*location[:3], values["nucleo"])
        if not number or not self.projects:
            return applied
        ids = self.territories.get(location, set())
        refs = self.reference_ids(location[0], number)
        if len(ids) == 1 and ids == refs:
            values["consecutivo"] = number
            if (location[0], number) in self.confirmed_refs:
                applied["consecutivo"] = number
            report("consecutivo_confirmado")
        elif ids and refs and ids.isdisjoint(refs):
            report("consecutivo_contradictorio")
        else:
            report("consecutivo_por_verificar")
        return applied

    def check(self, values, source, report, row, mapping, titles):
        project = values.get("proyecto")
        if not project:
            report("proyecto_sin_definir")
            return
        territory = tuple(values.get(k) for k in ("entidad", "municipio", "nucleo"))
        if not all(territory):
            report("territorio_incompleto")
            return
        location = project, *territory
        parcel = values.get("parcela")
        parcel_key = None
        if self.projects:
            if project not in self.projects:
                report("proyecto_sin_referencia")
                return
            ids = self.territories.get(location, set())
            if len(ids) != 1:
                report("nucleo_ambiguo" if ids else "nucleo_sin_coincidencia")
            else:
                report("nucleo_candidato")
                if parcel:
                    key = project, next(iter(ids)), parcel
                    parcel_key = key
                    found = self.parcels.get(key, set())
                    if len(found) == 1:
                        report("parcela_candidata")
                        if values.get("titular"):
                            candidates = self.people.get((key, values["titular"]), set())
                            report("titular_candidato" if len(candidates) == 1 else "titular_por_revisar", target="parcela")
                    elif found:
                        report("parcela_ambigua", target="parcela")
                    elif key[:2] not in self.complete_parcels:
                        report("parcela_sin_coincidencia", target="parcela")
        # Un núcleo repetido puede encabezar muchos eventos independientes.
        if not parcel and not any(k.split(":")[-1].startswith(("fecha_", "monto_", "superficie_")) for k in values):
            return
        # Coincidencias de campos conocidos no prueban que se trate del mismo hecho.
        signature = tuple(sorted(values.items()))
        # Se comparan también columnas sin asignar, sin publicar los valores.
        cells = {c.column_letter: (c.data_type, type(c.value), c.value)
                 for c in row if c.value is not None}
        if signature in self.seen:
            origin, original, old_mapping, old_titles = self.seen[signature]
            changes = sorted(k for k in original.keys() | cells.keys() if original.get(k) != cells.get(k))
            mapped = [k for k in changes if k in mapping or k in old_mapping]
            layout_changed = any(mapping.get(k) != old_mapping.get(k) or
                                 label(titles.get(k)) != label(old_titles.get(k))
                                 for k in cells.keys() | original.keys())
            report("posible_repeticion", origin, origen_anterior=origin, columnas_distintas=changes,
                   columnas_asignadas_distintas=mapped, encabezados_distintos=layout_changed,
                   diagnostico="con_diferencias" if changes else "valores_coincidentes")
        else:
            self.seen[signature] = source, cells, mapping, titles
        if not parcel:
            return
        key = (*location, parcel)
        previous = self.previous.setdefault(key, {})
        for field in values:
            if field.split(":")[-1] not in ("titular", "certificado", "folio", "fecha_firma", "monto_100", "superficie_ha"):
                continue
            value, origin = previous.setdefault(field, (values[field], source))
            if values[field] != value:
                report("diferencia_" + field, origin, target=scope(field))
        return parcel_key

    def reconcile(self, key, source, values, results, issues):
        if not key:
            return
        if any(i["motivo"].startswith(("diferencia_", "contradiccion_")) for i in issues):
            self.conflicts.add(key)
        parcel = results.get("parcela")
        if parcel and parcel["decision"] == "candidata":
            self.accepted_parcels.add(source)
        # La coincidencia de un evento no basta para fusionar dos hechos.
        if set(results) == {"parcela"} and key not in self.conflicts:
            blockers = [i for i in issues if i["nivel"] != "advertencia"]
            if len(blockers) == 1 and blockers[0]["motivo"] == "posible_repeticion":
                match = blockers[0]
                if (not match["columnas_distintas"] and not match["encabezados_distintos"]
                        and match["origen_anterior"] in self.accepted_parcels):
                    parcel.update(decision="referencia", referencia=match["origen_anterior"])

        parents, children = [], []
        for target, result in results.items():
            prefix, sep, kind = target.rpartition(":")
            if kind != "convenio":
                continue
            base = prefix + sep
            date = values.get(base + "fecha_firma")
            if label(values.get(base + "tipo_convenio")) == "cop original":
                self.originals[key].add(tuple(values.get(base + name) for name in
                                              ("fecha_firma", "monto_90", "monto_100", "monto_bdt")))
                if date and result["decision"] == "candidata":
                    parents.append((target, date))
            elif date and {i["motivo"] for i in result["incidencias"]
                           if i["nivel"] != "advertencia"} == {"antecedente_pendiente"}:
                children.append((target, date))
        if len(parents) == 1:
            parent, signed = parents[0]
            # Un tercer convenio, incluso con una fecha inválida, exige revisión conjunta.
            contracts = {k for k in results if k.split(":")[-1] == "convenio"}
            contracts.update(i["ambito"] for i in issues if i["ambito"].split(":")[-1] == "convenio")
            for child, date in children:
                if signed < date:
                    self.pending_links.append((key, source, child, parent))
                    prefix, sep, _ = child.rpartition(":")
                    kind = label(values.get(prefix + sep + "tipo_convenio"))
                    if kind == "ampliacion" and contracts == {parent, child}:
                        self.expansions[source] = (key, child, parent, values.copy())

    def expansion_batch(self):
        """Solo después de revisar todas las hojas y los conflictos entre libros."""
        return {source: link for source, link in self.expansions.items()
                if link[0] not in self.conflicts and len(self.originals[link[0]]) == 1}

    def suggestions(self):
        """Consultar al terminar el lote para excluir conflictos posteriores."""
        for key, source, child, parent in self.pending_links:
            if key not in self.conflicts and len(self.originals[key]) == 1:
                yield {"origen": source, "convenio": child, "antecedente": parent}

    def parcel_state(self, key, values, reasons, results, source):
        if "parcela" not in results and not {"sin_identificador_parcelario", "contradiccion_parcela"}.intersection(reasons):
            return None, None
        conflicts = {"contradiccion_parcela", "parcela_ambigua", "consecutivo_contradictorio"}
        if conflicts.intersection(reasons) or any(
            i["ambito"] == "parcela" and i["motivo"].startswith(("contradiccion_", "diferencia_"))
            for i in results.get("parcela", {}).get("incidencias", [])
        ):
            return "contradictoria", self.proposed_parcels.get(key)
        if "parcela" not in values:
            return "incompleta", None
        if key in self.parcels:
            return "existente", None
        if key in self.proposed_parcels:
            return "referencia_propuesta", self.proposed_parcels[key]
        if key and key[:2] in self.complete_parcels and results["parcela"]["decision"] == "candidata":
            self.proposed_parcels[key] = source
            return "nueva_propuesta", source
        return "por_verificar", None
