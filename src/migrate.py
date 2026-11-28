from __future__ import annotations

import json
import logging
from pathlib import Path

from src.store import AccountStore

logger = logging.getLogger("ai_quota_web.migrate")

BRIDGE_CONFIG = Path(__file__).resolve().parents[2] / "ai-quota-bridge" / "config.json"


def import_bridge_accounts(store: AccountStore, bridge_path: Path = BRIDGE_CONFIG) -> int:
    """Seed Cursor tokens from sibling ai-quota-bridge config (email-keyed)."""
    if not bridge_path.is_file():
        return 0
    try:
        data = json.loads(bridge_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    imported = 0
    for item in data.get("accounts") or []:
        if item.get("provider") != "cursor":
            continue
        email = (item.get("email") or "").strip().lower()
        token = item.get("token")
        if not email or not token:
            continue
        existing = store.get(f"cursor:{email}")
        if existing and existing.access_token:
            continue
        store.upsert_cursor(
            email=email,
            access_token=str(token),
            refresh_token=item.get("refresh_token"),
        )
        imported += 1
        logger.info("Imported Cursor %s from bridge config", email)
    return imported
