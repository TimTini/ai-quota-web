from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx

from src.auth.codex import CodexAuthBundle, chatgpt_account_id, codex_path, read_codex_bundle
from src.auth.cursor_db import DEFAULT_DB, read_cursor_auth
from src.auth.safe_storage import resolve_cursor_secret
from src.models import AppState, StoredAccount
from src.quota.chatgpt import fetch_chatgpt_quota, quota_cache_payload, request_usage
from src.quota.cursor import fetch_cursor_quota
from src.migrate import import_bridge_accounts
from src.store import AccountStore, DATA_DIR, QUOTA_CACHE
from src.auth.profiles import activate_profile, save_bundle
from src.switcher import switch_account

logger = logging.getLogger("ai_quota_web.service")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _file_mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


class ReauthRequired(ValueError):
    pass


class QuotaService:
    def __init__(
        self,
        store: AccountStore | None = None,
        *,
        poll_seconds: float = 120.0,
        watch_seconds: float = 4.0,
        profiles_dir: Path = DATA_DIR / "codex-profiles",
    ) -> None:
        self.store = store or AccountStore()
        self.poll_seconds = poll_seconds
        self.watch_seconds = watch_seconds
        self.profiles_dir = profiles_dir
        self._chatgpt_profiles: dict[str, tuple[Path, CodexAuthBundle]] = {}
        self.state = AppState()
        self.lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._stop = threading.Event()
        self._cursor_mtime: float | None = None
        self._codex_mtimes: dict[Path, float | None] = {}

    def snapshot(self) -> dict:
        with self.lock:
            return self.state.to_dict()

    def sync_auth(self) -> dict:
        """Sync live auth into store. Return notes + whether quota must refresh."""
        notes: list[str] = []
        created_ids: list[str] = []
        active_changed = False

        with self.lock:
            prev_cursor = self.state.active_cursor_email
            prev_cg_email = self.state.active_chatgpt_email
            prev_cg_ws = self.state.active_chatgpt_workspace_id
            snapshot_ids = {a.id for a in self.state.accounts}

        try:
            bundle = read_cursor_auth()
            email = bundle.email
            if not email:
                notes.append("Cursor logged in but cachedEmail empty")
            else:
                account, created = self.store.upsert_cursor(
                    email=email,
                    access_token=bundle.access_token,
                    refresh_token=bundle.refresh_token,
                )
                notes.append(
                    f"{'Added' if created else 'Updated'} Cursor {email}"
                )
                if created:
                    created_ids.append(account.id)
            with self.lock:
                if self.state.active_cursor_email != email:
                    active_changed = True
                self.state.active_cursor_email = email
        except (FileNotFoundError, KeyError, OSError) as exc:
            logger.debug("Cursor auth sync skipped: %s", exc)

        try:
            with self.lock:
                created_ids.extend(self._sync_chatgpt_profiles())
        except OSError as exc:
            logger.debug("Codex auth sync skipped: %s", exc)

        store_ids = {a.id for a in self.store.list_accounts()}
        missing_from_snapshot = bool(store_ids - snapshot_ids)
        needs_quota_refresh = bool(
            created_ids or active_changed or missing_from_snapshot
        )
        # Also refresh when live identity differs from what we last used for flags
        if prev_cursor != self.state.active_cursor_email:
            needs_quota_refresh = True
        if (
            prev_cg_email != self.state.active_chatgpt_email
            or prev_cg_ws != self.state.active_chatgpt_workspace_id
        ):
            needs_quota_refresh = True

        with self.lock:
            self.state.sync_note = "; ".join(notes) if notes else None
        return {
            "notes": notes,
            "created_ids": created_ids,
            "needs_quota_refresh": needs_quota_refresh,
        }

    def _sync_chatgpt_profiles(self) -> list[str]:
        default = codex_path()
        profiles: dict[str, tuple[Path, CodexAuthBundle]] = {}
        created_ids: list[str] = []
        default_account = None
        auth_files = sorted(self.profiles_dir.glob("*/auth.json"), key=lambda path: _file_mtime(path) or 0)
        for path in [*auth_files, default]:
            bundle = read_codex_bundle(path)
            if not bundle or not bundle.email or not bundle.access_token:
                continue
            account, created = self.store.upsert_chatgpt(
                email=bundle.email,
                access_token=None,
                raw_auth=None,
                workspace_id=bundle.workspace_id,
                workspace_title=bundle.workspace_title,
                plan_type=bundle.plan_type,
            )
            if created:
                created_ids.append(account.id)
            if path == default:
                default_account = account
                profile_id = save_bundle(bundle, self.profiles_dir)
                path = self.profiles_dir / profile_id / "auth.json"
            profiles[account.id] = (path, bundle)

        self._chatgpt_profiles = profiles
        self._set_chatgpt_active(default_account)
        return created_ids

    def _set_chatgpt_active(self, account: StoredAccount | None) -> None:
        self.state.active_chatgpt_email = account.email if account else None
        self.state.active_chatgpt_workspace_id = account.workspace_id if account else None
        self.state.active_chatgpt_workspace_title = (
            (account.workspace_title or account.plan_type) if account else None
        )
        self._update_chatgpt_active_flags()

    def _update_chatgpt_active_flags(self) -> None:
        active_id = None
        if self.state.active_chatgpt_email:
            active_id = chatgpt_account_id(
                self.state.active_chatgpt_workspace_id, self.state.active_chatgpt_email
            )
        for account in self.state.accounts:
            if account.provider == "chatgpt":
                account.active = account.id == active_id

    def refresh_quotas(self) -> None:
        with self._refresh_lock:
            self._refresh_quotas()

    def _refresh_quotas(self) -> None:
        try:
            imported = import_bridge_accounts(self.store)
            if imported:
                logger.info("Seeded %s account(s) from ai-quota-bridge", imported)
        except Exception:  # noqa: BLE001
            logger.debug("Bridge import skipped", exc_info=True)
        try:
            filled = self.store.backfill_last_quota_from_cache()
            if filled:
                logger.info("Backfilled last_quota for %s ChatGPT account(s)", filled)
        except Exception:  # noqa: BLE001
            logger.debug("last_quota backfill skipped", exc_info=True)
        self.sync_auth()
        accounts = self.store.list_accounts()
        now = _now()
        with self.lock:
            active_cursor = self.state.active_cursor_email
            profiles = self._chatgpt_profiles

        results = []
        with httpx.Client() as client:
            for account in accounts:
                if account.provider == "cursor":
                    active = bool(
                        active_cursor and account.email == active_cursor
                    )
                    if not active and account.access_token:
                        try:
                            current = read_cursor_auth().access_token
                            plain_cur = resolve_cursor_secret(current)
                            plain_acc = resolve_cursor_secret(account.access_token)
                            active = plain_cur == plain_acc
                        except Exception:  # noqa: BLE001
                            active = False
                    results.append(
                        fetch_cursor_quota(
                            account, client, now, active=active
                        )
                    )
                elif account.provider == "chatgpt":
                    profile = profiles.get(account.id)
                    live_account = replace(
                        account,
                        auth_snapshot=None,
                        auth_ok=profile is not None,
                        access_token_chatgpt=profile[1].access_token if profile else None,
                    )
                    quota = fetch_chatgpt_quota(live_account, client, now, active=False)
                    quota.can_switch = profile is not None
                    if quota.status == "ok":
                        self.store.save_last_quota(
                            account.id, quota_cache_payload(quota, now)
                        )
                    results.append(quota)

        # Cursor first, then ChatGPT; within group by email + workspace
        results.sort(
            key=lambda a: (
                0 if a.provider == "cursor" else 1,
                a.email,
                a.workspace_title or a.workspace_id or "",
            )
        )
        with self.lock:
            self.state.accounts = results
            self._update_chatgpt_active_flags()
            self.state.fetched_at = now
            self.state.last_error = None
        try:
            QUOTA_CACHE.write_text(
                json.dumps(self.snapshot(), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass

    def switch(self, account_id: str, *, login_bundle: CodexAuthBundle | None = None) -> dict:
        with self.lock:
            if self.state.switching:
                raise RuntimeError("Switch already in progress")
            self.state.switching = True
        try:
            account = self.store.get(account_id)
            if account and account.provider == "chatgpt":
                with self.lock:
                    self._sync_chatgpt_profiles()
                    profile = self._chatgpt_profiles.get(account.id)
                    bundle = login_bundle or (profile[1] if profile else None)
                if not bundle or not bundle.access_token:
                    raise ReauthRequired("File phiên bị thiếu hoặc không đọc được.")
                if chatgpt_account_id(bundle.workspace_id, bundle.email) != account.id:
                    raise ValueError("Bạn đã đăng nhập email hoặc workspace khác. Phiên đang dùng vẫn được giữ.")
                try:
                    with httpx.Client() as client:
                        response = request_usage(client, bundle.access_token, bundle.workspace_id, timeout=10.0)
                        if response.status_code in (401, 403):
                            raise ReauthRequired("Máy chủ từ chối phiên của workspace này.")
                        response.raise_for_status()
                        reported = response.json()
                        if not isinstance(reported, dict):
                            raise ValueError("Phản hồi xác thực không hợp lệ.")
                        usage = reported.get("usage") or reported
                        if not isinstance(usage, dict):
                            raise ValueError("Phản hồi quota không hợp lệ.")
                        email = reported.get("email") or usage.get("email")
                        workspace = reported.get("account_id") or usage.get("account_id")
                        if (email and str(email).strip().lower() != account.email.lower()) or (
                            workspace and bundle.workspace_id and workspace != bundle.workspace_id
                        ):
                            raise ReauthRequired("Phiên không khớp email hoặc workspace đã chọn.")
                except httpx.HTTPError as exc:
                    raise RuntimeError("Chưa kiểm tra được phiên. Hãy thử lại sau.") from exc
                with self.lock:
                    current = read_codex_bundle(codex_path())
                    reopen = login_bundle is not None or not current or current.raw != bundle.raw
                    if reopen:
                        activate_profile(codex_path(), self.profiles_dir, bundle)
                    self._sync_chatgpt_profiles()
                    if chatgpt_account_id(self.state.active_chatgpt_workspace_id, self.state.active_chatgpt_email) != account.id:
                        raise ValueError("Chưa xác nhận được file auth của tài khoản đã chọn.")
                return {"ok": True, "provider": "chatgpt", "email": account.email,
                        "workspace_title": account.workspace_title, "id": account.id, "reopened": reopen}
            result = switch_account(self.store, account_id)
            # Re-sync so active flags update
            time.sleep(0.5)
            self.sync_auth()
            self.refresh_quotas()
            return result
        finally:
            with self.lock:
                self.state.switching = False

    def watch_once(self) -> bool:
        """Return True if auth files changed."""
        cursor_m = _file_mtime(DEFAULT_DB)
        auth_files = [codex_path(), *self.profiles_dir.glob("*/auth.json")]
        codex_mtimes = {path: _file_mtime(path) for path in auth_files}
        changed = False
        if cursor_m != self._cursor_mtime and self._cursor_mtime is not None:
            changed = True
        if codex_mtimes != self._codex_mtimes:
            changed = True
        self._cursor_mtime = cursor_m
        self._codex_mtimes = codex_mtimes
        return changed

    def run_background(self) -> None:
        try:
            self.refresh_quotas()
        except Exception as exc:  # noqa: BLE001
            logger.exception("Initial poll failed")
            with self.lock:
                self.state.last_error = str(exc)[:200]

        last_poll = time.time()
        while not self._stop.is_set():
            try:
                if self.watch_once():
                    logger.info("Auth change detected — sync + poll")
                    self.refresh_quotas()
                    last_poll = time.time()
                elif time.time() - last_poll >= self.poll_seconds:
                    self.refresh_quotas()
                    last_poll = time.time()
                else:
                    # Light sync — full poll when a new email/workspace appears
                    result = self.sync_auth()
                    if result.get("needs_quota_refresh"):
                        logger.info(
                            "Auth identity changed — sync + poll (%s)",
                            ", ".join(result.get("created_ids") or ["active/store"]),
                        )
                        self.refresh_quotas()
                        last_poll = time.time()
            except Exception as exc:  # noqa: BLE001
                logger.exception("Background loop error")
                with self.lock:
                    self.state.last_error = str(exc)[:200]
            self._stop.wait(self.watch_seconds)

    def start(self) -> threading.Thread:
        thread = threading.Thread(
            target=self.run_background, name="quota-loop", daemon=True
        )
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()
