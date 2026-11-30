import httpx
import pytest

from src.models import StoredAccount
from src.quota.chatgpt import fetch_chatgpt_quota


@pytest.mark.parametrize(
    ("credits", "expected"),
    [
        ({"available_count": 0}, 0),
        ({"available_count": 3}, 3),
        (None, None),
        ({"available_count": True}, None),
        ({"available_count": -1}, None),
        ({"available_count": "3"}, None),
    ],
)
def test_manual_resets_remaining_is_strict(credits, expected, monkeypatch):
    payload = {"rate_limit": {"primary_window": {"used_percent": 12}}}
    if credits is not None:
        payload["rate_limit_reset_credits"] = credits

    def usage(*args, **kwargs):
        return httpx.Response(
            200,
            json=payload,
            request=httpx.Request("GET", "https://example.invalid"),
        )

    monkeypatch.setattr("src.quota.chatgpt.request_usage", usage)
    account = StoredAccount(
        id="chatgpt:quota-fixture@example.com:ws",
        email="quota-fixture@example.com",
        provider="chatgpt",
        label="fixture",
        access_token_chatgpt="token",
        workspace_id="ws",
    )

    quota = fetch_chatgpt_quota(
        account,
        httpx.Client(),
        "2026-11-30T12:00:00+07:00",
        active=False,
    )

    assert quota.status == "ok"
    assert quota.manual_resets_remaining == expected
