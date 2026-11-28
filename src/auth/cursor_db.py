from __future__ import annotations

import os
import sqlite3
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DB = (
    Path(os.environ.get("APPDATA", ""))
    / "Cursor"
    / "User"
    / "globalStorage"
    / "state.vscdb"
)

KEY_ACCESS = "cursorAuth/accessToken"
KEY_REFRESH = "cursorAuth/refreshToken"
KEY_EMAIL = "cursorAuth/cachedEmail"


@dataclass
class CursorAuthBundle:
    access_token: str
    refresh_token: str | None = None
    email: str | None = None


def read_cursor_auth(db_path: Path = DEFAULT_DB) -> CursorAuthBundle:
    if not db_path.is_file():
        raise FileNotFoundError(f"Cursor DB not found: {db_path}")
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    try:

        def get(key: str) -> str | None:
            row = conn.execute(
                "SELECT value FROM ItemTable WHERE key = ?", (key,)
            ).fetchone()
            if not row or row[0] is None:
                return None
            return str(row[0])

        access = get(KEY_ACCESS)
        if not access:
            raise KeyError(f"Missing {KEY_ACCESS}")
        return CursorAuthBundle(
            access_token=access,
            refresh_token=get(KEY_REFRESH),
            email=(get(KEY_EMAIL) or "").strip().lower() or None,
        )
    finally:
        conn.close()


def write_cursor_auth(bundle: CursorAuthBundle, db_path: Path = DEFAULT_DB) -> None:
    if not db_path.is_file():
        raise FileNotFoundError(f"Cursor DB not found: {db_path}")
    if not bundle.access_token:
        raise ValueError("access_token is required")

    conn = sqlite3.connect(str(db_path))
    try:

        def upsert(key: str, value: str) -> None:
            exists = conn.execute(
                "SELECT 1 FROM ItemTable WHERE key = ?", (key,)
            ).fetchone()
            if exists:
                conn.execute(
                    "UPDATE ItemTable SET value = ? WHERE key = ?",
                    (value, key),
                )
            else:
                conn.execute(
                    "INSERT INTO ItemTable (key, value) VALUES (?, ?)",
                    (key, value),
                )

        upsert(KEY_ACCESS, bundle.access_token)
        if bundle.refresh_token:
            upsert(KEY_REFRESH, bundle.refresh_token)
        if bundle.email:
            upsert(KEY_EMAIL, bundle.email)
        conn.commit()
    finally:
        conn.close()
