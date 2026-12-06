import base64
import json
import os

import pytest

from src.auth import profiles
from src.auth.codex import AUTH_CLAIM, read_codex_bundle, write_codex_bundle


def test_file_profiles_switch_both_directions_and_backup(tmp_path, monkeypatch):
    root = tmp_path / "profiles"
    active = tmp_path / "active" / "auth.json"
    incoming = tmp_path / "incoming" / "auth.json"

    def bundle(email, workspace):
        claims = {AUTH_CLAIM: {"chatgpt_account_id": workspace}}
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
        return {"email": email, "tokens": {"access_token": f"test.{payload}.test"}}

    a = bundle("a@example.com", "a")
    b = bundle("b@example.com", "b")
    write_codex_bundle(a, active)
    write_codex_bundle(b, incoming)
    id_a = profiles.save_profile(active, root)
    id_b = profiles.save_profile(incoming, root)
    active_before = active.read_bytes()

    monkeypatch.setattr(profiles, "app_running", lambda: True)
    with pytest.raises(ValueError, match="ChatGPT"):
        profiles.use_profile(active, root, id_b)
    assert active.read_bytes() == active_before

    monkeypatch.setattr(profiles, "app_running", lambda: False)
    profiles.use_profile(active, root, id_b)
    assert read_codex_bundle(active).raw == b
    profiles.use_profile(active, root, id_a)
    assert read_codex_bundle(active).raw == a
    backups = sorted((root.parent / "backup").glob("*/auth.json"))
    assert [read_codex_bundle(path).raw for path in backups] == [a, b]


@pytest.mark.parametrize(
    "on_path",
    [
        pytest.param(True, id="path"),
        pytest.param(False, id="desktop-cli", marks=pytest.mark.skipif(os.name != "nt", reason="Windows Desktop CLI")),
    ],
)
def test_login_writes_only_to_a_separate_home(tmp_path, monkeypatch, on_path):
    path_bin = tmp_path / "path"
    desktop_bin = tmp_path / "local" / "OpenAI" / "Codex" / "bin" / "version"
    path_bin.mkdir()
    desktop_bin.mkdir(parents=True)
    desktop_cli = desktop_bin / "codex.exe"
    desktop_cli.touch()
    older_cli = desktop_bin.parent / "older" / "codex.exe"
    older_cli.parent.mkdir()
    older_cli.touch()
    os.utime(older_cli, (1_700_000_000, 1_700_000_000))
    path_cli = path_bin / "codex.exe"
    if on_path:
        path_cli.touch()
        path_cli.chmod(0o700)
    monkeypatch.setenv("PATH", str(path_bin))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    current = tmp_path / "existing" / "auth.json"
    existing = {"email": "a@example.com", "tokens": {"access_token": "fixture-a"}}
    write_codex_bundle(existing, current)
    monkeypatch.setenv("CODEX_HOME", str(current.parent))

    def login(args, *, env, check, **options):
        assert args[0] == str(path_cli if on_path else desktop_cli)
        assert args[1:] == ["login", "-c", 'cli_auth_credentials_store="file"']
        assert check
        home = current.parent.__class__(env["CODEX_HOME"])
        assert home != current.parent
        write_codex_bundle(
            {"email": "b@example.com", "tokens": {"access_token": "fixture-b"}},
            home / "auth.json",
        )

    monkeypatch.setattr(profiles.subprocess, "run", login)
    root = tmp_path / "profiles"
    profile = profiles.login_profile(root)
    assert read_codex_bundle(root / profile / "auth.json").email == "b@example.com"
    assert read_codex_bundle(current).raw == existing

def test_restart_order_and_restore_on_launch_failure(tmp_path, monkeypatch):
    active = tmp_path / "active" / "auth.json"
    active.parent.mkdir()
    original = b"{damaged auth"
    active.write_bytes(original)
    root = tmp_path / "profiles"
    incoming = tmp_path / "incoming" / "auth.json"
    write_codex_bundle({"email": "b@example.com", "tokens": {"access_token": "test"}}, incoming)
    bundle = profiles.require_bundle(incoming)
    events = []
    monkeypatch.setattr(profiles, "stop_desktop", lambda: events.append("stop"))
    def launch():
        events.append("open")
        if events.count("open") == 1:
            assert profiles.require_bundle(active).raw == bundle.raw
            raise OSError("simulated launch failure")
        assert active.read_bytes() == original
    monkeypatch.setattr(profiles, "open_desktop", launch)
    with pytest.raises((RuntimeError, OSError)):
        profiles.activate_profile(active, root, bundle)
    assert events == ["stop", "open", "open"]
    assert active.read_bytes() == original
    events.clear()
    monkeypatch.setattr(profiles, "open_desktop", lambda: events.append("open"))
    profiles.activate_profile(active, root, bundle)
    assert events == ["stop", "open"]
    assert profiles.require_bundle(active).raw == bundle.raw
