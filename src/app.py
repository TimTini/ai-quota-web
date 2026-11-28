from __future__ import annotations

import logging
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Lock
from tempfile import TemporaryDirectory

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.auth.codex import chatgpt_account_id
from src.auth.profiles import login_profile, open_desktop, require_bundle
from src.service import QuotaService, ReauthRequired

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
HOST = "127.0.0.1"
PORT = 8767

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ai_quota_web")
service = QuotaService()
login_lock = Lock()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    (ROOT / "data").mkdir(parents=True, exist_ok=True)
    service.start()
    logger.info("AI Quota Web on http://%s:%s", HOST, PORT)
    yield
    service.stop()


app = FastAPI(title="AI Quota Web", docs_url=None, redoc_url=None, lifespan=lifespan)


class LoginBody(BaseModel):
    id: str | None = None


class SwitchBody(BaseModel):
    id: str


@app.get("/api/health")
def health() -> dict:
    snap = service.snapshot()
    return {"ok": snap.get("fetched_at") is not None, "fetched_at": snap.get("fetched_at"), "error": snap.get("last_error")}


@app.get("/api/quota")
def quota() -> dict:
    return service.snapshot()


@app.post("/api/refresh")
def refresh() -> dict:
    try:
        service.refresh_quotas()
        return {"ok": True, **service.snapshot()}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)[:200]) from exc


def require_local_request(request: Request) -> None:
    if request.url.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise HTTPException(status_code=403, detail="Chỉ dùng từ dashboard cục bộ.")
    origin = request.headers.get("origin")
    if origin is not None and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Yêu cầu khác nguồn.")


@app.post("/api/chatgpt/login")
def login(request: Request, body: LoginBody | None = None) -> dict:
    require_local_request(request)
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(status_code=415, detail="Yêu cầu application/json.")
    if not login_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="Đã có lượt đăng nhập đang chờ trong trình duyệt.")
    try:
        target_id = body.id if body else None
        if target_id:
            account = service.store.get(target_id)
            if not account or account.provider != "chatgpt":
                raise HTTPException(status_code=400, detail="Không tìm thấy hồ sơ.")
            with TemporaryDirectory(dir=service.profiles_dir.parent) as staging:
                root = Path(staging)
                fresh = require_bundle(root / login_profile(root) / "auth.json")
        else:
            root = service.profiles_dir
            fresh = require_bundle(root / login_profile(root) / "auth.json")
            target_id = chatgpt_account_id(fresh.workspace_id, fresh.email)
            service.sync_auth()
        try:
            return service.switch(target_id, login_bundle=fresh)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            raise HTTPException(status_code=409, detail=f"Đã đăng nhập. Chuyển phiên chưa hoàn tất: {exc}") from exc
    except subprocess.TimeoutExpired:
        raise HTTPException(status_code=408, detail="Đã hết thời gian đăng nhập. Hãy thử lại.") from None
    except (ValueError, OSError, subprocess.SubprocessError):
        raise HTTPException(status_code=400, detail="Chưa hoàn tất đăng nhập. Kiểm tra trình duyệt rồi thử lại.") from None
    finally:
        login_lock.release()


@app.post("/api/chatgpt/open")
def open_chatgpt(request: Request) -> dict:
    require_local_request(request)
    if request.headers.get("content-type") != "application/json":
        raise HTTPException(status_code=415, detail="Yêu cầu application/json.")
    try:
        open_desktop()
    except OSError as exc:
        logger.exception("ChatGPT Desktop launch failed")
        raise HTTPException(status_code=500, detail="Không gửi được lệnh mở app ChatGPT.") from exc
    return {"ok": True}


@app.post("/api/switch")
def switch(body: SwitchBody, request: Request) -> dict:
    require_local_request(request)
    account_id = body.id.strip()
    if not account_id:
        raise HTTPException(status_code=400, detail="missing id")
    try:
        if account_id.startswith("chatgpt:"):
            if not login_lock.acquire(blocking=False):
                raise RuntimeError("Đang đăng nhập hoặc đổi tài khoản.")
            try:
                return service.switch(account_id)
            finally:
                login_lock.release()
        return service.switch(account_id)
    except ReauthRequired as exc:
        raise HTTPException(status_code=401, detail={"code": "reauth_required", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("switch failed")
        raise HTTPException(status_code=500, detail=str(exc)[:200]) from exc


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")


def main() -> int:
    import uvicorn

    uvicorn.run("src.app:app", host=HOST, port=PORT, log_level="info", reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
