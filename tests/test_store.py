from pathlib import Path

from src.store import AccountStore


def test_upsert_cursor_by_email(tmp_path: Path) -> None:
    store = AccountStore(tmp_path / "accounts.json")
    a1, created1 = store.upsert_cursor(
        email="quota-fixture@example.com",
        access_token="tok-a",
        refresh_token="ref-a",
    )
    a2, created2 = store.upsert_cursor(
        email="quota-fixture@example.com",
        access_token="tok-b",
        refresh_token="ref-b",
    )
    assert created1 is True
    assert created2 is False
    assert a1.id == a2.id == "cursor:quota-fixture@example.com"
    assert store.get(a2.id).access_token == "tok-b"
    assert len(store.list_accounts()) == 1
