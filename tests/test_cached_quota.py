from src.models import AccountQuota
from src.quota.chatgpt import apply_cached_quota, quota_cache_payload


def test_cached_quota_keeps_percents_and_countdown() -> None:
    live = AccountQuota(
        id="chatgpt:quota-fixture@example.com:ws",
        email="quota-fixture@example.com",
        provider="chatgpt",
        label="a",
        status="ok",
        percent_used=77,
        percent_remaining=23,
        primary_percent_used=77,
        secondary_percent_used=12,
        primary_reset_after_seconds=3600,
        manual_resets_remaining=3,
        secondary_reset_after_seconds=86400,
        updated_at="2026-11-27T13:00:00+07:00",
    )
    cached = quota_cache_payload(live, "2026-11-27T13:00:00+07:00")
    base = AccountQuota(
        id=live.id,
        email=live.email,
        provider="chatgpt",
        label="a",
        status="pending",
    )
    out = apply_cached_quota(
        base,
        cached,
        now_iso="2026-11-27T13:30:00+07:00",
        note="Cached · login Codex lại để cập nhật",
    )
    assert out.status == "stale"
    assert out.cached is True
    assert out.percent_used == 77
    assert out.primary_percent_used == 77
    assert out.secondary_percent_used == 12
    assert out.primary_reset_after_seconds == 1800
    assert out.manual_resets_remaining is None
    assert out.error.startswith("Cached")
