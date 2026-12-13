def test_health_is_minimal(client):
    response = client.get("/local/health")
    assert response.status_code == 200
    assert set(response.json()) == {
        "status",
        "service",
        "version",
        "apiVersion",
        "contractStatus",
        "dataSource",
        "kioskUi",
        "lanListener",
    }
    assert response.json()["contractStatus"] == "proposed"
    assert response.json()["dataSource"] == "fixture"
    assert not any(text in response.text for text in ("/home/", "GV_EDGE_", "secret", "token"))


def test_health_reports_genuine_for_live_legacy_pi_backend(client):
    settings = client.app.state.settings
    client.app.state.settings = settings.model_copy(update={"capture_backend": "legacy_pi"})
    try:
        assert client.get("/local/health").json()["dataSource"] == "genuine"
    finally:
        client.app.state.settings = settings
