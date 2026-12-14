import logging
import re
import time
import traceback
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

log = logging.getLogger("csw.http")
MESSAGES_UZ = {"db_busy": "Baza band — bir necha soniyadan keyin qayta urinib ko'ring",
               "db_unavailable": "Baza bilan aloqa uzildi — qayta urinib ko'ring",
               "storage_unavailable": "Fayl omboriga ulanib bo'lmadi — fayl saqlanmadi",
               "file_unreadable": "Fayl o'qilmadi: buzilgan yoki kutilgan formatda emas",
               "external_unavailable": "Tashqi xizmat (Didox / SmartGPS / SMS) javob bermadi — keyinroq urinib ko'ring",
               "server_bug": "Dastur xatosi — amal bajarilmadi, xato avtomatik qayd etildi"}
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


def db_error(exc: BaseException) -> tuple[int, str, dict] | None:
    """Baza cheklovi buzilishi (MySQL / SQLite) → (status, kod, tafsilot) yoki None.
    duplicate — takroriy qiymat (unique), reference_missing / in_use — bog'liq yozuv, value_too_long / value_out_of_range / value_invalid."""
    from sqlalchemy.exc import DataError, IntegrityError
    if not isinstance(exc, (IntegrityError, DataError)):
        return None
    msg = str(getattr(exc, "orig", exc))
    if isinstance(exc, IntegrityError):
        m = (re.search(r"Duplicate entry '(.*?)' for key '(?:[\w]+\.)?([\w]+)'", msg)
             or re.search(r"UNIQUE constraint failed: ()([\w.]+(?:, [\w.]+)*)", msg))
        if m:
            key = m.group(2)
            cols = [c.split(".")[-1] for c in key.split(", ")] if "." in key else [key]
            return 409, "duplicate", {"field": _field(cols), "key": key, **({"value": m.group(1)[:60]} if m.group(1) else {})}
        if "foreign key" in msg.lower() or "a child row" in msg or "a parent row" in msg:
            return 409, "in_use" if "a parent row" in msg else "reference_missing", {}
        if "NOT NULL" in msg or "cannot be null" in msg:
            m = re.search(r"NOT NULL constraint failed: [\w]+\.([\w]+)|Column '([\w]+)' cannot be null", msg)
            return 422, "value_required", {"field": next((x for x in (m.groups() if m else ()) if x), "")}
        return 409, "duplicate", {}
    m = re.search(r"column '([\w]+)'", msg)
    col = m.group(1) if m else ""
    code = "value_too_long" if "too long" in msg else "value_out_of_range" if "Out of range" in msg else "value_invalid"
    return 422, code, {"field": col}


# E2: kutilmagan xato turi → (status, kod). Foydalanuvchi «administratorga yuboring» emas, aniq sababni ko'radi.
_DB_BUSY = ("lock wait timeout", "deadlock", "database is locked", "1205", "1213")
_DB_DOWN = ("lost connection", "can't connect", "gone away", "connection refused", "2003", "2006", "2013", "queuepool limit")


def classify(exc: BaseException) -> tuple[int, str]:
    """Baza cheklovidan boshqa kutilmagan xato: db_busy / db_unavailable / storage_unavailable / bad_file / external_unavailable / server_bug."""
    import zipfile

    from sqlalchemy.exc import DBAPIError, OperationalError
    from sqlalchemy.exc import TimeoutError as PoolTimeout
    name = type(exc).__module__ + "." + type(exc).__name__
    msg = str(getattr(exc, "orig", exc)).lower()
    if isinstance(exc, PoolTimeout):
        return 503, "db_unavailable"
    if isinstance(exc, (OperationalError, DBAPIError)):
        if any(k in msg for k in _DB_BUSY):
            return 503, "db_busy"
        if any(k in msg for k in _DB_DOWN):
            return 503, "db_unavailable"
    if name.startswith(("minio.", "urllib3.")):
        return 503, "storage_unavailable"
    if name.startswith("httpx."):
        return 503, "external_unavailable"
    if isinstance(exc, (zipfile.BadZipFile, UnicodeDecodeError)) or name.startswith("openpyxl.") or "invalidfileexception" in name.lower():
        return 422, "file_unreadable"
    return 500, "server_bug"


def _field(cols: list[str]) -> str:
    """Unique indeks nomidan maydon: «uq_customers_district_name» → name, «stir» → stir."""
    c = cols[-1]
    if c.startswith(("uq_", "ix_")):
        c = c.split("_")[-1]
    return c.removesuffix("_key")


async def _situation(request: Request, rid: str, path: str, exc: BaseException, where: str, kind: str = "server_error") -> None:
    """Kutilmagan xato → admin Vaziyat paneli (`server_error`; baza cheklovi — `data_error`); bir xil xato (yo'l + tur + qator) 10 daqiqada bir marta."""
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
            situation.add(db, SituationLevel.error if kind == "server_error" else SituationLevel.warning, kind,
                          f"{'Kutilmagan xato' if kind == 'server_error' else 'Baza cheklovi'}: {request.method} {path} — "
                          f"{type(exc).__name__} ({where}) rid={rid}",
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
            dbe = db_error(exc)
            if dbe:  # baza cheklovi — foydalanuvchiga aniq sabab (maydon), logga bitta qator; 500 emas
                status, code, det = dbe
                log.warning("%s %s %s user=%s rid=%s %s: %s (%s)", status, request.method, request.url.path, getattr(request.state, "user_id", None),
                            rid, code, str(getattr(exc, "orig", exc))[:300], where)
                await _situation(request, rid, path, exc, where, "data_error")
                return JSONResponse(status_code=status, headers={"X-Request-ID": rid},
                                    content={"error": {"code": code, "message": f"{code}: {det.get('field', '')} (kod: {rid})",
                                                       "details": {**det, "rid": rid}}})
            status, code = classify(exc)
            log.error("%s %s %s user=%s rid=%s %s %s: %s (%s)", status, request.method, request.url.path, getattr(request.state, "user_id", None),
                      rid, code, type(exc).__name__, str(exc)[:300], where, exc_info=exc)
            await _situation(request, rid, path, exc, where)
            det: dict = {"rid": rid}
            if getattr(request.state, "tech", False):  # E2 (a): texnik tafsilot faqat admin / rol rahbariga
                det["tech"] = {"type": type(exc).__name__, "text": str(getattr(exc, "orig", exc))[:300], "where": where}
            return JSONResponse(status_code=status, headers={"X-Request-ID": rid},
                                content={"error": {"code": code, "message": f"{MESSAGES_UZ[code]} (kod: {rid})", "details": det}})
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
