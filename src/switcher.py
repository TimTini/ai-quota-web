from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path

from src.auth.cursor_db import CursorAuthBundle, write_cursor_auth
from src.store import AccountStore

logger = logging.getLogger("ai_quota_web.switch")


def _cursor_exe() -> Path | None:
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Cursor" / "Cursor.exe"
    if local.is_file():
        return local
    alt = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "cursor" / "Cursor.exe"
    return alt if alt.is_file() else None


def stop_cursor(timeout_seconds: float = 15.0) -> None:
    subprocess.run(
        ["taskkill", "/IM", "Cursor.exe", "/F"],
        capture_output=True,
        text=True,
        check=False,
    )
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Cursor.exe"],
            capture_output=True,
            text=True,
        )
        if "Cursor.exe" not in result.stdout:
            return
        time.sleep(0.4)
    logger.warning("Cursor.exe still listed after taskkill")


def start_cursor() -> None:
    exe = _cursor_exe()
    if exe is None:
        logger.warning("Cursor.exe not found — open Cursor manually after switch")
        return
    subprocess.Popen([str(exe)], cwd=str(exe.parent))


def switch_account(store: AccountStore, account_id: str) -> dict:
    account = store.get(account_id)
    if account is None:
        raise ValueError(f"Unknown account: {account_id}")

    if account.provider == "cursor":
        if not account.access_token:
            raise ValueError(f"No token stored for {account.email}")
        logger.info("Switching Cursor → %s", account.email)
        stop_cursor()
        time.sleep(1.0)
        write_cursor_auth(
            CursorAuthBundle(
                access_token=account.access_token,
                refresh_token=account.refresh_token,
                email=account.email,
            )
        )
        start_cursor()
        return {
            "ok": True,
            "provider": "cursor",
            "id": account.id,
            "email": account.email,
        }

    raise ValueError(f"Unsupported provider: {account.provider}")
