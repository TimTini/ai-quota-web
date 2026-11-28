from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

DEFAULT_CODEX = Path.home() / ".codex" / "auth.json"
AUTH_CLAIM = "https://api.openai.com/auth"
PROFILE_CLAIM = "https://api.openai.com/profile"


@dataclass
class CodexAuthBundle:
    raw: dict[str, Any]
    access_token: str | None
    email: str | None
    workspace_id: str | None = None
    workspace_title: str | None = None
    plan_type: str | None = None
    org_id: str | None = None


def _b64_json(segment: str) -> dict[str, Any] | None:
    try:
        pad = "=" * (-len(segment) % 4)
        data = json.loads(base64.urlsafe_b64decode(segment + pad))
    except (ValueError, json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def _decode_jwt(token: str | None) -> dict[str, Any] | None:
    if not token or token.count(".") < 2:
        return None
    return _b64_json(token.split(".")[1])


def _email_from_claims(*payloads: dict[str, Any] | None) -> str | None:
    for payload in payloads:
        if not payload:
            continue
        profile = payload.get(PROFILE_CLAIM)
        if isinstance(profile, dict):
            email = profile.get("email")
            if isinstance(email, str) and "@" in email:
                return email.strip().lower()
        for key in ("email", "preferred_username", "unique_name"):
            value = payload.get(key)
            if isinstance(value, str) and "@" in value:
                return value.strip().lower()
    return None


def _workspace_from_claims(
    *payloads: dict[str, Any] | None,
) -> tuple[str | None, str | None, str | None, str | None]:
    """Return workspace_id, workspace_title, plan_type, org_id."""
    workspace_id: str | None = None
    plan_type: str | None = None
    org_id: str | None = None
    orgs: list[dict[str, Any]] = []

    for payload in payloads:
        if not payload:
            continue
        auth = payload.get(AUTH_CLAIM)
        if not isinstance(auth, dict):
            continue
        if not workspace_id:
            raw_id = auth.get("chatgpt_account_id")
            if isinstance(raw_id, str) and raw_id.strip():
                workspace_id = raw_id.strip()
        if not plan_type:
            raw_plan = auth.get("chatgpt_plan_type")
            if isinstance(raw_plan, str) and raw_plan.strip():
                plan_type = raw_plan.strip().lower()
        if not org_id:
            raw_org = auth.get("poid") or auth.get("organization_id")
            if isinstance(raw_org, str) and raw_org.strip():
                org_id = raw_org.strip()
        groups = auth.get("organizations")
        if isinstance(groups, list):
            orgs.extend(g for g in groups if isinstance(g, dict))

    title: str | None = None
    if org_id:
        for org in orgs:
            if org.get("id") == org_id and isinstance(org.get("title"), str):
                title = str(org["title"]).strip() or None
                break
    if title is None:
        for org in orgs:
            if org.get("is_default") and isinstance(org.get("title"), str):
                title = str(org["title"]).strip() or None
                break
    if title is None and orgs:
        first = orgs[0].get("title")
        if isinstance(first, str) and first.strip():
            title = first.strip()

    return workspace_id, title, plan_type, org_id


def read_codex_bundle(path: Path = DEFAULT_CODEX) -> CodexAuthBundle | None:
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    tokens = raw.get("tokens") or {}
    access = tokens.get("access_token") if isinstance(tokens, dict) else None
    access_s = access if isinstance(access, str) and access.strip() else None
    id_token = str(tokens.get("id_token")) if isinstance(tokens, dict) and tokens.get("id_token") else None

    access_claims = _decode_jwt(access_s)
    id_claims = _decode_jwt(id_token)

    email = None
    for key in ("email", "account"):
        value = raw.get(key)
        if isinstance(value, str) and "@" in value:
            email = value.strip().lower()
            break
    if email is None and isinstance(tokens, dict):
        value = tokens.get("email")
        if isinstance(value, str) and "@" in value:
            email = value.strip().lower()
    if email is None:
        email = _email_from_claims(id_claims, access_claims)

    workspace_id, workspace_title, plan_type, org_id = _workspace_from_claims(
        access_claims, id_claims
    )

    return CodexAuthBundle(
        raw=raw,
        access_token=access_s,
        email=email,
        workspace_id=workspace_id,
        workspace_title=workspace_title,
        plan_type=plan_type,
        org_id=org_id,
    )


def write_codex_bundle(raw: dict[str, Any], path: Path = DEFAULT_CODEX) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(raw, ensure_ascii=False, indent=2) + "\n"
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
            temporary = Path(file.name)
            file.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def codex_path() -> Path:
    override = os.environ.get("AI_QUOTA_CODEX_AUTH")
    if override:
        return Path(override)
    configured_home = os.environ.get("CODEX_HOME")
    return Path(configured_home) / "auth.json" if configured_home else DEFAULT_CODEX


def chatgpt_account_id(account_id: str | None = None, email: str | None = None) -> str:
    """Stable store id for a ChatGPT email + workspace."""
    email_n = (email or "unknown").strip().lower()
    ws = (account_id or "default").strip()
    return f"chatgpt:{email_n}:{ws}"
