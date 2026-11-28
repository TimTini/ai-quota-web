import base64
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
from fastapi.testclient import TestClient

import src.app as web
from src.auth.codex import AUTH_CLAIM, read_codex_bundle, write_codex_bundle
from src.service import QuotaService
from src.store import AccountStore


def test_two_codex_profiles_keep_quota_while_opening_chatgpt_desktop(tmp_path, monkeypatch):
    auth_path = tmp_path / "default" / "auth.json"
    monkeypatch.setenv("AI_QUOTA_CODEX_AUTH", str(auth_path))
    monkeypatch.setattr("src.store.DATA_DIR", tmp_path)
    monkeypatch.setattr("src.store.AUTH_DIR", tmp_path / "auth")
    monkeypatch.setattr("src.service.QUOTA_CACHE", tmp_path / "quota.json")
    monkeypatch.setattr("src.service.import_bridge_accounts", lambda store: 0)
    def no_cursor():
        raise FileNotFoundError

    monkeypatch.setattr("src.service.read_cursor_auth", no_cursor)
    profiles = tmp_path / "profiles"
    service = QuotaService(AccountStore(tmp_path / "accounts.json"), profiles_dir=profiles)
    monkeypatch.setattr(web, "service", service)

    identities = {}
    bundles = {}
    for name in ("a", "b"):
        email, workspace = f"{name}@example.com", f"workspace-{name}"
        claims = {AUTH_CLAIM: {"chatgpt_account_id": workspace}}
        encoded = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
        token = f"test.{encoded}.test"
        identities[workspace] = (token, 25 if name == "a" else 60)
        bundles[name] = {"email": email, "tokens": {"access_token": token}}
    write_codex_bundle(bundles["a"], auth_path)
    service.sync_auth()

    saved_a, = profiles.glob("*/auth.json")
    assert read_codex_bundle(saved_a).raw == bundles["a"]
    bundles["a"]["tokens"]["refresh_token"] = "renewed-fixture"
    write_codex_bundle(bundles["a"], auth_path)
    service.sync_auth()
    assert read_codex_bundle(saved_a).raw == bundles["a"]
    saved_time = saved_a.stat().st_mtime_ns
    service.sync_auth()
    assert saved_a.stat().st_mtime_ns == saved_time

    launched = []
    monkeypatch.setattr(web, "open_desktop", lambda: launched.append("open"))
    api = TestClient(web.app, base_url="http://127.0.0.1:8767")
    open_url = "/api/chatgpt/open"
    assert api.post(open_url, json={}, headers={"Origin": "https://example.com"}).status_code == 403
    assert api.post(open_url, json={}, headers={"Host": "example.com"}).status_code == 403
    url = "/api/chatgpt/login"
    assert api.post("/api/chatgpt/import", json={}).status_code == 404
    assert api.post(url, json={}, headers={"Origin": "https://example.com"}).status_code == 403
    assert api.post(url).status_code == 415
    with web.login_lock:
        assert api.post(url, json={}).status_code == 409
    def finish_login(root):
        write_codex_bundle(bundles["b"], root / "account-b" / "auth.json")
        return "account-b"
    monkeypatch.setattr(web, "login_profile", finish_login)
    assert service.watch_once()
    lifecycle = []
    monkeypatch.setattr("src.auth.profiles.stop_desktop", lambda: lifecycle.append("stop"))
    monkeypatch.setattr("src.auth.profiles.open_desktop", lambda: lifecycle.append("open"))
    monkeypatch.setattr("src.service.request_usage", lambda *args, **kwargs: httpx.Response(
        200, json={"email": "b@example.com", "account_id": "workspace-b"},
        request=httpx.Request("GET", "https://example.invalid"),
    ))
    added = api.post(url, json={})
    assert added.status_code == 200, added.text
    assert added.json()["reopened"]
    assert lifecycle == ["stop", "open"]
    assert api.post(url, json={}).json()["reopened"]
    assert lifecycle == ["stop", "open", "stop", "open"]
    assert read_codex_bundle(auth_path).raw == bundles["b"]
    assert read_codex_bundle(saved_a).raw == bundles["a"]
    home_b = profiles / "account-b"
    assert service.watch_once()
    service.sync_auth()
    persisted = json.loads(service.store.path.read_text(encoding="utf-8"))
    assert len(persisted["accounts"]) == 2
    assert all(not row["auth_snapshot"] and not row["access_token_chatgpt"] for row in persisted["accounts"])

    started, release = Event(), Event()
    reject_workspace = None

    def usage(request):
        workspace = request.headers["ChatGPT-Account-ID"]
        token, percent = identities[workspace]
        assert request.headers["Authorization"] == f"Bearer {token}"
        started.set()
        if not request.extensions.get("probe"):
            assert release.wait(5)
        if workspace == reject_workspace:
            return httpx.Response(401)
        return httpx.Response(200, json={"rate_limit": {"primary_window": {"used_percent": percent}}})

    client_class = httpx.Client
    monkeypatch.setattr(
        "src.service.httpx.Client", lambda: client_class(transport=httpx.MockTransport(usage))
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        poll = pool.submit(service.refresh_quotas)
        try:
            assert started.wait(5)
            response = pool.submit(api.post, open_url, json={}).result(2)
            assert response.status_code == 200, response.json()
            assert len(launched) == 1
            assert launched == ["open"]
            def probe(client, token, workspace, *, timeout):
                request = httpx.Request("GET", "https://example.invalid", headers={
                    "ChatGPT-Account-ID": workspace, "Authorization": f"Bearer {token}"
                }, extensions={"probe": True})
                response = usage(request)
                response.request = request
                return response
            monkeypatch.setattr("src.service.request_usage", probe)
            def activate(active, root, bundle):
                launched.append(bundle.workspace_id)
                write_codex_bundle(bundle.raw, active)
            monkeypatch.setattr("src.service.activate_profile", activate)
            for name in ("b", "a"):
                account_id = f"chatgpt:{name}@example.com:workspace-{name}"
                assert api.post("/api/switch", json={"id": account_id}).status_code == 200
                assert read_codex_bundle(auth_path).workspace_id == f"workspace-{name}"
            assert read_codex_bundle(auth_path).workspace_id == "workspace-a"
            assert read_codex_bundle(home_b / "auth.json").workspace_id == "workspace-b"
        finally:
            release.set()
        poll.result(5)

    rows = api.get("/api/quota").json()["accounts"]
    assert [(row["status"], row["percent_used"], row["active"]) for row in rows] == [
        ("ok", 25, True), ("ok", 60, False),
    ]

    reject_workspace = "workspace-b"
    assert api.post("/api/refresh").status_code == 200
    rows = api.get("/api/quota").json()["accounts"]
    assert [(row["status"], row["percent_used"]) for row in rows] == [
        ("ok", 25), ("stale", 60),
    ]
    assert read_codex_bundle(home_b / "auth.json").workspace_id == "workspace-b"

    restarted = QuotaService(service.store, profiles_dir=profiles)
    restarted.refresh_quotas()
    assert len(restarted.snapshot()["accounts"]) == 2
    assert [row["can_switch"] for row in restarted.snapshot()["accounts"]] == [True, True]

    target = {"id": "chatgpt:b@example.com:workspace-b"}
    before = list(launched)
    assert api.post("/api/switch", json=target).json()["detail"]["code"] == "reauth_required"
    assert launched == before
    reject_workspace = None
    for auth in profiles.glob("*/auth.json"):
        if read_codex_bundle(auth).workspace_id == "workspace-b":
            auth.write_text("{bad")
    assert api.post("/api/switch", json=target).json()["detail"]["code"] == "reauth_required"
    wrong = {"id": "chatgpt:a@example.com:workspace-a"}
    assert api.post(url, json=wrong).status_code == 409
    assert read_codex_bundle(auth_path).workspace_id == "workspace-a"
    assert launched == before
    assert api.post(url, json=target).json()["reopened"]
    assert read_codex_bundle(auth_path).workspace_id == "workspace-b"
    assert launched == before + ["workspace-b"]
