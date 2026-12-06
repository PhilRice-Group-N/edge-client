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
    assert response.json()["contractStatus"] == "provisional"
    assert response.json()["dataSource"] == "fixture"
    assert not any(text in response.text for text in ("/home/", "GV_EDGE_", "secret", "token"))
