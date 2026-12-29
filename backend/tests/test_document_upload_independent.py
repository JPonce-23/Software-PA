"""Reuse the upload regression after transactional catalog fixtures tear down."""
from tests._document_samples import minimal_pdf
from .test_document_targets_039 import _upload_and_verify_doc, activity_target
from .test_documents_dashboard import (
    test_document_version_is_immutable_and_downloadable as verify_document_version,
)


def test_existing_document_version_regression_isolated(
    client, admin_headers, api, target_domain,
):
    # Real sessions/commits preserve the independent upload transaction and
    # SHARE NOWAIT authorization fence, including the original duplicate and
    # byte-for-byte download assertions. No guard or lock is mocked.
    verify_document_version(client, admin_headers, api, target_domain)


def test_target_activity_existing_link_and_versions(api, target_domain, activity_target):
    doc = _upload_and_verify_doc(
        api, "proyecto_nucleo", target_domain["project_nucleus"]["id_proyecto_nucleo"]
    )
    activity_id = activity_target["id_actividad"]
    path = f"/api/documentos/{doc['id_documento']}/vinculos/actividad_campo/{activity_id}"
    link = api("POST", path, expected=201).json()
    assert (link["entidad_tipo"], link["entidad_id"]) == ("actividad_campo", activity_id)
    assert any(row["id_documento"] == doc["id_documento"] for row in
               api("GET", f"/api/documentos/objetivos/actividad_campo/{activity_id}").json())
    api("POST", path, expected=409)
    content = minimal_pdf("Contrato B-04")
    version = api("POST", f"/api/documentos/{doc['id_documento']}/versiones", expected=201,
                  files={"archivo": ("actividad.pdf", content, "application/pdf")}).json()
    api("POST", f"/api/documentos/{doc['id_documento']}/versiones", expected=409,
        files={"archivo": ("actividad.pdf", content, "application/pdf")})
    assert api("GET", f"/api/documentos/versiones/{version['id_documento_version']}/descarga").content == content
