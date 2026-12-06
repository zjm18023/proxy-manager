import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from proxy_manager.app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path)
    app.state.manager.core.binary = None
    with TestClient(app) as client:
        yield client


def login(client):
    return client.post("/api/login", json={"password":"route-test-password-123"})


def test_state_and_mutations_require_authentication(client):
    assert client.get("/api/state").status_code == 401
    assert client.post("/api/subscriptions", json={"name":"测试", "url":"https://example.org/feed"}).status_code == 401
    assert client.get("/api/auth").json() == {"initialized":False, "authenticated":False}


def test_first_login_sets_password_cookie_and_logout_revokes_it(client):
    response = login(client)
    assert response.status_code == 200
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie
    assert client.get("/api/state").status_code == 200
    assert client.post("/api/logout").status_code == 200
    assert client.get("/api/state").status_code == 401
    assert client.post("/api/login", json={"password":"wrong-password"}).status_code == 401


@pytest.mark.parametrize("bind_ip,published_port,expected", [
    (None, None, {"host":"127.0.0.1", "port":17891}),
    ("", "", {"host":"127.0.0.1", "port":17891}),
    ("172.18.58.239", None, {"host":"172.18.58.239", "port":17891}),
    ("172.18.58.239", "7891", {"host":"172.18.58.239", "port":7891}),
    ("172.18.58.239", "17892", {"host":"172.18.58.239", "port":17892}),
])
def test_state_reports_application_proxy_entry(client, monkeypatch, bind_ip, published_port, expected):
    for name, value in (("PROXY_BIND_IP", bind_ip), ("PROXY_PORT", published_port)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    login(client)
    client.app.state.manager.store.state["settings"]["proxy_port"] = 17891

    state = client.get("/api/state").json()

    assert state["proxy_address"] == expected
    assert state["settings"]["proxy_port"] == 17891


def test_subscription_secret_is_not_in_events_or_public_files(client):
    login(client)
    secret_url = "https://example.org/feed?token=private-test-token"
    assert client.post("/api/subscriptions", json={"name":"我的订阅", "url":secret_url}).status_code == 200
    state = client.get("/api/state").json()
    assert state["subscriptions"][0]["url"] == secret_url
    assert "private-test-token" not in str(state["events"])
    assert "controller_secret" not in state
    assert client.get("/data/state.json").status_code == 404


def test_cross_origin_mutation_is_rejected(client):
    assert client.post("/api/login", headers={"Origin":"https://other.example"}, json={"password":"route-test-password-123"}).status_code == 403


@pytest.mark.parametrize("trusted_ips,origin,expected_status", [
    ("127.0.0.1,172.18.0.1", "https://manager.example", 200),
    ("127.0.0.1", "https://manager.example", 403),
    ("127.0.0.1,172.18.0.1", "https://other.example", 403),
])
def test_https_proxy_login_and_empty_request_probe(tmp_path, trusted_ips, origin, expected_status):
    app = create_app(tmp_path)
    app.state.manager.core.binary = None
    proxy = ProxyHeadersMiddleware(app, trusted_hosts=trusted_ips)
    headers = {"Origin": origin, "X-Forwarded-Proto": "https"}
    with TestClient(proxy, base_url="http://manager.example", client=("172.18.0.1", 12345)) as client:
        probe = client.post("/api/login", headers=headers, json={})
        assert probe.status_code == (422 if expected_status == 200 else 403)
        assert client.get("/api/auth").json()["initialized"] is False

        response = client.post("/api/login", headers=headers, json={"password":"route-test-password-123"})
        assert response.status_code == expected_status
        assert client.get("/api/auth").json()["initialized"] is (expected_status == 200)
        if expected_status == 200:
            assert "Secure" in response.headers["set-cookie"]


def test_input_validation_rejects_invalid_links_and_empty_proxy_allowlist(client):
    login(client)
    assert client.post("/api/subscriptions", json={"name":"测试", "url":"file:///C:/secret"}).status_code == 422
    settings = client.get("/api/state").json()["settings"]
    assert client.put("/api/settings", json=settings | {"allow_lan":True, "allowed_ips":[]}).status_code == 422
    assert client.put("/api/settings", json=settings | {"excluded_regions":["INVALID"]}).status_code == 422
    assert client.put("/api/settings", json=settings | {"allowed_ips":["not-an-ip"]}).status_code == 422


def test_lan_proxy_credentials_are_optional_and_can_be_cleared(client):
    login(client)

    async def validated(state):
        pass

    client.app.state.manager.core.apply = validated
    settings = client.get("/api/state").json()["settings"] | {
        "allow_lan":True, "allowed_ips":["127.0.0.0/8", "172.18.0.1/32"]}
    assert client.put("/api/settings", json=settings).status_code == 200
    assert client.get("/api/state").json()["settings"] == settings

    authenticated = settings | {"proxy_username":"route-test", "proxy_password":"route-test-proxy-password"}
    assert client.put("/api/settings", json=authenticated).status_code == 200
    assert client.get("/api/state").json()["settings"] == authenticated
    assert client.put("/api/settings", json=settings).status_code == 200
    assert client.get("/api/state").json()["settings"] == settings


@pytest.mark.parametrize("credentials", [
    {"proxy_username":"route-test"},
    {"proxy_password":"route-test-proxy-password"},
    {"proxy_username":"route-test", "proxy_password":"short"},
    {"proxy_username":"route-test", "proxy_password":"route-test-proxy-password", "allowed_ips":[]},
])
def test_lan_proxy_rejects_incomplete_credentials_and_empty_allowlist(client, credentials):
    login(client)
    settings = client.get("/api/state").json()["settings"] | {"allow_lan":True} | credentials
    assert client.put("/api/settings", json=settings).status_code == 422


def test_login_rate_limit(client):
    login(client)
    client.post("/api/logout")
    for _ in range(5):
        assert client.post("/api/login", json={"password":"wrong-password"}).status_code == 401
    assert login(client).status_code == 429


def test_primary_routing_requires_login_and_valid_enabled_subscription(client):
    assert client.put("/api/routing",json={"strategy":"primary","primary_subscription_id":"unknown"}).status_code == 401
    login(client)
    assert client.post("/api/subscriptions",json={"name":"主线路","url":"https://example.org/main"}).status_code == 200
    assert client.post("/api/subscriptions",json={"name":"备用","url":"https://example.org/backup","enabled":False}).status_code == 200
    state = client.get("/api/state").json()
    primary, disabled = [s["id"] for s in state["subscriptions"]]
    assert client.put("/api/routing",json={"strategy":"primary","primary_subscription_id":"unknown"}).status_code == 400
    assert client.put("/api/routing",json={"strategy":"primary","primary_subscription_id":disabled}).status_code == 400
    assert client.put("/api/routing",json={"strategy":"invalid"}).status_code == 422

    async def validated(state):
        pass
    client.app.state.manager.core.apply = validated
    assert client.put("/api/routing",json={"strategy":"primary","primary_subscription_id":primary}).status_code == 200
    state = client.get("/api/state").json()
    assert state["settings"]["selection_strategy"] == "primary"
    assert state["routing"]["primary_name"] == "主线路"
    assert client.put("/api/routing",json={"strategy":"latency"}).status_code == 200
    assert client.get("/api/state").json()["settings"]["primary_subscription_id"] is None
