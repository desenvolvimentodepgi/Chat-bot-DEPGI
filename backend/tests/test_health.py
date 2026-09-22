"""Testes automatizados para validação de integridade e endpoint /health."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check_returns_ok():
    """Valida se o endpoint GET /health retorna status HTTP 200 e payload esperado."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "bot-institucional-emserh"
    assert "message" in data
