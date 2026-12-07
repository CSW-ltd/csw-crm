"""Didox API — faqat o'qish: kirish (STIR + parol) va hujjat holati. Hujjat yaratilmaydi, imzolanmaydi, o'zgartirilmaydi.

Yo'llar ochiq SDK'dan (github.com/mirzaevoff/didox): POST /v1/auth/{inn}/password/{locale} {password} → {token};
GET /v1/documents/{id} (sarlavha `user-key: token`, hamkor tokeni bo'lsa `Partner-Authorization`).
Holat kodlari (SDK): 0 loyiha, 1 yuborilgan, 2 imzolangan, 3 rad etilgan, 4 bekor qilingan, 5 xato, 6 qisman imzolangan,
7 imzo kutilmoqda, 8 ishlanmoqda, 9 muddati o'tgan. Haqiqiy javob tuzilishi birinchi prod ulanishida tekshiriladi — kod `didox_raw`da saqlanadi.
"""
import re
from dataclasses import dataclass

import httpx

from app.core.config import get_settings

STATE = {2: "signed", 3: "rejected", 4: "cancelled", 9: "cancelled"}  # boshqalari — hali kutilmoqda
ID_RE = re.compile(r"^[A-Za-z0-9-]{6,40}$")


class DidoxError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code  # auth | not_found | down


@dataclass
class DocState:
    raw: int | None
    state: str  # sent | signed | rejected | cancelled
    signed_on: str | None = None  # "YYYY-MM-DD" bo'lsa


def _find_status(d) -> int | None:
    """Javobdagi holat kodi: `doc_status` / `status` — yuqorida yoki `document` / `data` ichida."""
    if isinstance(d, dict):
        for k in ("doc_status", "status"):
            v = d.get(k)
            if isinstance(v, int) or (isinstance(v, str) and v.isdigit()):
                return int(v)
        for k in ("document", "data", "doc"):
            if k in d:
                r = _find_status(d[k])
                if r is not None:
                    return r
    return None


def _find_date(d) -> str | None:
    if isinstance(d, dict):
        for k in ("signed_date", "updated", "updated_at"):
            v = d.get(k)
            if isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}", v):
                return v[:10]
        for k in ("document", "data", "doc"):
            if k in d and (r := _find_date(d[k])):
                return r
    return None


def parse(d) -> DocState:
    raw = _find_status(d)
    return DocState(raw, STATE.get(raw, "sent") if raw is not None else "sent", _find_date(d))


class LiveClient:
    def __init__(self, timeout: float = 20):
        s = get_settings()
        self.base = s.didox_base_url.rstrip("/")
        self.partner = s.didox_partner_token
        self.http = httpx.AsyncClient(timeout=timeout)

    def _h(self, token: str | None = None) -> dict:
        h = {"Accept": "application/json"}
        if self.partner:
            h["Partner-Authorization"] = self.partner
        if token:
            h["user-key"] = token
        return h

    async def login(self, inn: str, password: str) -> str:
        try:
            r = await self.http.post(f"{self.base}/v1/auth/{inn}/password/ru", json={"password": password}, headers=self._h())
        except httpx.HTTPError as e:
            raise DidoxError("down", f"Didox'ga ulanib bo'lmadi: {type(e).__name__}") from None
        if r.status_code in (401, 403, 422):
            raise DidoxError("auth", "STIR yoki parol noto'g'ri")
        if r.status_code >= 400:
            raise DidoxError("down", f"Didox javobi {r.status_code}")
        tok = (r.json() or {}).get("token")
        if not tok:
            raise DidoxError("down", "Didox javobida token yo'q")
        return tok

    async def document(self, token: str, doc_id: str) -> DocState:
        try:
            r = await self.http.get(f"{self.base}/v1/documents/{doc_id}", headers=self._h(token))
        except httpx.HTTPError as e:
            raise DidoxError("down", f"Didox'ga ulanib bo'lmadi: {type(e).__name__}") from None
        if r.status_code == 404:
            raise DidoxError("not_found", "Didox'da bunday hujjat topilmadi")
        if r.status_code in (401, 403):
            raise DidoxError("auth", "Didox kirishi rad etildi")
        if r.status_code >= 400:
            raise DidoxError("down", f"Didox javobi {r.status_code}")
        return parse(r.json())

    async def close(self) -> None:
        await self.http.aclose()


class MockClient:
    """Sun'iy Didox (test server, lokal, testlar): parol «mock-ok» emas bo'lsa — kirish rad etiladi;
    hujjat ID oxiri «-S» — imzolangan, «-R» — rad etilgan, «-X» — topilmadi, boshqasi — kutilmoqda."""
    async def login(self, inn: str, password: str) -> str:
        if password != "mock-ok":
            raise DidoxError("auth", "STIR yoki parol noto'g'ri")
        return "mock-token"

    async def document(self, token: str, doc_id: str) -> DocState:
        u = doc_id.upper()
        if u.endswith("-X"):
            raise DidoxError("not_found", "Didox'da bunday hujjat topilmadi")
        return parse({"doc_status": 2 if u.endswith("-S") else 3 if u.endswith("-R") else 1})

    async def close(self) -> None:
        pass


def make():
    mode = get_settings().didox_effective_mode
    if mode == "live":
        return LiveClient()
    if mode == "mock":
        return MockClient()
    return None
