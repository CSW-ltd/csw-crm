"""Wialon Remote API klienti (SmartGPS va Wialon — ikkalasi Wialon Local). FAQAT O'QISH.

Qat'iy qoida: SmartGPS/Wialon'da hech narsa o'zgartirilmaydi. Shu sabab klient faqat READ_ONLY ro'yxatidagi buyruqlarni
yuboradi — boshqa har qanday `svc` kod darajasida rad etiladi (`GpsForbidden`), so'rov tarmoqqa chiqmaydi. Token ham faqat
o'qish huquqli (access_type 0x300) bo'lishi tekshiriladi.

Yagona istisno (2026-12-21) — alohida yozish tokeni bilan `app/gps/writer.py` (`WialonWriter`, o'z ruxsat ro'yxati: faqat
shartnoma geozonalari). Bu klientning READ_ONLY ro'yxati va o'qish tokenlari o'zgarmaydi.

Bu modulni faqat gps-worker ishlatadi; API jarayoni SmartGPS'ga chiqmaydi."""
import asyncio
import json
import re

import httpx

# Faqat o'qish buyruqlari. Yangi buyruq qo'shishdan oldin u ma'lumotni O'ZGARTIRMASLIGI tekshiriladi.
READ_ONLY: frozenset[str] = frozenset({
    "token/login", "token/list", "core/logout",
    "core/search_items", "core/search_item", "core/get_hw_types",
    "resource/get_zone_data",
    "report/exec_report", "report/get_result_rows", "report/select_result_rows", "report/get_report_data",
    "report/cleanup_result", "render/set_locale",  # natijani sessiyadan tozalash / sessiya tili — GPS ma'lumoti o'zgarmaydi
    "messages/load_interval", "messages/unload",
})
# access_type bitlari: 0x100 — onlayn kuzatish, 0x200 — ma'lumotlarni ko'rish. 0x400 va yuqorisi — o'zgartirish huquqlari.
READ_ACCESS = 0x300
WRITE_ACCESS = 0x700  # yozish tokeni (faqat app/gps/writer.py): + 0x400 oddiy ma'lumotni o'zgartirish
WRITE_BITS = ~0x3FF

ERR = {1: "sessiya yaroqsiz", 4: "noto'g'ri parametr", 5: "bajarishda xato", 6: "noma'lum xato", 7: "ruxsat yo'q",
       8: "login/parol yoki token noto'g'ri", 1003: "boshqa so'rov bajarilmoqda"}
TOKEN_RE = re.compile(r"^[0-9a-fA-F]{64,96}$")
HEADERS = {  # ba'zi serverlar brauzerdan kelmagan so'rovni (python UA) 403 bilan to'sadi
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "ru-RU,ru;q=0.9,uz;q=0.8",
    "X-Requested-With": "XMLHttpRequest",
}


class GpsError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code

    @property
    def auth(self) -> bool:
        """Token yaroqsiz/muddati tugagan (qayta «Ulash» kerak)."""
        return self.code in (1, 4, 7, 8)


class GpsForbidden(GpsError):
    """Ro'yxatda yo'q (o'zgartiruvchi bo'lishi mumkin) buyruq — yuborilmaydi."""


def base_url(server: str) -> str:
    s = server.strip().rstrip("/")
    return s if s.startswith(("http://", "https://")) else f"https://{s}"


def valid_token(token: str) -> bool:
    return bool(TOKEN_RE.match(token or ""))


def login_url(server: str, redirect_uri: str, client_id: str = "CSW CRM", access: int = READ_ACCESS) -> str:
    """SmartGPS'ning o'z kirish sahifasi: foydalanuvchi o'zi kiradi, token muddatsiz. Sukut — faqat o'qish (0x300);
    yozish tokeni uchun writer.WRITE_ACCESS beriladi."""
    from urllib.parse import urlencode
    q = {"client_id": client_id, "access_type": hex(access), "activation_time": 0, "duration": 0, "flags": 1,
         "response_type": "token", "redirect_uri": redirect_uri}
    return f"{base_url(server)}/login.html?{urlencode(q)}"


class WialonClient:
    ALLOWED: frozenset[str] = READ_ONLY  # ruxsat etilgan buyruqlar; WialonWriter o'zinikini beradi

    def __init__(self, server: str, *, transport: httpx.AsyncBaseTransport | None = None, timeout: float = 300,
                 retry_delay: float = 5):
        self.base = base_url(server)
        self.url = self.base + "/wialon/ajax.html"
        self.sid: str | None = None
        self.user: str | None = None
        self.retry_delay = retry_delay
        self._http = httpx.AsyncClient(transport=transport, timeout=timeout,
                                       headers={**HEADERS, "Origin": self.base, "Referer": self.base + "/"})

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def close(self) -> None:
        if self.sid:
            try:
                await self.call("core/logout", {}, retries=1)
            except GpsError:
                pass
            self.sid = None
        await self._http.aclose()

    async def call(self, svc: str, params: dict, retries: int = 3):
        if svc not in self.ALLOWED:
            raise GpsForbidden(f"{svc}: ruxsat etilgan buyruqlar ro'yxatida yo'q — yuborilmadi")
        data = {"svc": svc, "params": json.dumps(params, ensure_ascii=False)}
        if self.sid:
            data["sid"] = self.sid
        last: str = ""
        for attempt in range(retries):
            try:
                r = await self._http.post(self.url, data=data)
            except httpx.HTTPError as e:
                last = f"tarmoq xatosi: {e.__class__.__name__}"
                await asyncio.sleep(self.retry_delay * (attempt + 1))
                continue
            if r.status_code != 200:
                last = f"HTTP {r.status_code}"
                if r.status_code in (401, 403, 404):
                    break
                await asyncio.sleep(self.retry_delay * (attempt + 1))
                continue
            try:
                res = r.json()
            except ValueError:
                last = "javob JSON emas"
                break
            if isinstance(res, dict) and res.get("error", 0) != 0:
                code = res["error"]
                if code == 1003 and attempt < retries - 1:
                    await asyncio.sleep(self.retry_delay)
                    continue
                raise GpsError(f"{svc}: xato {code} ({ERR.get(code, '')}) {res.get('reason', '')}".strip(), code)
            return res
        raise GpsError(f"{svc}: server so'rovni qabul qilmadi ({last})")

    async def login(self, token: str) -> str:
        res = await self.call("token/login", {"token": token, "fl": 1})
        self.sid = res.get("eid")
        self.user = res.get("au") or (res.get("user") or {}).get("nm") or ""
        return self.user

    async def token_access(self, token: str) -> int | None:
        """Shu tokenning huquqlari (access_type). Server token/list'ni bermasa — None."""
        try:
            res = await self.call("token/list", {}, retries=1)
        except GpsError:
            return None
        for t in res if isinstance(res, list) else []:
            if str(t.get("h", "")).lower() == token.lower():
                try:
                    return int(t.get("at"))
                except (TypeError, ValueError):
                    return None
        return None

    async def search(self, items_type: str, flags: int, prop: str = "sys_name", mask: str = "*") -> list[dict]:
        spec = {"itemsType": items_type, "propName": prop, "propValueMask": mask, "sortType": "sys_name"}
        res = await self.call("core/search_items", {"spec": spec, "force": 1, "flags": flags, "from": 0, "to": 0})
        return res.get("items", []) or []

    async def messages(self, unit_id: int, t_from: int, t_to: int) -> list[tuple]:
        """Obyekt xabarlari (pozitsiyali) [(t, x lng, y lat, s km/soat)] vaqt tartibida — agentdagi bilan bir xil so'rov.
        Yuklangan xabarlar sessiyadan darhol tushiriladi (messages/unload — GPS ma'lumoti o'zgarmaydi)."""
        res = await self._interval(unit_id, t_from, t_to, 0xFFFFFFFF, flags=1, mask=65281)
        out = []
        for m in res.get("messages") or []:
            p = m.get("pos")
            if p and p.get("x") and p.get("y") and m.get("t") is not None:
                out.append((int(m["t"]), float(p["x"]), float(p["y"]), float(p.get("s", 0) or 0)))
        out.sort()
        return out

    async def raw_messages(self, unit_id: int, t_from: int, t_to: int) -> list[dict]:
        """Arxiv uchun: barcha ma'lumot xabarlari to'liq ko'rinishda (pozitsiyasizlari va datchik parametrlari bilan)."""
        res = await self._interval(unit_id, t_from, t_to, 0xFFFFFFFF, flags=0, mask=0xFF00)
        msgs = res.get("messages") or []
        if int(res.get("count") or 0) > len(msgs):
            raise GpsError(f"xabarlar to'liq kelmadi: {len(msgs)} / {res['count']}")
        return msgs

    async def first_message(self, unit_id: int, t_from: int, t_to: int) -> int | None:
        """Oraliqdagi birinchi xabar vaqti (tarix chuqurligini o'lchash) — bitta xabar yuklanadi."""
        msgs = (await self._interval(unit_id, t_from, t_to, 1, flags=0, mask=0xFF00)).get("messages") or []
        return int(msgs[0]["t"]) if msgs else None

    async def _interval(self, unit_id: int, t_from: int, t_to: int, count: int, *, flags: int, mask: int) -> dict:
        res = await self.call("messages/load_interval", {"itemId": unit_id, "timeFrom": t_from, "timeTo": t_to,
                                                         "flags": flags, "flagsMask": mask, "loadCount": count})
        try:
            await self.call("messages/unload", {}, retries=1)
        except GpsError:
            pass
        return res if isinstance(res, dict) else {}

    async def zone_data(self, resource_id: int, ids: list[int]) -> list[dict]:
        out: list[dict] = []
        for i in range(0, len(ids), 500):
            out += await self.call("resource/get_zone_data", {"itemId": resource_id, "col": ids[i:i + 500], "flags": 0x1F}) or []
        return out


def is_read_only(access: int | None) -> bool:
    """None — tekshirib bo'lmadi (server token/list bermadi): klientdagi buyruqlar ro'yxati baribir faqat o'qishga ruxsat beradi."""
    if access is None:
        return True
    return access != -1 and not (access & WRITE_BITS)
