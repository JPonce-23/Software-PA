"""Pruebas sin conexión. Ejecutar desde backend con python -m unittest scripts.test_excel_preflight."""
import unittest
from datetime import date
from decimal import Decimal
from io import BytesIO

from openpyxl import Workbook

from .excel_matching import Comparison
from .excel_preflight import inspect_book, prepare_expansions
from .excel_values import normalize


class PreflightTests(unittest.TestCase):
    def book(self, rows, *, offset=0, title="Datos", merge=None):
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = title
        for i in range(offset):
            sheet.append([f"Descripción {i}"])
        for row in rows:
            sheet.append(row)
        if merge:
            sheet.merge_cells(merge)
        stream = BytesIO()
        workbook.save(stream)
        self.addCleanup(stream.close)
        return stream

    def read(self, stream, **kwargs):
        initial = stream.getvalue()
        result, = inspect_book(stream, kwargs.pop("comparison", Comparison()), **kwargs)
        self.assertEqual(initial, stream.getvalue())
        return result

    def test_variable_headers_and_unknown_columns(self):
        result = self.read(self.book([
            ["Propietario", "Municipio", "Ejido", "Entidad", "Parcela afectada"],
            ["Persona", "M", "N", "E", "012"],
        ], offset=9, title="Lista nueva", merge="A1:E1"), project="p")
        self.assertEqual(result["fila"], 10)
        self.assertEqual(result["sin_asignar"], ["A"])
        self.assertEqual(result["columnas"]["E"], "parcela")

    def test_custom_group_and_alias(self):
        stream = self.book([
            [None, "Predio", None, "Contacto"],
            ["Poblado", "Número", "Otra", "Número"],
            ["N", "P-1", "Texto", "000"],
        ], offset=35, merge="B36:C36")
        config = {"grupo": 36, "fila": 37, "alias": {"poblado": "nucleo", "predio número": "parcela"}}
        result = self.read(stream, profiles={"*": config})
        self.assertEqual(result["columnas"], {"A": "nucleo", "B": "parcela"})
        self.assertEqual(result["conteos"]["proyecto_sin_definir"], 1)

    def test_ambiguous_headers_need_profile(self):
        stream = self.book([["Núcleo", "Parcela", "Parcela"], ["N", "1", "2"]])
        config = {"columnas": {"B": "parcela"}}
        self.assertEqual(self.read(stream)["estado"], "revisar_perfil")
        self.assertEqual(self.read(stream, profiles={"*": config})["sin_asignar"], ["C"])

    def test_empty_and_aggregate_sheets(self):
        for data in ([], [["Proyecto", "Total de núcleos"], ["P", 120]]):
            self.assertEqual(self.read(self.book(data))["estado"], "sin_encabezado_operativo")

    def test_values(self):
        for key, raw, expected in [
            ("superficie_ha", "01-25-30.50", Decimal("1.25305")),
            ("superficie_m2", 12530.5, Decimal("1.25305")),
            ("monto_90", "$1,234.50", Decimal("1234.5")),
            ("monto_100", "1.234,50", Decimal("1234.5")),
            ("superficie_ha", 0, 0), ("monto_90", None, None),
            ("parcela", " P.-666 ", "p-666"), ("parcela", "016", "016"),
            ("parcela", "P/666", "p/666"), ("fecha_firma", "02/03/2026", "2026-03-02"),
            ("fecha_realizada", date(2026, 3, 2), "2026-03-02"),
        ]:
            with self.subTest(raw=raw):
                self.assertEqual(normalize(key, raw), expected)
        self.assertEqual(normalize("parcela", 12, "0000"), "0012")
        self.assertEqual(normalize("certificado", 123.0), "123")

    def test_conflicting_consecutivo_does_not_link(self):
        catalog = dict(proyecto="p", id_nucleo=1, nucleo="N", municipio="M", entidad="E", consecutivo="11")
        comparison = Comparison([catalog, dict(catalog, id_nucleo=2, nucleo="Otro", consecutivo="12")])
        result = self.read(self.book([["Entidad", "Municipio", "Ejido", "Consecutivo"],
                                     ["E", "M", "N", "12"]]), comparison=comparison, project="p")
        self.assertEqual(result["conteos"]["consecutivo_contradictorio"], 1)
        self.assertNotIn("nucleo_candidato", result["conteos"])

    def test_unknown_and_ambiguous(self):
        for field, raw, reason in [
            ("fecha_firma", "31/02/2026", "fecha_invalida"),
            ("fecha_realizada", "01/01/2025 03/01/2025", "varias_fechas"),
            ("monto_90", "1,234", "numero_ambiguo"), ("monto_90", 1.234, "precision_excesiva"),
            ("superficie_ha", "2-5-6..2", "numero_ambiguo"),
            ("superficie_ha", "SIN DATO", "sin_dato"), ("monto_bdt", "NO APLICA", "no_aplica"),
            ("consecutivo", 123.0, "identificador_numerico_ambiguo"),
            ("consecutivo", 123.2, "identificador_numerico_ambiguo"),
        ]:
            with self.assertRaisesRegex(ValueError, reason):
                normalize(field, raw)

    def test_formula_and_conflicting_parcel(self):
        result = self.read(self.book([
            ["Núcleo", "No parcela", "No parcela PPT", "Monto 90%", "Monto 100%"],
            ["N", "P-1", "P-2", "=1+1", "#VALUE!"],
        ]))
        for issue in ["contradiccion_parcela", "formula:D", "error_excel:E"]:
            self.assertEqual(result["conteos"][issue], 1)

    def test_scoped_matches_and_conflicts(self):
        catalog = dict(proyecto="p", id_nucleo=1, nucleo="N", municipio="M", entidad="E",
                       parcela="P-5", id_parcela=1, titular="T", id_persona=1)
        comparison = Comparison([catalog, dict(catalog, proyecto="q", id_nucleo=2)])
        header = ["Entidad", "Municipio", "Ejido", "No parcela PPT", "Titular", "Proyecto"]
        row = ["E", "M", "N", "P.-5", "T", "P"]
        first = self.read(self.book([header, row]), comparison=comparison)
        for key in ["nucleo_candidato", "parcela_candidata", "titular_candidato"]:
            self.assertEqual(first["conteos"][key], 1)
        second = self.read(self.book([header, row, row[:4]+["Otra", "P"], row[:4]+["Otra", "Q"]]),
                           comparison=comparison)
        self.assertEqual(second["conteos"]["posible_repeticion"], 1)
        self.assertEqual(second["conteos"]["diferencia_titular"], 1)
        self.assertEqual(second["conteos"]["titular_por_revisar"], 2)

    def test_ambiguous_nucleus_never_selects_parcel(self):
        catalog = dict(proyecto="p", id_nucleo=1, nucleo="N", municipio="M", entidad="E")
        result = self.read(self.book([["Entidad", "Municipio", "Ejido", "Parcela"],
                                     ["E", "M", "N", "12"]]),
                           comparison=Comparison([catalog, dict(catalog, id_nucleo=2)]), project="p")
        self.assertEqual(result["conteos"]["nucleo_ambiguo"], 1)
        self.assertNotIn("parcela_candidata", result["conteos"])


    def preview(self, fields, data, *, trace=False, **kwargs):
        rows = []
        reference = dict(proyecto="p", id_nucleo=1, nucleo="N", municipio="M", entidad="E")
        stream = self.book([["Entidad", "Municipio", "Ejido", *fields],
                            *[["E", "M", "N", *r] for r in data]], title="Formato alterno")
        summary = self.read(stream, comparison=Comparison([reference]), project="p",
                            preview=rows.append, trace=trace, **kwargs)
        self.assertEqual(sum(summary["decisiones"].values()), len(data))
        return rows

    def test_multiple_events_without_inventing_payment(self):
        row, = self.preview(
            ["Tipo actividad", "Fecha programada", "Fecha realizada", "Tipo convenio",
             "Firma COP", "Monto 90%", "Monto 100%", "Estatus indemnización"],
            [["Caminamiento", "05/04/2026", "04/04/2026", "COP original",
              "06/04/2026", 90, 100, "Pagado"]])
        self.assertEqual(row["decision"], "candidata")
        self.assertEqual(set(row["propuestas"]), {"actividad", "convenio", "indemnizacion"})
        self.assertNotIn("celdas", row)
        self.assertNotIn("Pagado", str(row))

    def test_convenio_relationships_and_amounts(self):
        rows = self.preview(["Tipo de convenio", "Convenio antecedente", "Monto 90%", "Monto 100%"],
                            [["Modificatorio", None, 90, 100], ["COP original", "C1", 110, 100],
                             ["Ampliación", "C1", 50, 100]])
        self.assertIn("antecedente_pendiente", rows[0]["motivos"])
        self.assertIn("original_con_antecedente", rows[1]["motivos"])
        self.assertIn("monto_90_supera_100", rows[1]["motivos"])
        self.assertEqual(rows[1]["decision"], "error")
        self.assertIn("antecedente_por_verificar", rows[2]["motivos"])

    def test_dates_and_payment(self):
        rows = self.preview(["Fecha de pago", "Importe pagado", "Beneficiario del pago",
                             "Referencia indemnización"],
                            [["03/02/2025", 0, "A", "Ref"], [None, 15, None, None],
                             ["02/03/2024", 15, "A", "Ref"]])
        self.assertIn("pago_sin_importe_positivo", rows[0]["motivos"])
        self.assertIn("pago_incompleto", rows[1]["motivos"])
        self.assertIn("indemnizacion_por_vincular", rows[1]["motivos"])
        self.assertEqual(rows[2]["decision"], "candidata")

    def test_inverted_dates_and_untyped_ran(self):
        row, = self.preview(["Inicio vigencia ORV", "Fin vigencia ORV",
                             "Fecha de ingreso al RAN", "Fecha de inscripción RAN"],
                            [["2026-02-02", "2026-01-01", "2026-05-10", "2026-02-10"]])
        self.assertTrue({"vigencia_orv_invertida", "objetivo_ran_por_aclarar",
                         "revisar_secuencia_ran"}.issubset(row["motivos"]))

    def test_date_text_does_not_invent_an_event(self):
        rows = self.preview(["Fecha firma"], [["En trámite"], ["31/02/2026"], ["01/01/2025 02/01/2025"], [12]])
        self.assertEqual([r["decision"] for r in rows], ["revisar", "error", "revisar", "revisar"])
        self.assertTrue(all(not r["propuestas"] for r in rows))

    def test_cell_lineage_and_units(self):
        row, = self.preview(["Área medida", "Superficie ha", "Tipo afectación", "Comentario"],
                            [[12530.5, "01-25-30.50", "Colectivo", "texto libre"]], trace=True,
                            profiles={"*": {"alias": {"área medida": "superficie_m2"}}})
        self.assertEqual(row["origen"][1:], ("Formato alterno", 2))
        self.assertEqual(row["celdas"]["D"]["encabezado"], "Área medida")
        self.assertEqual(row["celdas"]["D"]["normalizado"], Decimal("1.25305"))
        self.assertEqual(row["celdas"]["E"]["original"], "01-25-30.50")
        self.assertEqual(row["celdas"]["G"]["tratamiento"], "sin_asignar")
        self.assertEqual(row["propuestas"]["afectacion"], ["tipo_afectacion", "superficie_ha"])
        self.assertTrue(row["parcial"])
        self.assertEqual(row["decision"], "revisar")

    def test_conflicting_units_and_formulas_not_imported(self):
        row, = self.preview(["Superficie m2", "Superficie ha", "Monto 100%"],
                            [[100, 1, "=2+2"]], trace=True)
        self.assertEqual(row["celdas"]["D"]["tratamiento"], "contradiccion")
        self.assertEqual(row["celdas"]["E"]["tratamiento"], "contradiccion")
        self.assertEqual(row["celdas"]["F"]["tratamiento"], "formula_excluida")
        self.assertFalse(row["propuestas"])

    def test_repeated_row_points_to_first_source(self):
        first, second = self.preview(["Fecha padrón"], [["2026-01-01"], ["2026-01-01"]])
        self.assertEqual(second["comparar_con"]["posible_repeticion"], first["origen"])
        self.assertEqual(second["decision"], "revisar")

    def test_partial_data_is_not_ready_and_status_is_not_payment(self):
        row, = self.preview(["Estado de indemnización", "Campo nuevo"], [["Pendiente", "A"]])
        self.assertEqual(row["decision"], "revisar")
        self.assertEqual(list(row["propuestas"]), ["indemnizacion"])
        self.assertNotIn("celdas", row)

    def test_no_catalog_no_approval(self):
        rows = []
        result = self.read(self.book([["Entidad", "Municipio", "Ejido", "Fecha padrón"],
                                     ["E", "M", "N", "2026-01-01"]]), project="p", preview=rows.append)
        self.assertEqual(result["decisiones"], {"revisar": 1})
        self.assertIn("sin_catalogo", rows[0]["motivos"])

    def test_separate_contract_blocks_and_activity(self):
        blocks = {"uno": {"D": "tipo_convenio", "E": "monto_90", "F": "monto_100"},
                  "dos": {"G": "tipo_convenio", "H": "monto_90", "I": "monto_100"}}
        row, = self.preview(["Tipo", "Parte", "Total"] * 2 + ["Tipo actividad", "Fecha realizada"],
                            [["COP original", 90, 100, "COP original", 60, 50,
                              "Caminamiento", "2026-01-10"]], profiles={"*": {"bloques": blocks}}, trace=True)
        self.assertEqual(row["decision"], "error")
        self.assertEqual({k: v["decision"] for k, v in row["registros"].items()},
                         {"uno:convenio": "candidata", "dos:convenio": "error", "actividad": "candidata"})
        self.assertEqual(row["celdas"]["E"]["destino"], "uno:monto_90")
        self.assertEqual(row["incidencias"], [{"ambito": "dos:convenio", "nivel": "bloqueo",
                                               "motivo": "monto_90_supera_100"}])

    def test_activity_dates_do_not_cross_blocks(self):
        blocks = {"a": {"D": "fecha_realizada", "F": "tipo_actividad"},
                  "b": {"E": "fecha_realizada", "G": "tipo_actividad"}}
        data = ["31/02/2026", "01/03/2026", "Caminamiento", "Sensibilización"]
        first, second = self.preview(["Fecha", "Fecha", "Evento", "Evento"], [data, data],
                                     profiles={"*": {"bloques": blocks}})
        self.assertEqual(first["registros"]["a:actividad"]["decision"], "error")
        self.assertEqual(first["registros"]["b:actividad"]["decision"], "candidata")
        self.assertEqual(second["registros"]["b:actividad"]["decision"], "revisar")
        self.assertIn("posible_repeticion", second["motivos"])

    def test_warning_preserves_candidate(self):
        row, = self.preview(["Fecha padrón", "Nota libre"], [["01/01/2026", "extra"]])
        item = row["registros"]["padron"]
        self.assertEqual(item["decision"], "candidata")
        self.assertEqual(item["incidencias"][0]["nivel"], "advertencia")
        self.assertEqual(row["decision"], "revisar")

    def test_parcel_review_only_for_dependent_records(self):
        row, = self.preview(["Parcela", "Tipo convenio", "Fecha padrón"],
                            [["P-004", "COP original", "2026-01-01"]])
        self.assertEqual(row["registros"]["convenio"]["decision"], "revisar")
        self.assertEqual(row["registros"]["padron"]["decision"], "candidata")

    def test_territory_issue_is_shared(self):
        rows = []
        ref = dict(proyecto="p", id_nucleo=1, nucleo="Otro", municipio="M", entidad="E")
        self.read(self.book([["Entidad", "Municipio", "Ejido", "Fecha padrón", "Tipo convenio"],
                             ["E", "M", "N", "2026-01-01", "COP original"]]), project="p",
                  comparison=Comparison([ref]), preview=rows.append)
        self.assertEqual(len(rows[0]["registros"]), 2)
        for item in rows[0]["registros"].values():
            self.assertEqual(item["decision"], "revisar")
            self.assertEqual(item["incidencias"][0]["ambito"], "fila")

    def test_invalid_block_profiles(self):
        for blocks in ({"a": {"D": "fecha_pago"}, "b": {"D": "fecha_firma"}},
                       {"a": {"D": "nucleo"}}, {"a": {"D": "desconocido"}}):
            with self.assertRaises(ValueError):
                self.preview(["Fecha"], [["2026-01-01"]], profiles={"*": {"bloques": blocks}})

    def test_number_requires_unique_territorial_confirmation(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1,
                   consecutivo="12", parcelas_completas=True)
        other = dict(ref, id_nucleo=2, nucleo="Otro", consecutivo="13")
        rows = []
        data = [["Entidad", "Municipio", "Ejido", "Consecutivo", "Parcela"]]
        data.extend(["E", "M", "N", n, f"P-{i}"] for i, n in enumerate([12, 13, 14, 12.5, 10**15]))
        summary = self.read(self.book(data), comparison=Comparison([ref, other]), project="p",
                            trace=True, preview=rows.append)
        self.assertEqual(summary["conteos"]["consecutivo_confirmado"], 1)
        self.assertEqual(rows[0]["celdas"]["D"]["normalizado"], "12")
        self.assertEqual(rows[1]["decision"], "error")
        self.assertIn("consecutivo_contradictorio", rows[1]["motivos"])
        self.assertEqual([r["estado_parcela"] for r in rows[2:]], ["por_verificar"] * 3)
        for refs in ([ref, dict(other, consecutivo="12")], [dict(ref, consecutivo="012")]):
            result = self.read(self.book(data[:2]), comparison=Comparison(refs), project="p")
            self.assertEqual(result["conteos"]["consecutivo_por_verificar"], 1)

    def test_new_parcel_requires_complete_inventory_and_reuses_origin(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1,
                   parcelas_completas=True)
        rows = []
        data = [["Entidad", "Municipio", "Ejido", "Parcela", "Titular", "Firma COP"],
                ["E", "M", "N", "P.-8", "A", "2026-01-01"],
                ["E", "M", "N", "P-8", "A", "2026-02-01"],
                ["E", "M", "N", "P-8", "B", "2026-03-01"],
                ["E", "M", "N", None, "A", None],
                ["E", "M", "N", "P-9", None, None]]
        comparison = Comparison([dict(ref, parcela="P-9", id_parcela=3)])
        self.read(self.book(data), comparison=comparison, project="p", preview=rows.append)
        self.assertEqual([r["estado_parcela"] for r in rows],
                         ["nueva_propuesta", "referencia_propuesta", "contradictoria", "incompleta", "existente"])
        self.assertEqual(rows[1]["origen_parcela"], rows[0]["origen"])
        self.assertEqual(rows[2]["registros"]["parcela"]["decision"], "revisar")
        self.assertEqual(len(comparison.proposed_parcels), 1)
        partial, = self.preview(["Parcela"], [["P-8"]])
        self.assertEqual(partial["estado_parcela"], "por_verificar")

    def test_defaults_are_scoped_and_never_create_events(self):
        config = {"bloques": {"a": {"D": "fecha_firma", "E": "tipo_convenio"},
                              "b": {"F": "fecha_ingreso_ran"}},
                  "predeterminados": {"a:tipo_convenio": "COP original", "b:objetivo_ran": "asamblea",
                                       "tipo_afectacion": "colectivo"}}
        date = "2026-01-10"
        first, second, third = self.preview(["D", "E", "F", "Superficie ha"],
            [[date, None, None, 2], [date, "Modificatorio", date, None], [date, "=1", None, None]],
            profiles={"*": config})
        self.assertEqual(first["predeterminados_aplicados"],
                         {"a:tipo_convenio": "cop original", "tipo_afectacion": "colectivo"})
        self.assertEqual(first["decision"], "candidata")
        self.assertNotIn("b:tramite_ran", first["propuestas"])
        self.assertEqual(second["predeterminados_aplicados"], {"b:objetivo_ran": "asamblea"})
        self.assertIn("antecedente_pendiente", second["motivos"])
        self.assertEqual(third["predeterminados_aplicados"], {})
        self.assertIn("tipo_convenio_por_aclarar", third["motivos"])

    def test_invalid_classifications_are_rejected(self):
        for key, value in [("tipo_convenio", "Otro"), ("monto_100", "200"),
                           ("otro:tipo_convenio", "COP original"), ("objetivo_ran", "orv")]:
            with self.assertRaises(ValueError):
                self.preview(["Firma COP"], [["2026-01-01"]],
                             profiles={"*": {"predeterminados": {key: value}}})

    def test_delivery_status_is_not_a_date(self):
        config = {"*": {"estados_fecha": {"En ventanilla": "en_ventanilla"}}}
        first, second, third, fourth = self.preview(
            ["Fecha de ingreso al RAN", "Fecha de inscripción RAN", "Objetivo RAN"],
            [["2026-01-02", " PARA ENTREGAR ", "Convenio"], [None, "Entregado", None],
             [None, "EN VENTANILLA", None], [None, "entregado 2026", None]],
            profiles=config, trace=True)
        self.assertEqual(first["propuestas"]["tramite_ran"], ["fecha_ingreso_ran", "objetivo_ran"])
        self.assertEqual(first["registros"]["tramite_ran"]["decision"], "candidata")
        self.assertEqual(first["celdas"]["E"]["estado"], "por_entregar")
        self.assertNotIn("normalizado", first["celdas"]["E"])
        self.assertEqual(second["celdas"]["E"]["original"], "Entregado")
        self.assertFalse(second["propuestas"])
        self.assertEqual(third["incidencias"][0]["diagnostico"], "en_ventanilla")
        self.assertNotIn("estado_en_fecha:E", fourth["motivos"])

    def test_duplicates_include_unassigned_cells_without_disclosing_values(self):
        first, same, changed = self.preview(["Fecha padrón", "Observación", "Otro"],
            [["2026-05-06", "nota privada", None], ["2026-05-06", "nota privada", None],
             ["2026-05-06", None, "nueva nota"]])
        for item, columns in [(same, []), (changed, ["E", "F"])]:
            issue = next(x for x in item["incidencias"] if x["motivo"] == "posible_repeticion")
            self.assertEqual(issue["columnas_distintas"], columns)
            self.assertEqual(item["comparar_con"]["posible_repeticion"], first["origen"])
            self.assertEqual(item["registros"]["padron"]["decision"], "revisar")
            self.assertNotIn("nota", str(item))

    def test_amount_diagnostics_never_swap_or_round(self):
        rows = self.preview(["Tipo convenio", "Monto 90%", "Monto 100%"],
            [["COP original", a, b] for a, b in [(100, 90), (90, 10), (95, 80),
                                                   (0.9999999999999999, 1), (1.239, 2)]], trace=True)
        self.assertEqual([r["incidencias"][0].get("diagnostico") for r in rows],
                         ["posible_inversion_90_100", "posible_desglose_90_10", None,
                          "posible_ruido_decimal", "decimales_adicionales"])
        self.assertEqual([r["decision"] for r in rows], ["error"]*3 + ["revisar"]*2)
        self.assertEqual(rows[0]["celdas"]["E"]["normalizado"], Decimal(100))
        self.assertNotIn("normalizado", rows[-1]["celdas"]["E"])

    def test_group_counts_use_sheet_rows_and_keep_blocks_separate(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1, consecutivo="77")
        data = [["Entidad", "Municipio", "Ejido", "Consecutivo", "Inicio", "Fin"],
                ["E", "M", "N", 77, "Entregado", "Entregado"],
                ["E", "M", "N", 77, "Entregado", None]]
        profile = {"*": {"bloques": {"uno": {"E": "fecha_firma"}, "dos": {"F": "fecha_firma"}}}}
        result = self.read(self.book(data, offset=4), comparison=Comparison([ref]), project="p", profiles=profile)
        groups = result["grupos_incidencias"]
        self.assertEqual([(g["ambito"], g["filas"]) for g in groups],
                         [("uno:convenio", [6, 7]), ("dos:convenio", [6])])
        self.assertEqual(sum(g["cantidad"] for g in groups), sum(result["niveles"].values()))

    def test_group_aliases_survive_column_reordering(self):
        profile = {"*": {"grupo": 1, "fila": 2, "alias": {
            "Difusión día": "a:fecha_realizada", "Recorrido día": "b:fecha_realizada"},
            "predeterminados": {"a:tipo_actividad": "sensibilización", "b:tipo_actividad": "caminamiento"}}}
        for groups in (["Difusión", "Recorrido"], ["Recorrido", "Difusión"]):
            stream = self.book([[None, None, None, *groups],
                                ["Entidad", "Municipio", "Ejido", "Día", "Día"],
                                ["E", "M", "N", "2026-03-01", None]])
            rows = []
            self.read(stream, profiles=profile, preview=rows.append)
            expected = "a" if groups[0] == "Difusión" else "b"
            self.assertEqual(list(rows[0]["propuestas"]), [expected + ":actividad"])
            self.assertEqual(list(rows[0]["predeterminados_aplicados"]), [expected + ":tipo_actividad"])

    def test_assembly_catalog_and_explicit_type(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1)
        config = {"*": {"predeterminados": {"tipo_asamblea": "Anuencia"}}}
        data = [["Entidad", "Municipio", "Ejido", "Asamblea realizada fecha", "Tipo de asamblea"],
                ["E", "M", "N", "2026-01-01", None], ["E", "M", "N", "2026-01-02", "Desconocida"],
                ["E", "M", "N", "2026-01-03", "Otra"]]
        rows = []
        self.read(self.book(data), comparison=Comparison([ref], ["anuencia", "otra"]),
                  project="p", profiles=config, preview=rows.append)
        self.assertEqual([r["decision"] for r in rows], ["candidata", "revisar", "candidata"])
        self.assertEqual(rows[2]["predeterminados_aplicados"], {})
        with self.assertRaises(ValueError):
            self.read(self.book(data), comparison=Comparison([ref], ["otra"]), profiles=config)

    def test_exact_parcel_references_do_not_hide_changes(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1, parcelas_completas=True)
        data = [["Entidad", "Municipio", "Ejido", "Parcela", "Detalle"]]
        data.extend(["E", "M", "N", parcel, note] for parcel, note in
                    [("P-1", "A"), ("P-1", "A"), ("P-1", "B"), ("P.-1", "A")])
        rows = []
        self.read(self.book(data), comparison=Comparison([ref]), project="p", preview=rows.append)
        self.assertEqual(rows[1]["registros"]["parcela"]["referencia"], rows[0]["origen"])
        self.assertEqual(rows[1]["decision"], "referencia")
        for r, mapped in zip(rows[2:], [[], ["D"]]):
            self.assertEqual(r["registros"]["parcela"]["decision"], "revisar")
            self.assertEqual(r["incidencias"][0]["columnas_asignadas_distintas"], mapped)

    def test_parent_suggestions_wait_for_later_conflicts(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1, parcelas_completas=True)
        comp = Comparison([ref])
        config = {"*": {"bloques": {"base": {"F": "fecha_firma"}, "extra": {"G": "fecha_firma"}},
                        "predeterminados": {"base:tipo_convenio": "cop original",
                                            "extra:tipo_convenio": "ampliación"}}}
        header = ["Entidad", "Municipio", "Ejido", "Parcela", "Titular", "Firma", "Firma"]
        data = [["E", "M", "N", str(i), "A", "2026-01-02", day] for i, day in
                enumerate(["2026-02-01", "2026-01-01", "2026-01-02", None], 1)]
        self.read(self.book([header, *data]), comparison=comp, project="p", profiles=config)
        link, = comp.suggestions()
        self.assertEqual((link["convenio"], link["antecedente"]), ("extra:convenio", "base:convenio"))
        self.read(self.book([header, ["E", "M", "N", "1", "B", None, None]], title="Otra"),
                  comparison=comp, project="p", profiles=config)
        self.assertFalse(list(comp.suggestions()))

    def test_reference_groups_and_confirmations_are_scoped(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1, consecutivo="12")
        other = dict(ref, nucleo="Otro", id_nucleo=2, consecutivo="13")
        data = [["Entidad", "Municipio", "Ejido", "Consecutivo", "Fecha padrón"],
                ["E", "M", "N", 14, "2026-01-02"], ["E", "M", "N", "14", "2026-01-03"],
                ["E", "M", "N", 13, "2026-01-04"]]
        comp = Comparison([ref, other])
        self.read(self.book(data), comparison=comp, project="p")
        self.assertEqual([g["propuestas"] for g in comp.review.values()], [2, 1])
        self.assertEqual([len(g["origenes"]) for g in comp.review.values()], [2, 1])
        approved = dict(ref, consecutivo="14")
        comp = Comparison([ref, other], confirmed=[approved])
        rows = []
        self.read(self.book(data), comparison=comp, project="p", preview=rows.append, trace=True)
        self.assertEqual([r["decision"] for r in rows], ["candidata", "candidata", "error"])
        self.assertEqual(rows[0]["celdas"]["D"]["original"], 14)
        self.assertEqual(rows[1]["equivalencias_aplicadas"], {"consecutivo": "14"})
        self.assertEqual(next(iter(comp.review.values()))["ids_consecutivo"], [2])
        for invalid in ([dict(ref, consecutivo="13")], [approved, dict(other, consecutivo="14")]):
            with self.assertRaises(ValueError):
                Comparison([ref, other], confirmed=invalid)

    def test_suggestions_never_cross_territories_or_select_automatically(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="La Laguna", id_nucleo=1)
        other = dict(ref, municipio="Otro", nucleo="La Lagun", id_nucleo=2)
        catalog = [ref, other, dict(other, municipio="M", proyecto="q", id_nucleo=3)]
        data = [["Entidad", "Municipio", "Ejido", "Fecha padrón"],
                ["E", "M", "La Lagun", "2026-01-02"], ["E", "M", "Monte", "2026-01-03"]]
        comp = Comparison(catalog)
        summary = self.read(self.book(data), comparison=comp, project="p")
        self.assertEqual(summary["decisiones"], {"revisar": 2})
        near, far = comp.review.values()
        self.assertEqual([s["id_nucleo"] for s in near["sugerencias"]], [1])
        self.assertEqual(far["sugerencias"], [])
        alias = dict(ref, nucleo="La Lagun")
        comp = Comparison(catalog, confirmed=[alias])
        rows = []
        self.read(self.book(data), comparison=comp, project="p", preview=rows.append, trace=True)
        self.assertEqual(rows[0]["decision"], "candidata")
        self.assertEqual(rows[0]["equivalencias_aplicadas"], {"nucleo": "la laguna"})
        self.assertEqual(rows[0]["celdas"]["C"]["original"], "La Lagun")
        with self.assertRaises(ValueError):
            Comparison(catalog, confirmed=[dict(alias, id_nucleo=2)])

    def test_decimal_noise_only_for_numeric_money(self):
        rows = self.preview(["Tipo convenio", "Monto 90%", "Monto 100%"],
            [["COP original", value, 2] for value in
             (0.9999999999999999, "0.9999999999999999", 1.0000001, 1.234)], trace=True)
        self.assertEqual(rows[0]["registros"]["convenio"]["decision"], "candidata")
        self.assertEqual(rows[0]["celdas"]["E"]["normalizado"], Decimal("1.00"))
        self.assertEqual(rows[0]["celdas"]["E"]["original"], 0.9999999999999999)
        self.assertEqual(rows[0]["incidencias"][0]["nivel"], "advertencia")
        for row in rows[1:]:
            self.assertIn("precision_excesiva:E", row["motivos"])
            self.assertNotIn("normalizado", row["celdas"]["E"])
        area, = self.preview(["Superficie ha"], [[0.9999999999999999]])
        self.assertIn("precision_excesiva:D", area["motivos"])

    def test_expansion_batch_keeps_mixed_and_invalid_children_pending(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1, parcelas_completas=True)
        config = {"*": {"bloques": {"a": {"E": "fecha_firma"}, "b": {"F": "fecha_firma"},
                                     "c": {"G": "fecha_firma"}, "d": {"H": "fecha_firma"}},
                        "predeterminados": {"a:tipo_convenio": "COP original", "b:tipo_convenio": "ampliación",
                                            "c:tipo_convenio": "ampliación remanente",
                                            "d:tipo_convenio": "modificatorio"}}}
        header = ["Entidad", "Municipio", "Ejido", "Parcela"] + ["Fecha"] * 4
        later = "2026-03-01"
        dates = [(later, None, None), (later, later, None), (None, later, None),
                 (later, "31/02/2026", None), (None, None, later), ("2025-01-01", None, None)]
        book = self.book([header] + [["E", "M", "N", str(i), "2026-01-01", *row]
                                    for i, row in enumerate(dates)])
        initial, final = Comparison([ref]), Comparison([ref])
        final.approved_links = prepare_expansions([(book, config)], initial, "p")
        self.assertEqual(len(final.approved_links), 1)
        self.assertEqual(len(list(initial.suggestions())), 6)
        rows = []
        summary = self.read(book, comparison=final, project="p", profiles=config, preview=rows.append)
        self.assertEqual(summary["conteos"]["ampliaciones_confirmadas"], 1)
        self.assertEqual(rows[0]["registros"]["b:convenio"]["antecedente_confirmado"],
                         {"origen": rows[0]["origen"], "convenio": "a:convenio"})
        self.assertEqual(rows[0]["registros"]["b:convenio"]["decision"], "candidata")
        self.assertNotIn("antecedente_pendiente", rows[0]["motivos"])
        for row in rows[1:]:
            self.assertIn("antecedente_pendiente", row["motivos"])
            self.assertFalse(any("antecedente_confirmado" in v for v in row["registros"].values()))
        self.assertEqual(len(list(final.suggestions())), 5)

    def test_second_book_can_veto_batch_link(self):
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1, parcelas_completas=True)
        header = ["Entidad", "Municipio", "Ejido", "Parcela", "Titular", "Original", "Adición"]
        config = {"*": {"bloques": {"base": {"F": "fecha_firma"}, "extra": {"G": "fecha_firma"}},
                        "predeterminados": {"base:tipo_convenio": "cop original",
                                            "extra:tipo_convenio": "ampliación"}}}
        one = self.book([header, ["E", "M", "N", "03", "A", "2025-01-01", "2026-01-01"]])
        two = self.book([header, ["E", "M", "N", "03", "B", None, None]])
        for books in ([(one, config), (two, config)], [(two, config), (one, config)]):
            self.assertEqual(prepare_expansions(books, Comparison([ref]), "p"), {})

    def test_confirmed_amount_swap_is_scoped_to_workbook_sheet_and_row(self):
        import hashlib
        header = ["Entidad", "Municipio", "Ejido", "Tipo convenio", "Monto 90%", "Monto 100%"]
        row = ["E", "M", "N", "COP original", 100, 90]
        stream = self.book([header, row, row])
        config = {"sha256": hashlib.sha256(stream.getvalue()).hexdigest(),
                  "inversiones_confirmadas": {"2": ["E", "F"]}}
        ref = dict(proyecto="p", entidad="E", municipio="M", nucleo="N", id_nucleo=1)
        rows = []
        self.read(stream, profiles={"Datos": config}, project="p", comparison=Comparison([ref]),
                  preview=rows.append, trace=True)
        self.assertEqual(rows[0]["registros"]["convenio"]["decision"], "candidata")
        self.assertEqual(rows[0]["celdas"]["E"]["original"], 100)
        self.assertEqual(rows[0]["celdas"]["E"]["destino"], "monto_100")
        self.assertIn("inversion_confirmada", rows[0]["motivos"])
        self.assertIn("monto_90_supera_100", rows[1]["motivos"])
        with self.assertRaises(ValueError):
            self.read(self.book([header, row]), profiles={"Datos": config})
        with self.assertRaises(ValueError):
            self.read(stream, profiles={"*": config})
        with self.assertRaises(ValueError):
            self.read(stream, profiles={"Datos": dict(config, inversiones_confirmadas={"2": ["D", "F"]})})
