import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setattr(settings, "abe_api_token", "test-token")


H = {"X-ABE-Token": "test-token"}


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


def test_overview_and_costs():
    assert "agents" in client.get("/api/overview", headers=H).json()
    assert "by_model" in client.get("/api/costs", headers=H).json()


def test_opportunity_report_with_linked_signals():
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
