from __future__ import annotations

import json
import threading
from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from src.auth.codex import chatgpt_account_id, write_codex_bundle
from src.models import StoredAccount

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
ACCOUNTS_PATH = DATA_DIR / "accounts.json"
AUTH_DIR = DATA_DIR / "auth"
QUOTA_CACHE = DATA_DIR / "quota.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _chatgpt_label(email: str, workspace_title: str | None, plan_type: str | None) -> str:
    local = email.split("@")[0]
    workspace = workspace_title or (plan_type.title() if plan_type else "Workspace")
    return f"{local} · {workspace}"


class AccountStore:
    def __init__(self, path: Path = ACCOUNTS_PATH) -> None:
        self.path = path
        self.lock = threading.RLock()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        AUTH_DIR.mkdir(parents=True, exist_ok=True)

    def _load_unlocked(self) -> list[StoredAccount]:
        if not self.path.is_file():
            return []
        data = json.loads(self.path.read_text(encoding="utf-8"))
        accounts: list[StoredAccount] = []
        for item in data.get("accounts", []):
            accounts.append(
                StoredAccount(
                    id=str(item["id"]),
                    email=str(item["email"]).strip().lower(),
                    provider=item["provider"],
                    label=str(item.get("label") or item["email"]),
                    access_token=item.get("access_token"),
                    refresh_token=item.get("refresh_token"),
                    auth_snapshot=item.get("auth_snapshot"),
                    access_token_chatgpt=item.get("access_token_chatgpt"),
                    workspace_id=item.get("workspace_id"),
                    workspace_title=item.get("workspace_title"),
                    plan_type=item.get("plan_type"),
                    auth_ok=bool(item.get("auth_ok", True)),
                    last_quota=item.get("last_quota"),
                    updated_at=item.get("updated_at"),
                )
            )
        return self._migrate_chatgpt_ids(accounts)

    def _migrate_chatgpt_ids(self, accounts: list[StoredAccount]) -> list[StoredAccount]:
        """Upgrade legacy chatgpt:email ids → chatgpt:email:workspace_id."""
        changed = False
        out: list[StoredAccount] = []
        seen: set[str] = set()
        for account in accounts:
            if account.provider != "chatgpt":
                out.append(account)
                continue
            ws = account.workspace_id
            if not ws and account.access_token_chatgpt:
                from src.auth.codex import _decode_jwt, _workspace_from_claims

                claims = _decode_jwt(account.access_token_chatgpt)
                ws, title, plan, _org = _workspace_from_claims(claims)
                if ws and not account.workspace_id:
                    account.workspace_id = ws
                    changed = True
                if title and not account.workspace_title:
                    account.workspace_title = title
                    changed = True
                if plan and not account.plan_type:
                    account.plan_type = plan
                    changed = True
            if not ws and account.id.startswith("chatgpt:") and account.id.count(":") >= 2:
                ws = account.id.split(":", 2)[2]
                account.workspace_id = ws
                changed = True
            new_id = chatgpt_account_id(ws, account.email)
            if account.id != new_id:
                account.id = new_id
                account.label = _chatgpt_label(
                    account.email, account.workspace_title, account.plan_type
                )
                changed = True
            if account.id in seen:
                continue
            seen.add(account.id)
            out.append(account)
        if changed:
            self._save_unlocked(out)
        return out

    def _save_unlocked(self, accounts: list[StoredAccount]) -> None:
        payload = {
            "updated_at": _now(),
            "accounts": [asdict(a) for a in accounts],
        }
        self.path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def list_accounts(self) -> list[StoredAccount]:
        with self.lock:
            return self._load_unlocked()

    def get(self, account_id: str) -> StoredAccount | None:
        with self.lock:
            for account in self._load_unlocked():
                if account.id == account_id:
                    return account
        return None

    def upsert_cursor(
        self,
        *,
        email: str,
        access_token: str,
        refresh_token: str | None,
    ) -> tuple[StoredAccount, bool]:
        email_n = email.strip().lower()
        account_id = f"cursor:{email_n}"
        with self.lock:
            accounts = self._load_unlocked()
            for account in accounts:
                if account.provider == "cursor" and account.email == email_n:
                    changed = (
                        account.access_token != access_token
                        or account.refresh_token != refresh_token
                    )
                    account.access_token = access_token
                    account.refresh_token = refresh_token
                    account.updated_at = _now()
                    if changed:
                        self._save_unlocked(accounts)
                    return account, False
            created = StoredAccount(
                id=account_id,
                email=email_n,
                provider="cursor",
                label=email_n.split("@")[0],
                access_token=access_token,
                refresh_token=refresh_token,
                updated_at=_now(),
            )
            accounts.append(created)
            self._save_unlocked(accounts)
            return created, True

    def upsert_chatgpt(
        self,
        *,
        email: str,
        access_token: str | None,
        raw_auth: dict | None,
        workspace_id: str | None,
        workspace_title: str | None = None,
        plan_type: str | None = None,
    ) -> tuple[StoredAccount, bool]:
        email_n = email.strip().lower()
        ws = (workspace_id or "default").strip()
        account_id = chatgpt_account_id(ws, email_n)
        snap_name = f"chatgpt_{sha256(account_id.encode()).hexdigest()}.json"
        snap_path = AUTH_DIR / snap_name
        label = _chatgpt_label(email_n, workspace_title, plan_type)
        with self.lock:
            snapshot = None
            if raw_auth is not None:
                payload = json.dumps(raw_auth, ensure_ascii=False, indent=2) + "\n"
                if not snap_path.is_file() or snap_path.read_text(encoding="utf-8") != payload:
                    write_codex_bundle(raw_auth, snap_path)
                snapshot = str(snap_path)
            accounts = self._load_unlocked()
            for account in accounts:
                same_workspace = (
                    account.provider == "chatgpt"
                    and account.email == email_n
                    and (account.workspace_id or "default") == ws
                )
                legacy = (
                    account.provider == "chatgpt"
                    and account.email == email_n
                    and not account.workspace_id
                    and account.id == f"chatgpt:{email_n}"
                )
                if not (same_workspace or legacy):
                    continue
                workspace_title = workspace_title or account.workspace_title
                plan_type = plan_type or account.plan_type
                label = _chatgpt_label(email_n, workspace_title, plan_type)
                if (
                    account.id == account_id
                    and account.workspace_id == ws
                    and account.workspace_title == workspace_title
                    and account.plan_type == plan_type
                    and account.label == label
                    and (snapshot is None or (
                        account.auth_ok
                        and account.auth_snapshot == snapshot
                        and account.access_token_chatgpt == access_token
                    ))
                ):
                    return account, False
                account.id = account_id
                if snapshot is not None:
                    account.access_token_chatgpt = access_token
                    account.auth_snapshot = snapshot
                    account.auth_ok = True
                account.workspace_id = ws
                account.workspace_title = workspace_title
                account.plan_type = plan_type
                account.label = label
                account.updated_at = _now()
                self._save_unlocked(accounts)
                return account, False
            created = StoredAccount(
                id=account_id,
                email=email_n,
                provider="chatgpt",
                label=label,
                access_token_chatgpt=access_token,
                auth_snapshot=snapshot,
                workspace_id=ws,
                workspace_title=workspace_title,
                plan_type=plan_type,
                auth_ok=True,
                updated_at=_now(),
            )
            accounts.append(created)
            self._save_unlocked(accounts)
            return created, True

    def save_last_quota(self, account_id: str, quota: dict) -> None:
        with self.lock:
            accounts = self._load_unlocked()
            for account in accounts:
                if account.id != account_id:
                    continue
                account.last_quota = quota
                account.updated_at = _now()
                self._save_unlocked(accounts)
                return

    def backfill_last_quota_from_cache(self) -> int:
        """Seed last_quota from data/quota.json when missing (one-time recovery)."""
        if not QUOTA_CACHE.is_file():
            return 0
        try:
            payload = json.loads(QUOTA_CACHE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        by_id = {
            str(item.get("id")): item
            for item in payload.get("accounts") or []
            if item.get("id") and item.get("provider") == "chatgpt"
        }
        if not by_id:
            return 0
        filled = 0
        with self.lock:
            accounts = self._load_unlocked()
            changed = False
            for account in accounts:
                if account.provider != "chatgpt" or account.last_quota:
                    continue
                item = by_id.get(account.id)
                if not item or item.get("percent_used") is None:
                    continue
                account.last_quota = {
                    "percent_used": item.get("percent_used"),
                    "percent_remaining": item.get("percent_remaining"),
                    "primary_percent_used": item.get("primary_percent_used"),
                    "secondary_percent_used": item.get("secondary_percent_used"),
                    "primary_reset_at": None,
                    "secondary_reset_at": None,
                    "cycle_end_display": item.get("cycle_end_display"),
                    "workspace_id": item.get("workspace_id"),
                    "workspace_title": item.get("workspace_title"),
                    "plan_type": item.get("plan_type"),
                    "fetched_at": payload.get("fetched_at"),
                }
                filled += 1
                changed = True
            if changed:
                self._save_unlocked(accounts)
        return filled
