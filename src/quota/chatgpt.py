from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from src.models import AccountQuota, StoredAccount

USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"


def _clamp(value: object) -> int | None:
    if value is None or value == "":
        return None
    return max(0, min(100, int(round(float(value)))))


def _token_from_account(account: StoredAccount) -> str | None:
    if account.access_token_chatgpt:
        return account.access_token_chatgpt
    if not account.auth_snapshot:
        return None
    path = Path(account.auth_snapshot)
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        tokens = raw.get("tokens") or {}
        token = tokens.get("access_token")
        return str(token) if token else None
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def _parse_now(now_iso: str) -> datetime:
    try:
        return datetime.fromisoformat(now_iso)
    except ValueError:
        return datetime.now(timezone.utc)


def _absolute_reset(now: datetime, seconds: int | None) -> str | None:
    if seconds is None:
        return None
    return (now + timedelta(seconds=seconds)).isoformat()


def _seconds_until(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    try:
        target = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if target.tzinfo is None and now.tzinfo is not None:
        target = target.replace(tzinfo=now.tzinfo)
    return max(0, int((target - now).total_seconds()))


def _manual_resets_remaining(payload: dict, usage: dict) -> int | None:
    for source in (usage, payload):
        credits = source.get("rate_limit_reset_credits")
        if not isinstance(credits, dict) or "available_count" not in credits:
            continue
        value = credits["available_count"]
        return value if type(value) is int and value >= 0 else None
    return None


def quota_cache_payload(quota: AccountQuota, now_iso: str) -> dict:
    now = _parse_now(now_iso)
    return {
        "percent_used": quota.percent_used,
        "percent_remaining": quota.percent_remaining,
        "primary_percent_used": quota.primary_percent_used,
        "secondary_percent_used": quota.secondary_percent_used,
        "primary_reset_at": _absolute_reset(now, quota.primary_reset_after_seconds),
        "secondary_reset_at": _absolute_reset(now, quota.secondary_reset_after_seconds),
        "cycle_end_display": quota.cycle_end_display,
        "workspace_id": quota.workspace_id,
        "workspace_title": quota.workspace_title,
        "plan_type": quota.plan_type,
        "fetched_at": quota.updated_at or now_iso,
    }


def apply_cached_quota(
    base: AccountQuota,
    cached: dict | None,
    *,
    now_iso: str,
    note: str,
) -> AccountQuota:
    if not cached or cached.get("percent_used") is None:
        base.status = "error"
        base.error = note
        return base
    now = _parse_now(now_iso)
    primary = _clamp(cached.get("primary_percent_used"))
    secondary = _clamp(cached.get("secondary_percent_used"))
    percent = _clamp(cached.get("percent_used"))
    if percent is None:
        percent = primary
    base.status = "stale"
    base.cached = True
    base.percent_used = percent
    base.percent_remaining = (
        _clamp(cached.get("percent_remaining"))
        if cached.get("percent_remaining") is not None
        else (None if percent is None else 100 - percent)
    )
    base.primary_percent_used = primary
    base.secondary_percent_used = secondary
    base.primary_reset_after_seconds = _seconds_until(
        cached.get("primary_reset_at"), now
    )
    base.secondary_reset_after_seconds = _seconds_until(
        cached.get("secondary_reset_at"), now
    )
    base.cycle_end_display = cached.get("cycle_end_display")
    if cached.get("workspace_id"):
        base.workspace_id = str(cached["workspace_id"])
    if cached.get("workspace_title"):
        base.workspace_title = str(cached["workspace_title"])
    if cached.get("plan_type"):
        base.plan_type = str(cached["plan_type"])
    base.used_display = None if percent is None else f"{percent}% used"
    base.remaining_display = (
        None if base.percent_remaining is None else f"{base.percent_remaining}% left"
    )
    base.limit_display = "100%"
    base.updated_at = str(cached.get("fetched_at") or now_iso)
    base.error = note
    return base


def request_usage(
    client: httpx.Client, token: str, workspace: str | None, *, timeout: float = 30.0
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    if workspace and workspace != "default":
        headers["ChatGPT-Account-ID"] = workspace
    return client.get(USAGE_URL, headers=headers, timeout=timeout)


def fetch_chatgpt_quota(
    account: StoredAccount, client: httpx.Client, now_iso: str, *, active: bool
) -> AccountQuota:
    base = AccountQuota(
        id=account.id,
        email=account.email,
        provider="chatgpt",
        label=account.label,
        status="pending",
        active=active,
        workspace_id=account.workspace_id,
        workspace_title=account.workspace_title,
        plan_type=account.plan_type,
        updated_at=now_iso,
    )
    reauth_note = "Cached · login Codex lại để cập nhật"
    if not account.auth_ok:
        return apply_cached_quota(
            base, account.last_quota, now_iso=now_iso, note=reauth_note
        )
    token = _token_from_account(account)
    if not token:
        return apply_cached_quota(
            base,
            account.last_quota,
            now_iso=now_iso,
            note="Cached · login Codex lại để khôi phục nick này",
        )
    try:
        response = request_usage(client, token, account.workspace_id)
        if response.status_code in (401, 403):
            detail = ""
            try:
                detail = str(response.json().get("error", {}).get("message") or "")
            except Exception:  # noqa: BLE001
                detail = response.text[:120]
            note = (
                reauth_note
                if "invalidated" in detail.lower()
                else "Cached · token hết hạn — login Codex lại"
            )
            return apply_cached_quota(
                base, account.last_quota, now_iso=now_iso, note=note
            )
        response.raise_for_status()
        payload = response.json()
        usage = payload.get("usage") or payload
        rate = usage.get("rate_limit") or payload.get("rate_limit") or {}
        primary = rate.get("primary_window") or {}
        secondary = rate.get("secondary_window") or {}
        primary_pct = _clamp(primary.get("used_percent"))
        secondary_pct = _clamp(secondary.get("used_percent"))
        if primary_pct is None:
            raise ValueError("Missing primary_window.used_percent")

        def reset_secs(window: dict) -> int | None:
            raw = window.get("reset_after_seconds")
            if raw is None or raw == "":
                return None
            try:
                return max(0, int(raw))
            except (TypeError, ValueError):
                return None

        primary_reset = reset_secs(primary)
        secondary_reset = reset_secs(secondary)
        manual_resets = _manual_resets_remaining(payload, usage)
        now = _parse_now(now_iso)
        footer = secondary_reset if secondary_reset is not None else primary_reset
        cycle = None
        if footer is not None:
            end = now + timedelta(seconds=footer)
            cycle = f"reset {end.strftime('%d/%m')}"

        email = account.email
        wham_email = payload.get("email") or usage.get("email")
        if wham_email:
            email = str(wham_email).strip().lower()

        wham_account = payload.get("account_id") or usage.get("account_id")
        if isinstance(wham_account, str) and wham_account.strip():
            base.workspace_id = wham_account.strip()
        wham_plan = payload.get("plan_type") or usage.get("plan_type")
        if isinstance(wham_plan, str) and wham_plan.strip():
            base.plan_type = wham_plan.strip().lower()

        base.status = "ok"
        base.email = email
        base.percent_used = primary_pct
        base.percent_remaining = 100 - primary_pct
        base.used_display = f"{primary_pct}% used"
        base.remaining_display = f"{100 - primary_pct}% left"
        base.limit_display = "100%"
        base.cycle_end_display = cycle
        base.primary_percent_used = primary_pct
        base.secondary_percent_used = secondary_pct
        base.primary_reset_after_seconds = primary_reset
        base.secondary_reset_after_seconds = secondary_reset
        base.manual_resets_remaining = manual_resets
        return base
    except Exception as exc:  # noqa: BLE001
        return apply_cached_quota(
            base,
            account.last_quota,
            now_iso=now_iso,
            note=f"Cached · {str(exc)[:120]}",
        )
