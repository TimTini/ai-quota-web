from pathlib import Path

from src.auth.codex import chatgpt_account_id
from src.store import AccountStore


def test_chatgpt_keyed_by_email_and_workspace(tmp_path: Path) -> None:
    store = AccountStore(tmp_path / "accounts.json")
    a1, c1 = store.upsert_chatgpt(
        email="user@example.com",
        access_token="tok-personal",
        raw_auth={"tokens": {"access_token": "tok-personal"}},
        workspace_id="ws-personal",
        workspace_title="Personal",
        plan_type="plus",
    )
    a2, c2 = store.upsert_chatgpt(
        email="user@example.com",
        access_token="tok-team",
        raw_auth={"tokens": {"access_token": "tok-team"}},
        workspace_id="ws-team",
        workspace_title="Acme Team",
        plan_type="team",
    )
    a1b, c1b = store.upsert_chatgpt(
        email="user@example.com",
        access_token="tok-personal-2",
        raw_auth={"tokens": {"access_token": "tok-personal-2"}},
        workspace_id="ws-personal",
        workspace_title="Personal",
        plan_type="plus",
    )
    assert c1 is True and c2 is True and c1b is False
    assert a1.id == chatgpt_account_id("ws-personal", "user@example.com")
    assert a2.id == chatgpt_account_id("ws-team", "user@example.com")
    assert a1b.id == a1.id
    accounts = store.list_accounts()
    assert len(accounts) == 2
    personal = store.get(a1.id)
    assert personal is not None
    assert personal.access_token_chatgpt == "tok-personal-2"
    assert personal.workspace_title == "Personal"
