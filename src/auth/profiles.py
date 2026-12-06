from __future__ import annotations

import argparse
import csv
import ctypes
import hashlib
import os
from datetime import datetime
from pathlib import Path
import shutil
import subprocess
import sys
import time
from tempfile import NamedTemporaryFile, mkdtemp

from src.auth.codex import CodexAuthBundle, chatgpt_account_id, codex_path, read_codex_bundle, write_codex_bundle
from src.store import DATA_DIR

PROFILES = DATA_DIR / "codex-profiles"
CHATGPT_APP = r"shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App"
_DESKTOP_IMAGES = frozenset({"chatgpt.exe", "codex.exe"})


def require_bundle(path: Path) -> CodexAuthBundle:
    bundle = read_codex_bundle(path)
    if not bundle or not bundle.email or not bundle.access_token:
        raise ValueError(f"File auth không có phiên ChatGPT nhận diện được: {path}")
    return bundle


def save_profile(source: Path, root: Path) -> str:
    return save_bundle(require_bundle(source), root)


def save_bundle(bundle: CodexAuthBundle, root: Path) -> str:
    identity = chatgpt_account_id(bundle.workspace_id, bundle.email)
    profile_id = hashlib.sha256(identity.encode()).hexdigest()[:16]
    target = root / profile_id / "auth.json"
    saved = read_codex_bundle(target)
    if saved is None or saved.raw != bundle.raw:
        write_codex_bundle(bundle.raw, target)
    return profile_id


def app_running() -> bool:
    if os.name != "nt":
        return False
    windows = os.environ.get("SystemRoot")
    if not windows:
        raise ValueError("Không xác định được thư mục Windows để kiểm tra app đang chạy.")
    result = subprocess.run(
        [str(Path(windows) / "System32/tasklist.exe"), "/FO", "CSV", "/NH"],
        check=True, capture_output=True, encoding="utf-8", errors="replace", timeout=10,
    )
    return any(
        row and row[0].lower() in {"chatgpt.exe", "codex.exe"}
        for row in csv.reader(result.stdout.splitlines())
    )


def _windows_path(name: str) -> Path:
    windows = os.environ.get("SystemRoot")
    if not windows:
        raise ValueError("Không xác định được thư mục Windows để thao tác app Desktop.")
    return Path(windows) / "System32" / name


def _windows_root() -> Path:
    windows = os.environ.get("SystemRoot")
    if not windows:
        raise ValueError("Không xác định được thư mục Windows để thao tác app Desktop.")
    return Path(windows)


def _windows_session_id() -> int:
    session = ctypes.c_ulong()
    kernel32 = ctypes.windll.kernel32
    if not kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
        error = ctypes.get_last_error()
        raise OSError(error, "Không xác định được Windows session hiện tại.")
    return int(session.value)


def _desktop_running(session_id: int) -> bool:
    result = subprocess.run(
        [
            str(_windows_path("tasklist.exe")),
            "/FI", f"SESSION eq {session_id}",
            "/FO", "CSV", "/NH",
        ],
        check=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=10,
    )
    return any(
        row and row[0].lower() in _DESKTOP_IMAGES
        for row in csv.reader(result.stdout.splitlines())
    )


def stop_desktop(timeout_seconds: float = 15.0) -> None:
    """Stop only ChatGPT/Codex processes in this Windows session."""
    if os.name != "nt":
        return
    session_id = _windows_session_id()
    for image in ("ChatGPT.exe", "codex.exe"):
        subprocess.run(
            [
                str(_windows_path("taskkill.exe")),
                "/FI", f"SESSION eq {session_id}",
                "/IM", image, "/F",
            ],
            check=False,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
    deadline = time.monotonic() + timeout_seconds
    while _desktop_running(session_id):
        if time.monotonic() >= deadline:
            raise RuntimeError("Không thể đóng ChatGPT Desktop/Codex trong Windows session hiện tại.")
        time.sleep(0.2)


def open_desktop() -> None:
    """Open the installed ChatGPT Desktop app."""
    if os.name != "nt":
        raise ValueError("Cần máy Windows đã cài ChatGPT Desktop.")
    explorer = _windows_root() / "explorer.exe"
    if not explorer.is_file():
        raise OSError(f"Không tìm thấy launcher Windows: {explorer}")
    subprocess.Popen([str(explorer), CHATGPT_APP])


def _backup_current(active: Path, root: Path) -> Path | None:
    if not active.exists():
        return None
    backup_root = root.parent / "backup"
    backup_root.mkdir(parents=True, exist_ok=True)
    prefix = datetime.now().strftime("%Y%m%dT%H%M%S.%f-")
    destination = Path(mkdtemp(prefix=prefix, dir=backup_root)) / "auth.json"
    shutil.copyfile(active, destination)
    return destination


def _restore_bytes(active: Path, original: bytes | None) -> None:
    if original is None:
        active.unlink(missing_ok=True)
        return
    active.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="wb", dir=active.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(original)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(active)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def activate_profile(active: Path, root: Path, bundle: CodexAuthBundle) -> None:
    """Atomically activate a validated bundle and restart ChatGPT on Windows."""
    desktop_attempted = os.name == "nt"
    desktop_stopped = False
    backup = None
    original = None
    replaced = False
    try:
        if desktop_attempted:
            stop_desktop()
            desktop_stopped = True
        backup = _backup_current(active, root)
        original = backup.read_bytes() if backup is not None else None
        write_codex_bundle(bundle.raw, active)
        replaced = True
        written = read_codex_bundle(active)
        if written is None or written.raw != bundle.raw:
            raise ValueError("File auth vừa ghi không khớp với hồ sơ được chọn.")
        if desktop_attempted:
            open_desktop()
    except Exception as exc:
        recovery_error = None
        if replaced:
            try:
                _restore_bytes(active, original)
            except Exception as restore_exc:  # pragma: no cover - filesystem failure path
                recovery_error = restore_exc
        if desktop_stopped:
            try:
                open_desktop()
            except Exception as reopen_exc:  # pragma: no cover - Windows launch failure path
                recovery_error = recovery_error or reopen_exc
        if recovery_error is not None:
            raise RuntimeError("Kích hoạt hồ sơ thất bại và không thể khôi phục hoàn toàn.") from recovery_error
        raise exc


def use_profile(active: Path, root: Path, profile_id: str) -> None:
    target = next((p for p in root.glob("*/auth.json") if p.parent.name == profile_id), None)
    if target is None:
        raise ValueError("Không tìm thấy mã hồ sơ. Dùng lệnh list để xem danh sách.")
    incoming = require_bundle(target)
    if app_running():
        raise ValueError("Hãy thoát ChatGPT Desktop và Codex trước khi đổi file auth. Không cần đăng xuất.")
    if active.exists():
        outgoing = require_bundle(active)
        if outgoing.raw == incoming.raw:
            return
        backup_root = root.parent / "backup"
        backup_root.mkdir(parents=True, exist_ok=True)
        prefix = datetime.now().strftime("%Y%m%dT%H%M%S.%f-")
        destination = Path(mkdtemp(prefix=prefix, dir=backup_root)) / "auth.json"
        write_codex_bundle(outgoing.raw, destination)
        if chatgpt_account_id(outgoing.workspace_id, outgoing.email) != chatgpt_account_id(
            incoming.workspace_id, incoming.email
        ):
            save_profile(active, root)
    if app_running():
        raise ValueError("ChatGPT hoặc Codex vừa mở lại. File auth hiện tại chưa bị thay.")
    write_codex_bundle(incoming.raw, active)
    if require_bundle(active).raw != incoming.raw:
        raise ValueError("File auth vừa ghi đã thay đổi. Hãy kiểm tra phiên và bản sao lưu.")


def login_profile(root: Path) -> str:
    executable = shutil.which("codex.exe") or shutil.which("codex")
    if not executable and os.name == "nt":
        cache = os.environ.get("LOCALAPPDATA")
        if cache:
            candidates = [
                path for path in (Path(cache) / "OpenAI" / "Codex" / "bin").glob("*/codex.exe")
                if path.is_file()
            ]
            executable = str(max(candidates, key=lambda path: path.stat().st_mtime)) if candidates else None
    if not executable:
        raise ValueError("Không tìm thấy lệnh codex login.")
    root.mkdir(parents=True, exist_ok=True)
    home = Path(mkdtemp(prefix="account-", dir=root))
    child_env = {**os.environ, "CODEX_HOME": str(home)}
    if child_env.get("TERM", "").lower() == "dumb":
        child_env.pop("TERM")
    subprocess.run(
        [executable, "login", "-c", 'cli_auth_credentials_store="file"'],
        env=child_env, check=True, timeout=300,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    require_bundle(home / "auth.json")
    return home.name


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Lưu và đổi auth.json ChatGPT/Codex cục bộ.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("save", help="Lưu phiên đang dùng vào một hồ sơ riêng.")
    commands.add_parser("login", help="Đăng nhập vào thư mục riêng để tạo auth.json.")
    commands.add_parser("list", help="Liệt kê mã hồ sơ, email và workspace.")
    use = commands.add_parser("use", help="Sao lưu phiên hiện tại rồi dùng hồ sơ đã lưu.")
    use.add_argument("profile_id")
    args = parser.parse_args()
    try:
        if args.command == "save":
            print(save_profile(codex_path(), PROFILES))
        elif args.command == "login":
            print(login_profile(PROFILES))
        elif args.command == "use":
            use_profile(codex_path(), PROFILES, args.profile_id)
            print("Đã đặt file auth của hồ sơ đã chọn. Mở lại ChatGPT để kiểm tra workspace.")
        else:
            for path in sorted(PROFILES.glob("*/auth.json")):
                bundle = read_codex_bundle(path)
                if bundle and bundle.email and bundle.access_token:
                    print(f"{path.parent.name}  {bundle.email}  {bundle.workspace_id or 'default'}  {bundle.plan_type or ''}")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
