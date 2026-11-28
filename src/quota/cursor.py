from __future__ import annotations

from datetime import datetime, timezone

import httpx

from src.auth.safe_storage import resolve_cursor_secret
from src.models import AccountQuota, StoredAccount

CURSOR_USAGE_URL = (
    "https://api2.cursor.sh/aiserver.v1.DashboardService/GetCurrentPeriodUsage"
)


def _clamp(value: object) -> int | None:
    if value is None or value == "":
        return None
    return max(0, min(100, int(round(float(value)))))


def _cycle_end_display(ms_value: str | int | None) -> str | None:
    if ms_value is None or ms_value == "":
        return None
    dt = datetime.fromtimestamp(int(ms_value) / 1000, tz=timezone.utc)
    return f"reset {dt.strftime('%d/%m')}"


def fetch_cursor_quota(
    account: StoredAccount, client: httpx.Client, now_iso: str, *, active: bool
) -> AccountQuota:
    base = AccountQuota(
        id=account.id,
        email=account.email,
        provider="cursor",
        label=account.label,
        status="pending",
        active=active,
        updated_at=now_iso,
    )
    if not account.access_token:
        base.status = "error"
        base.error = "Missing Cursor token"
        return base
    try:
        bearer = resolve_cursor_secret(account.access_token)
    except Exception as exc:  # noqa: BLE001
        base.status = "error"
        base.error = f"Cannot decrypt token — {exc}"[:200]
        return base
    if not bearer:
        base.status = "error"
        base.error = "Missing Cursor token"
        return base
    try:
        response = client.post(
            CURSOR_USAGE_URL,
            headers={
                "Authorization": f"Bearer {bearer}",
                "Content-Type": "application/json",
                "Connect-Protocol-Version": "1",
            },
            json={},
            timeout=30.0,
        )
        if response.status_code in (401, 403):
            base.status = "error"
            base.error = "Token expired — re-login in Cursor"
            return base
        response.raise_for_status()
        payload = response.json()
        plan = payload.get("planUsage") or {}
        limit = int(plan.get("limit") or 0)
        total = _clamp(plan.get("totalPercentUsed") or payload.get("totalPercentUsed"))
        auto = _clamp(plan.get("autoPercentUsed") or payload.get("autoPercentUsed"))
        api = _clamp(plan.get("apiPercentUsed") or payload.get("apiPercentUsed"))
        if total is None and limit > 0:
            included = int(plan.get("includedSpend") or 0)
            total = max(0, min(100, int(round(included / limit * 100))))
        base.status = "ok"
        base.percent_used = total
        base.percent_remaining = None if total is None else 100 - total
        base.used_display = None if total is None else f"Total {total}%"
        parts = []
        if auto is not None:
            parts.append(f"Auto {auto}%")
        if api is not None:
            parts.append(f"API {api}%")
        base.remaining_display = " · ".join(parts) if parts else None
        base.limit_display = f"${limit // 100}" if limit else None
        base.cycle_end_display = _cycle_end_display(payload.get("billingCycleEnd"))
        base.total_percent_used = total
        base.auto_percent_used = auto
        base.api_percent_used = api
        return base
    except Exception as exc:  # noqa: BLE001
        base.status = "error"
        base.error = str(exc)[:200]
        return base
