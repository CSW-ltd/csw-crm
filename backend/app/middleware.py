import logging
import time
import traceback
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

log = logging.getLogger("csw.http")
SAFE = {"GET", "HEAD", "OPTIONS"}
ERROR_SITUATION_EVERY_S = 600  # bir xil xato Vaziyat paneliga 10 daqiqada ko'pi bilan bir marta
_said: dict[tuple, float] = {}


def _where(exc: BaseException) -> str:
    """Bizning koddagi oxirgi qator: «services/contracts.py:273»."""
    last = ""
    for fr in traceback.extract_tb(exc.__traceback__):
        if "/app/" in fr.filename.replace("\\", "/") and "site-packages" not in fr.filename:
            last = f"{fr.filename.replace(chr(92), '/').split('/app/')[-1]}:{fr.lineno}"
    return last


async def _situation(request: Request, rid: str, path: str, exc: BaseException, where: str) -> None:
    """Kutilmagan xato → admin Vaziyat paneli (`server_error`); bir xil xato (yo'l + tur + qator) 10 daqiqada bir marta."""
    key = (request.method, path, type(exc).__name__, where)
    now = time.monotonic()
    if now - _said.get(key, -1e9) < ERROR_SITUATION_EVERY_S:
        return
    _said[key] = now
    try:
        from app.db.session import get_session
        from app.models import SituationLevel
        from app.services import situation
        factory = request.app.dependency_overrides.get(get_session, get_session)
        agen = factory()
        db = await agen.__anext__()
        try:
            situation.add(db, SituationLevel.error, "server_error",
                          f"Kutilmagan xato: {request.method} {path} — {type(exc).__name__} ({where}) rid={rid}",
                          params={"method": request.method, "path": path, "error": type(exc).__name__, "where": where, "rid": rid},
                          actor_id=getattr(request.state, "user_id", None))
            await situation.commit(db)
        finally:
            await agen.aclose()
    except Exception:  # noqa: BLE001 — Vaziyatga yozilmasa ham foydalanuvchi javobini olsin
        log.exception("server_error situation failed rid=%s", rid)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Har so'rovga X-Request-ID beradi va davomiyligini log qiladi (Grafana/Loki uchun)."""

    async def dispatch(self, request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.rid = rid
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001 — kutilmagan xato: foydalanuvchiga kod (rid), logga bitta aniq qator + traceback
            route = request.scope.get("route")
            path = getattr(route, "path", None) or request.url.path
            where = _where(exc)
            log.error("500 %s %s user=%s rid=%s %s: %s (%s)", request.method, request.url.path, getattr(request.state, "user_id", None),
                      rid, type(exc).__name__, str(exc)[:300], where, exc_info=exc)
            await _situation(request, rid, path, exc, where)
            return JSONResponse(status_code=500, headers={"X-Request-ID": rid},
                                content={"error": {"code": "internal", "message": f"Kutilmagan xato (kod: {rid})", "details": {"rid": rid}}})
        ms = (time.perf_counter() - start) * 1000
        response.headers["X-Request-ID"] = rid
        log.info("%s %s %s %.1fms rid=%s", request.method, request.url.path, response.status_code, ms, rid)
        return response


class CsrfHeaderMiddleware(BaseHTTPMiddleware):
    """Cookie orqali autentifikatsiyada CSRF himoyasi: o'zgartiruvchi so'rovlar
    `X-Requested-With: csw` sarlavhasini yuborishi shart (brauzer boshqa saytdan buni qo'sha olmaydi).
    Bearer token bilan kelgan so'rovlar (Postman) bundan ozod."""

    async def dispatch(self, request: Request, call_next):
        if (request.method not in SAFE and request.url.path.startswith("/api/")
                and not request.headers.get("authorization")
                and not (request.url.path.startswith("/api/v1/integrations/") and request.headers.get("x-api-key"))
                and request.headers.get("x-requested-with") != "csw"):
            return JSONResponse(status_code=403, content={"error": {"code": "csrf", "message": "X-Requested-With sarlavhasi yo'q"}})
        return await call_next(request)
