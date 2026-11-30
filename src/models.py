from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Provider = Literal["cursor", "chatgpt"]
Status = Literal["ok", "error", "pending", "stale"]


@dataclass
class StoredAccount:
    id: str
    email: str
    provider: Provider
    label: str
    # Cursor
    access_token: str | None = None
    refresh_token: str | None = None
    # ChatGPT / Codex — path to snapshot under data/auth/
    auth_snapshot: str | None = None
    access_token_chatgpt: str | None = None
    workspace_id: str | None = None
    workspace_title: str | None = None
    plan_type: str | None = None
    # False for legacy rows whose saved session was cleared
    auth_ok: bool = True
    # Last successful quota (kept when OAuth is cleared)
    last_quota: dict[str, Any] | None = None
    updated_at: str | None = None


@dataclass
class AccountQuota:
    id: str
    email: str
    provider: Provider
    label: str
    status: Status
    active: bool = False
    percent_used: int | None = None
    percent_remaining: int | None = None
    used_display: str | None = None
    remaining_display: str | None = None
    limit_display: str | None = None
    cycle_end_display: str | None = None
    error: str | None = None
    total_percent_used: int | None = None
    auto_percent_used: int | None = None
    api_percent_used: int | None = None
    primary_percent_used: int | None = None
    secondary_percent_used: int | None = None
    primary_reset_after_seconds: int | None = None
    secondary_reset_after_seconds: int | None = None
    workspace_id: str | None = None
    workspace_title: str | None = None
    plan_type: str | None = None
    updated_at: str | None = None
    cached: bool = False
    can_switch: bool = True
    manual_resets_remaining: int | None = None


@dataclass
class AppState:
    fetched_at: str | None = None
    accounts: list[AccountQuota] = field(default_factory=list)
    active_cursor_email: str | None = None
    active_chatgpt_email: str | None = None
    active_chatgpt_workspace_id: str | None = None
    active_chatgpt_workspace_title: str | None = None
    switching: bool = False
    last_error: str | None = None
    sync_note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "fetched_at": self.fetched_at,
            "active_cursor_email": self.active_cursor_email,
            "active_chatgpt_email": self.active_chatgpt_email,
            "active_chatgpt_workspace_id": self.active_chatgpt_workspace_id,
            "active_chatgpt_workspace_title": self.active_chatgpt_workspace_title,
            "switching": self.switching,
            "last_error": self.last_error,
            "sync_note": self.sync_note,
            "accounts": [asdict(a) for a in self.accounts],
        }
