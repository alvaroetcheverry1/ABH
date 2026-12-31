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
