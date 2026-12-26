def test_register_login_and_errors(world):
    c = world.client
    body = {"email": "a@example.com", "password": "password123", "name": "A", "role": "CUSTOMER"}
    assert c.post("/api/auth/register", json=body).status_code == 201
    assert c.post("/api/auth/register", json=body).status_code == 409
    ok = c.post("/api/auth/login", json={"email": body["email"], "password": body["password"]})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad = c.post("/api/auth/login", json={"email": body["email"], "password": "wrong-password"})
    assert bad.status_code == 401 and bad.json()["error"]["code"] == "INVALID_CREDENTIALS"
    assert c.post("/api/auth/register", json={**body, "role": "ADMIN"}).status_code == 422
    res = c.get("/api/orders", headers={"Authorization": "Bearer junk"})
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_wrong_role(world):
    a = world.actors()
    res = world.client.get("/api/orders", headers=world.auth(a["riders"][0]))
    assert res.status_code == 403


def test_login_rate_limit(world, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "rate_login_per_min", 2)
    body = {"email": "x@example.com", "password": "whatever-123"}
    codes = [world.client.post("/api/auth/login", json=body).status_code for _ in range(3)]
    assert codes == [401, 401, 429]
