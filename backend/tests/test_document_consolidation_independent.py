"""La publicación de versiones requiere sesiones propias, fuera del rollback de lectura."""
import pytest

from app.database import SessionLocal, engine
from app.services.access import project_ids_for_document_target
from tests._document_samples import minimal_pdf
from tests.test_document_targets_039 import catalogs, domain_fixture
from tests.test_excel_closure_002 import _isolated_pn
from tests.test_frontend_read_models import new_document, sql_reads


@pytest.fixture(scope="module")
def target_domain(api, target_domain):
    project, pn = _isolated_pn(api, target_domain)
    return {"project": project, "project_nucleus": pn, "nucleus": {"id_nucleo": pn["id_nucleo"]}}


def test_consolidation_all_provenances_versions_and_constant_queries(
    api, target_domain, domain_fixture,
):
    pn = target_domain["project_nucleus"]["id_proyecto_nucleo"]
    path = f"/api/proyecto-nucleo/{pn}/documentos"
    document = new_document(api, "proyecto_nucleo", pn)
    with sql_reads(engine) as few_queries:
        initial = api("GET", path).json()
    assert len(initial) == 1 and initial[0]["version_vigente"] is None
    identities = {
        "proyecto_nucleo": pn,
        "nucleo_agrario": target_domain["nucleus"]["id_nucleo"],
        "parcela_titular": domain_fixture["parcela_titular"]["id_parcela_titular"],
        "unidad_agraria": domain_fixture["unidad_agraria"]["id_unidad_agraria"],
        "unidad_agraria_titular": domain_fixture["unidad_agraria_titular"]["id_unidad_titular"],
        "afectacion_unidad_agraria": domain_fixture["afectacion_unidad_agraria"]["id_afectacion_unidad"],
        "asamblea_convocatoria": domain_fixture["asamblea_convocatoria"]["id_convocatoria"],
        "convenio_compareciente": domain_fixture["convenio_compareciente"]["id_compareciente"],
        "tramite_ran": domain_fixture["tramite_ran_pn"]["id_tramite_ran"],
        "tramite_ran_evento": domain_fixture["tramite_ran_orv_evento"]["id_evento_ran"],
        "tramite_fifonafe_evento": domain_fixture["tramite_fifonafe_evento"]["id_evento_fifonafe"],
        "expediente_requisito": domain_fixture["expediente_requisito"]["id_expediente_requisito"],
    }
    for kind, identity in identities.items():
        if kind != "proyecto_nucleo":
            api("POST", f"/api/documentos/{document['id_documento']}/vinculos/{kind}/{identity}", expected=201)
        with SessionLocal() as db:
            assert target_domain["project"]["id_proyecto"] in project_ids_for_document_target(db, kind, identity)
    activity = api("POST", f"/api/proyecto-nucleo/{pn}/actividades", expected=201,
                   json={"tipo_actividad": "sensibilizacion"}).json()
    identities["actividad_campo"] = activity["id_actividad"]
    api("POST", f"/api/documentos/{document['id_documento']}/vinculos/actividad_campo/{activity['id_actividad']}", expected=201)
    requirement = api("PATCH", f"/api/requisitos-documentales/{identities['expediente_requisito']}",
                      json={"id_documento": document["id_documento"]}).json()
    versions = [api("POST", f"/api/documentos/{document['id_documento']}/versiones", expected=201,
                    files={"archivo": ("soporte.pdf", minimal_pdf(f"QA version {i}"), "application/pdf")}).json()
                for i in (1, 2)]
    with sql_reads(engine) as many_queries:
        rows = api("GET", path).json()
    assert len(many_queries) == len(few_queries) == 8
    assert sum(q.startswith("WITH document_targets") for q in many_queries) == 1
    linked = [row for row in rows if row["fuente_relacion"] == "vinculo"]
    assert {(row["entidad_tipo"], row["entidad_id"]) for row in linked} == set(identities.items())
    for row in rows:
        assert row["documento"] == document
        assert row["version_vigente"] == versions[-1]
        assert row["origen"]
        assert "ruta_almacenamiento" not in row["version_vigente"]
    req_rows = [row for row in rows if row["fuente_relacion"] == "expediente_requisito"]
    assert len(req_rows) == 1
    assert req_rows[0]["entidad_tipo"] == "expediente_requisito"
    assert req_rows[0]["entidad_id"] == requirement["id_expediente_requisito"]
    assert req_rows[0]["id_documento_vinculo"] is None
    assert api("GET", f"/api/documentos/objetivos/proyecto_nucleo/{pn}").json() == [document]
