"""Presupuestos de lectura de R2 con PostgreSQL y geometrías reales."""
import asyncio
from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app import auth, models, schemas
from app.main import app
from app.services.common import set_audit_context
from tests.test_excel_closure_002 import _catalog, _isolated_pn
from tests.test_frontend_read_models import gis_sample, sql_reads
from tests.test_parcel_gpkg_imports import parcel
from tests.test_user_administration import _create_user


@pytest.mark.filterwarnings("error:.*Pydantic serializer warnings:UserWarning")
def test_nucleus_surface_decimal_zero_and_incomplete(transactional_api, transactional_target_domain):
    api = transactional_api["request"]
    project, pn = _isolated_pn(api, transactional_target_domain)
    path = f"/api/proyecto-nucleo/{pn['id_proyecto_nucleo']}/afectaciones"

    def summary():
        row, = api("GET", f"/api/proyectos/{project['id_proyecto']}/nucleos").json()
        totals = api("GET", f"/api/proyectos/{project['id_proyecto']}/mapa/resumen").json()
        assert totals["superficie"] == row["superficie_resumen_ha"]
        assert totals["sin_superficie"] == row["afectaciones_superficie_incompleta"]
        return totals["superficie"], totals["sin_superficie"]

    assert summary() == ("0", 0)
    api("POST", path, expected=201, json={"tipo_afectacion": "individual"})
    assert summary() == (None, 1)
    api("POST", path, expected=201, json={
        "tipo_afectacion": "individual", "superficie_afectada_ha": "1.2345678",
    })
    assert summary() == ("1.2345678", 1)


@pytest.fixture(scope="module")
def parcels(transactional_api, transactional_target_domain):
    api = transactional_api["request"]
    project, pn = _isolated_pn(api, transactional_target_domain)
    pid, nid = project["id_proyecto"], pn["id_nucleo"]
    path = f"/api/proyecto-nucleo/{pn['id_proyecto_nucleo']}/parcelas"
    assert api("GET", path).json() == []
    user, _ = _create_user(api, role="operador")
    uid = user["id_usuario"]
    api("POST", f"/api/proyectos/{pid}/usuarios", expected=201, json={"id_usuario": uid})
    parcel(transactional_api, nid, "inactiva", active=False)
    first = parcel(transactional_api, nid, "P-000", geometry="MULTIPOLYGON(((0 0,0 1,1 1,1 0,0 0)))")
    person = api("POST", f"/api/proyectos/{pid}/personas", expected=201,
                 json={"nombre": "Persona", "apellido_paterno": "QA", "origen_registro": "qa"}).json()
    api("POST", f"/api/parcelas/{first}/titulares", expected=201,
        json={"id_persona": person["id_persona"], "tipo_derecho": "parcelario"})
    actor = app.dependency_overrides[auth.get_current_user]().id_usuario
    with transactional_api["session_factory"]() as db:
        set_audit_context(db, actor)
        db.add_all(models.Parcela(id_nucleo=nid, tipo_parcela="individual", no_parcela=f"P-{i:03}",
                                  creado_por=actor) for i in range(1, 100))
        db.flush()
        full = db.query(models.Parcela).filter_by(id_nucleo=nid, activo=True).order_by(
            models.Parcela.no_parcela, models.Parcela.id_parcela).all()
        expected = [schemas.ParcelaResponse.model_validate(p).model_dump(mode="json") for p in full]
        db.commit()
    return path, uid, expected


@pytest.mark.parametrize("role", ["admin", "operador", "visualizador", "geografo"])
def test_parcel_list(transactional_api, parcels, monkeypatch, role):
    path, uid, expected = parcels
    user = SimpleNamespace(rol=role, id_usuario=uid)
    monkeypatch.setitem(app.dependency_overrides, auth.get_current_user, lambda: user)
    with sql_reads(transactional_api["connection"]) as sql:
        rows = transactional_api["request"]("GET", path).json()
    assert len(rows) == 100 and rows == expected
    assert len(sql) == 3
    assert all("geometria_poligono" not in q and "parcela_titular" not in q for q in sql)
    if role == "operador":
        user.id_usuario = 2147483647
        transactional_api["request"]("GET", path, expected=403)


@pytest.mark.parametrize("kind", ["proyectos", "nucleos"])
def test_tied_names_across_pages(transactional_api, kind):
    actor = app.dependency_overrides[auth.get_current_user]().id_usuario
    name = "AAA-R2-" + uuid.uuid4().hex
    with transactional_api["session_factory"]() as db:
        set_audit_context(db, actor)
        if kind == "proyectos":
            key = "id_proyecto"
            model, column = models.Proyecto, models.Proyecto.nombre_proyecto
            items = [models.Proyecto(clave_proyecto=uuid.uuid4().hex[:25], nombre_proyecto=name,
                                     creado_por=actor) for _ in range(201)]
        else:
            key = "id_nucleo"
            model, column = models.NucleoAgrario, models.NucleoAgrario.nombre_nucleo
            tenure = db.query(models.CatalogoOperativo.id_catalogo_opcion).filter_by(
                tipo_catalogo="tipo_tenencia", codigo="ejido").scalar()
            items = [models.NucleoAgrario(id_municipio=1, nombre_nucleo=name, id_tipo_tenencia=tenure,
                                          creado_por=actor) for _ in range(201)]
        start = db.query(model).filter(model.activo.is_(True), column < name).count()
        db.add_all(items)
        db.flush()
        expected = sorted(getattr(item, key) for item in items)
        db.commit()
    api = transactional_api["request"]
    with sql_reads(transactional_api["connection"]) as sql:
        rows = [r[key] for skip, limit in ((start, 200), (start + 200, 1))
                for r in api("GET", f"/api/{kind}?skip={skip}&limit={limit}").json()]
    assert rows == expected
    assert len(sql) == 2
    for query in sql:
        assert "geometria_poligono" not in query
        assert key in query.split("ORDER BY")[1].split("LIMIT")[0]


def test_gis_metadata_without_geometry(transactional_api, gis_sample):
    api = transactional_api["request"]
    pid, iid = gis_sample["project"], gis_sample["import"]
    path = f"/api/importaciones/{iid}"
    for url, budget in [(f"/api/proyectos/{pid}/importaciones", 3),
                        (path, 2), (path + "/features?limit=1", 5)]:
        with sql_reads(transactional_api["connection"]) as sql:
            response = api("GET", url)
        assert len(sql) <= budget
        assert all("geometria_" not in q and "st_asewkb" not in q.lower() for q in sql)
    assert response.headers["x-total-count"] == "3"
    feature, = response.json()
    with sql_reads(transactional_api["connection"]) as sql:
        geo = api("GET", f"{path}/features/{feature['id_importacion_feature']}/geometria").json()
    assert geo["geometry"]["coordinates"]
    assert len(sql) == 3


def test_gis_geometry_batch(transactional_api, gis_sample):
    api = transactional_api["request"]
    path = f"/api/importaciones/{gis_sample['import']}/features"
    ids = [row["id_importacion_feature"] for row in api("GET", path).json()]
    expected = {i: api("GET", f"{path}/{i}/geometria").json() for i in ids}
    assert len(expected) == 3
    url = path + "/geometrias"
    with sql_reads(transactional_api["connection"]) as sql:
        rows = api("GET", url, params={"id_feature": ids + [2147483647] + [ids[0]] * 96}).json()
    assert len(sql) == 3
    assert len(rows) == len(expected)
    assert {r["id"]: r for r in rows} == expected
    for invalid in ([], [0], [-1], [2**63], [ids[0]] * 101):
        api("GET", url, params={"id_feature": invalid}, expected=422)


@pytest.mark.parametrize("count", [1, 8])
def test_agreement_holder_reads(transactional_api, transactional_target_domain, count):
    api = transactional_api["request"]
    project, pn = _isolated_pn(api, transactional_target_domain)
    base = f"/api/proyecto-nucleo/{pn['id_proyecto_nucleo']}"
    quality = next(iter(_catalog(api, "calidad_compareciente_convenio").values()))
    credential = next(iter(_catalog(api, "tipo_acreditacion_derecho_individual").values()))
    token = uuid.uuid4().hex[:8]
    parcel = api("POST", base + "/parcelas", expected=201, json={
        "tipo_parcela": "individual", "no_parcela": f"R2-{token}",
    }).json()["id_parcela"]
    unit = api("POST", base + "/unidades-agrarias", expected=201, json={
        "id_tipo_tierra": next(iter(_catalog(api, "tipo_tierra").values())), "id_tipo_titularidad": _catalog(api, "tipo_titularidad_unidad")["persona"],
        "id_parcela": parcel, "referencia_alfanumerica": f"UA-{token}",
    }).json()["id_unidad_agraria"]
    affectation = api("POST", base + "/afectaciones", expected=201,
                      json={"tipo_afectacion": "individual"}).json()["id_afectacion"]
    path = f"/api/afectaciones/{affectation}"
    parties = []
    for i in range(count):
        person = api("POST", f"/api/proyectos/{project['id_proyecto']}/personas", expected=201, json={
            "nombre": f"Persona {i}", "apellido_paterno": token, "origen_registro": "qa",
        }).json()["id_persona"]
        holder = api("POST", f"/api/parcelas/{parcel}/titulares", expected=201, json={
            "id_persona": person, "tipo_derecho": "parcelario",
        }).json()["id_parcela_titular"]
        parties.append({"id_persona": person, "id_parcela_titular": holder,
                        "id_tipo_calidad": quality,
                        "id_tipo_acreditacion": credential,
                        "referencia_acreditacion": token, "nombre_en_instrumento": f"Persona {i}"})
    payload = {"tipo_convenio": "cop_original", "fecha_firma": "2026-09-01", "comparecientes": parties}
    url = path + "/convenios"
    assert "ParcelaTitular" in api("POST", url, expected=409, json=payload).json()["detail"]
    api("POST", path + "/unidades-agrarias", expected=201,
        json={"id_unidad_agraria": unit, "superficie_afectada_ha": "3.7654321"})
    totals = api("GET", f"/api/proyectos/{project['id_proyecto']}/mapa/resumen").json()
    assert totals["superficie"] == "3.7654321" and totals["sin_superficie"] == 0
    missing = {**parties[-1], "id_parcela_titular": 2147483647}
    api("POST", url, expected=409, json={**payload, "comparecientes": parties[:-1] + [missing]})
    assert api("GET", url).json() == []
    with sql_reads(transactional_api["connection"]) as sql:
        agreement = api("POST", url, expected=201, json=payload).json()
    rows = api("GET", f"/api/convenios/{agreement['id_convenio']}/comparecientes").json()
    assert sorted(r["id_parcela_titular"] for r in rows) == sorted(p["id_parcela_titular"] for p in parties)
    checks = [q for q in sql if "FROM parcela_titular " in q and "parcela_titular.id_parcela_titular IN" in q]
    assert len(checks) == 2
    assert sum("JOIN afectacion_unidad_agraria" in q for q in checks) == 1
    duplicate = api("POST", url, expected=409, json={
        **payload, "comparecientes": list(reversed(parties)), "estado_antecedente": "no_aplica",
    })
    assert "Ya existe un COP original" in duplicate.json()["detail"]
    assert len(api("GET", url).json()) == 1
    if count > 1:
        api("POST", url, expected=201, json={**payload, "comparecientes": parties[:-1]})


def test_audit_search_and_projection(transactional_api, transactional_target_domain, monkeypatch):
    api = transactional_api["request"]
    actor = app.dependency_overrides[auth.get_current_user]().id_usuario
    token = uuid.uuid4().hex[:10]
    name = f"Ejido %_{token}"
    key = f"CLAVE-{token}"
    with transactional_api["session_factory"]() as db:
        set_audit_context(db, actor)
        tenure = db.query(models.CatalogoOperativo.id_catalogo_opcion).filter_by(
            tipo_catalogo="tipo_tenencia", codigo="ejido").scalar()
        items = [models.NucleoAgrario(id_municipio=1, nombre_nucleo=name,
                                     id_tipo_tenencia=tenure, creado_por=actor) for _ in range(31)]
        items[-1].fuente_datos = "RAN_PHINA_CATALOGO_NUCLEOS"
        items[-1].id_entidad_fuente = "1"
        items[-1].id_municipio_fuente = "1"
        items[-1].alcance_identidad_fuente = "nacional"
        items[-1].id_nucleo_fuente = key
        db.add_all(items)
        db.add(models.NucleoAgrario(id_municipio=1, nombre_nucleo=f"Ejido AAA{token}",
                                    id_tipo_tenencia=tenure, creado_por=actor))
        db.flush()
        ids = sorted(n.id_nucleo for n in items)
        db.commit()
    url = "/api/auditoria/nucleos"
    with sql_reads(transactional_api["connection"]) as queries:
        page = api("GET", url, params={"q": name.upper()}).json()
    assert len(queries) == 1 and "geometria" not in queries[0].lower()
    assert page["mas"] and len(page["items"]) == 30
    last = api("GET", url, params={"q": name, "skip": 30}).json()
    assert not last["mas"]
    rows = page["items"] + last["items"]
    assert [r["id_nucleo"] for r in rows] == ids
    assert rows[0]["municipio"] and rows[0]["entidad"] and rows[0]["id_nucleo_fuente"] is None
    assert api("GET", url, params={"q": key.lower()}).json()["items"] == [rows[-1]]
    assert api("GET", url, params={"q": " "}).json()["items"] == []
    for invalid in ({"q": ""}, {"q": name, "limit": 31}, {"q": name, "skip": -1}):
        api("GET", url, params=invalid, expected=422)
    with sql_reads(transactional_api["connection"]) as queries:
        changes = api("GET", "/api/auditoria/cambios", params={"id_nucleo": ids[0]}).json()
    assert changes["items"][0]["nombre_nucleo"] == name
    assert changes["items"][0]["usuario"]["id_usuario"] == actor
    assert len(queries) == 3
    assert "contrasena_hash" not in " ".join(queries)
    for role in ("operador", "geografo", "visualizador"):
        user = SimpleNamespace(rol=role, id_usuario=actor)
        monkeypatch.setitem(app.dependency_overrides, auth.get_current_user, lambda: user)
        api("GET", url, params={"q": name}, expected=403)


def test_map_without_traces_skips_sql(transactional_api, gis_sample):
    api = transactional_api["request"]
    pid = gis_sample["project"]
    api("POST", f"/api/proyectos/{pid}/trazos", expected=201, json={
        "version": 1, "geometria_wkt": "MULTILINESTRING((-100 20,-99.8 20.2))",
        "fuente": "Trazo sintético QA", "fecha_vigencia_inicio": "2026-01-01",
    })
    url = f"/api/proyectos/{pid}/mapa"
    original = api("GET", url).json()["features"]
    expected = [f for f in original if f["properties"]["tipo"] != "trazo_proyecto"]
    assert expected and len(original) == len(expected) + 1
    with sql_reads(transactional_api["connection"]) as sql:
        actual = api("GET", url, params={"incluir_trazos": False}).json()["features"]
    assert all("FROM trazo_proyecto" not in q for q in sql)
    assert sorted(actual, key=lambda f: f["id"]) == sorted(expected, key=lambda f: f["id"])


def test_map_summary_matches_administrative_view(transactional_api, transactional_target_domain):
    api = transactional_api["request"]
    project, pn = _isolated_pn(api, transactional_target_domain)
    base = f"/api/proyectos/{project['id_proyecto']}"
    path = f"/api/proyecto-nucleo/{pn['id_proyecto_nucleo']}"
    api("POST", path + "/afectaciones", expected=201, json={
        "tipo_afectacion": "individual", "superficie_afectada_ha": "1.2345678",
    })
    rows = api("GET", base + "/nucleos").json()
    with sql_reads(transactional_api["connection"]) as queries:
        summary = api("GET", base + "/mapa/resumen").json()
    assert len(queries) == 2
    assert summary["nucleos"] == len(rows) == 1
    assert summary["afectaciones"] == rows[0]["total_afectaciones"] == 1
    assert summary["parcelas"] == rows[0]["total_parcelas"]
    assert Decimal(summary["superficie"]) == Decimal(rows[0]["superficie_afectada_ha"])


def test_api_admission_releases_slots_on_failure_and_cancellation(monkeypatch):
    from app import main

    async def check():
        gate = asyncio.BoundedSemaphore(1)
        monkeypatch.setattr(main, "_api_slots", gate)
        started = asyncio.Event()
        request = SimpleNamespace(url=SimpleNamespace(path="/api/proyectos"))

        async def slow(request):
            started.set()
            await asyncio.Event().wait()

        async def fail(request):
            raise ValueError("synthetic")

        active = asyncio.create_task(main.limit_database_concurrency(request, slow))
        await started.wait()
        assert gate.locked()
        queued = asyncio.create_task(main.limit_database_concurrency(request, fail))
        await asyncio.sleep(0)
        assert not queued.done()
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        with pytest.raises(ValueError, match="synthetic"):
            await queued
        assert not gate.locked()

    asyncio.run(check())

@pytest.mark.parametrize("route", [
    "dashboard/kpi", "reportes/avance-periodo", "reportes/resumen-actual",
    "reportes/convenios/valores-declarados", "reportes/convenios/impactos",
    "reportes/convenios/impactos-periodo", "reportes/convenios/cobertura-impactos",
    "reportes/convenios/colectivos-destino", "reportes/convenios/destinos",
    "reportes/fifonafe/cobertura", "reportes/fifonafe/indicador-institucional",
])
def test_report_scope_is_bounded(transactional_api, transactional_target_domain, route):
    api = transactional_api["request"]
    project, _ = _isolated_pn(api, transactional_target_domain)
    pid = project["id_proyecto"]
    with sql_reads(transactional_api["connection"]) as reads:
        api("GET", f"/api/{route}?id_proyecto={pid}")
    assert len(reads) == (3 if route == "reportes/resumen-actual" else 2)
    api("GET", f"/api/{route}?id_proyecto=2147483647", expected=403)
