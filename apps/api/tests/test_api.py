import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)


FOUNDER_PW = "contraseña de pruebas larga"
MEMBER_PW = "otra contraseña de pruebas"


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "abe_api_token", "test-token")


def _session(email: str, password: str) -> str:
    r = client.post("/auth/login", headers={"X-ABE-Token": "test-token"},
                    json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module", autouse=True)
def users():
    from app import auth
    from app.db import connect
    from app.owners import FOUNDER_ID

    with connect() as c:
        c.execute("UPDATE owners SET email='fundador@test.local' WHERE id=%s", (FOUNDER_ID,))
        auth.set_password(c, "fundador@test.local", FOUNDER_PW)
        if not c.execute("SELECT 1 FROM owners WHERE email='miembro@test.local'").fetchone():
            auth.create_user(c, "Miembro", "miembro@test.local", MEMBER_PW)
        c.execute("DELETE FROM login_attempts")
    settings.abe_api_token = "test-token"
    yield


@pytest.fixture()
def H():
    return {"X-ABE-Token": "test-token", "X-ABE-Session": _session("fundador@test.local", FOUNDER_PW)}


@pytest.fixture()
def M():
    return {"X-ABE-Token": "test-token", "X-ABE-Session": _session("miembro@test.local", MEMBER_PW)}


def test_health_is_public():
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("method,path", [("get", "/api/overview"), ("post", "/api/control/pause"),
                                          ("get", "/api/approvals")])
def test_requires_token(method, path):
    assert getattr(client, method)(path).status_code == 401
    assert getattr(client, method)(path, headers={"X-ABE-Token": "mal"}).status_code == 401


def test_empty_token_config_blocks_everything(monkeypatch):
    monkeypatch.setattr(settings, "abe_api_token", "")
    assert client.get("/api/overview", headers={"X-ABE-Token": ""}).status_code == 401


def test_overview_and_costs(H):
    assert "agents" in client.get("/api/overview", headers=H).json()
    assert "by_model" in client.get("/api/costs", headers=H).json()


def test_opportunity_report_with_linked_signals(H):
    import json

    from app.db import connect
    from app.intel.connectors import Item
    from app.intel.ingest import ingest_items
    from app.intel.pipeline import add_opportunity

    with connect() as c:
        c.execute("INSERT INTO sources (id, kind, reliability) VALUES ('zzrep','rss',0.7) "
                  "ON CONFLICT DO NOTHING")
        ingest_items(c, "zzrep", [Item("zzrep1", "Evidencia zzrep", "https://x.example/1")])
        item = c.execute("SELECT id FROM raw_items WHERE external_id='zzrep1'").fetchone()["id"]
        sig = c.execute("INSERT INTO signals (kind, topic, strength, evidence) VALUES "
                        "('trend','zzrep',10,%s) RETURNING id", (json.dumps({"items": [item]}),)
                        ).fetchone()["id"]
        oid, _ = add_opportunity(c, "Oportunidad con señales zzrep", signal_ids=[sig])
    try:
        r = client.get(f"/api/intel/opportunities/{oid}", headers=H)
        assert r.status_code == 200
        assert [e["title"] for e in r.json()["evidence"]] == ["Evidencia zzrep"]
    finally:
        with connect() as c:
            c.execute("DELETE FROM opportunities WHERE id=%s", (oid,))
            c.execute("DELETE FROM signals WHERE id=%s", (sig,))
            c.execute("DELETE FROM raw_items WHERE source_id='zzrep'")
            c.execute("DELETE FROM sources WHERE id='zzrep'")


def test_session_is_required_even_with_service_token():
    r = client.get("/api/overview", headers={"X-ABE-Token": "test-token"})
    assert r.status_code == 401
    r = client.get("/api/overview", headers={"X-ABE-Token": "test-token", "X-ABE-Session": "falso"})
    assert r.status_code == 401


def test_login_requires_service_token():
    r = client.post("/auth/login", json={"email": "fundador@test.local", "password": FOUNDER_PW})
    assert r.status_code == 401


def test_bad_login_is_rejected():
    r = client.post("/auth/login", headers={"X-ABE-Token": "test-token"},
                    json={"email": "fundador@test.local", "password": "incorrecta del todo"})
    assert r.status_code == 401


def test_me_and_logout(H):
    assert client.get("/auth/me", headers=H).json()["role"] == "admin"
    client.post("/auth/logout", headers=H)
    assert client.get("/auth/me", headers=H).status_code == 401


@pytest.mark.parametrize("method,path,body", [
    ("post", "/api/control/pause", None), ("post", "/api/control/resume", None),
    ("post", "/api/agents/ceo/disable", None), ("get", "/api/audit", None),
    ("post", "/api/budget/reinvestment", {"pct": 1, "max_cap_eur": 99999}),
    ("post", "/api/strategy", {"name": "x", "directives": [], "weights": {}}),
])
def test_members_cannot_use_admin_actions(M, method, path, body):
    kw = {"headers": M} | ({"json": body} if body else {})
    assert getattr(client, method)(path, **kw).status_code == 403


def test_member_does_not_see_founder_business(H, M):
    created = client.post("/api/businesses", headers=H, json={"name": "Negocio del fundador zzapi"})
    bid = created.json()["id"]
    try:
        assert client.get(f"/api/businesses/{bid}", headers=H).status_code == 200
        assert client.get(f"/api/businesses/{bid}", headers=M).status_code == 404
        names = [b["name"] for b in client.get("/api/portfolio", headers=M).json()["businesses"]]
        assert "Negocio del fundador zzapi" not in names
        mine = client.post("/api/businesses", headers=M, json={"name": "Negocio del miembro zzapi"})
        assert mine.status_code == 200
        names = [b["name"] for b in client.get("/api/portfolio", headers=M).json()["businesses"]]
        assert names == ["Negocio del miembro zzapi"]
    finally:
        from app.db import connect

        with connect() as c:
            c.execute("DELETE FROM decisions WHERE business_id IN (SELECT id FROM businesses "
                      "WHERE name LIKE '%zzapi')")
            c.execute("DELETE FROM businesses WHERE name LIKE '%zzapi'")
