def test_health_returns_expected_payload(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "ProofPay"}


def test_health_does_not_leak_configuration(client, test_settings):
    body = client.get("/api/health").text
    assert test_settings.database_path not in body
    assert "PAYPAL" not in body.upper()


def test_cors_allows_local_frontend(client):
    response = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_cors_rejects_unknown_origin(client):
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers
