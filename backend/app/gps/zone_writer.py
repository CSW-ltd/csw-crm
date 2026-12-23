"""Geozonalarni SmartGPS'ga yozish (G1b-4, 2026-12-23) — faqat gps-worker, `writer.WialonWriter` (WRITE_ALLOWED) va yozish tokeni bilan.

Qoidalar (qaror 2026-12-23): yangilash / o'chirish — tuman akkauntidagi, yozish tokeni ruxsat bergan har qanday resursda; yangi geozona —
admin tanlagan resursda, turi bo'yicha guruhga (`settings.zone_groups`), tayoqcha — mahallasining o'z guruhi va resursida
(o'z guruhi bo'lmasa — «Boshqa» guruhi).
- Yangilashda faqat shakl va nom; tavsif, rang, ikonka va guruhlar SmartGPS'dagidek qoladi. Guruhlarning faqat tarkibi o'zgaradi.
- Yozishdan oldin SmartGPS'dagi holat `ext_hash` bilan solishtiriladi: qo'lda o'zgargan / o'chirilgan — `drift`, bosib yozilmaydi.
- Yozilgandan keyin qayta o'qib tekshiriladi va CRM'ga o'sha ko'rinishi saqlanadi (keyingi sinxron farq ko'rmaydi).
- Javob kelmay qolgan yaratish takrorlansa nusxa chiqmaydi: yaratishdan oldin nomi va shakli aynan bir xil, CRM bilmaydigan
  geozona topilsa — o'sha bog'lanadi. Sinxron bilan bitta manbada bir vaqtda ishlamaydi (`source_lock`).
- Xato — 5 urinish (1/2/4/8 daqiqa), keyin `error` + ogohlantirish; guruh tanlanmagan bo'lsa kutadi (urinish sanalmaydi)."""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import utcnow
from app.gps import writer
from app.gps.client import GpsError
from app.models import Geozone, GeozoneWrite, GpsSource, MahallaGeozone
from app.services.gps import zone_writes
from app.services.gps.importer import Zone, _versions, zone_from_wialon

log = logging.getLogger("gps_worker.zone_writer")
WAIT = timedelta(minutes=5)
T = {"line": 1, "polygon": 2, "circle": 3}
KEEP = ("f", "c", "tc", "ts", "min", "max", "path", "libId", "w")
_locks: dict[int, asyncio.Lock] = defaultdict(asyncio.Lock)


def source_lock(source_id: int) -> asyncio.Lock:
    return _locks[source_id]


class NotReady(Exception):
    """Sozlama yetishmaydi — urinish sanalmaydi, navbatda kutadi."""


def _data(g: Geozone, rem: dict | None = None) -> dict:
    """CRM geozonasi → update_zone nuqtalari. Chiziq nuqtasidagi `r` — SmartGPS'dagi odaticha (kenglikka teng bo'lsa — yangi kenglik)."""
    c = json.loads(g.coords)
    r = 0
    if g.kind == "circle":
        pts, r = [c], int(round(g.radius_m or 0))
    else:
        pts = c[:-1] if g.kind == "polygon" and len(c) > 3 and c[0] == c[-1] else c
        first = ((rem or {}).get("p") or [{}])[0]
        if g.kind == "line" and first.get("r"):
            r = int(round(g.width_m or 0)) if first.get("r") == (rem or {}).get("w") else writer._uint(first.get("r"))
    return {"n": g.name or "", "d": str((rem or {}).get("d") or ""), "t": T[g.kind], "p": [{"x": p[0], "y": p[1], "r": r} for p in pts]}


def _style(g: Geozone, style: dict) -> dict:
    return {**style, "w": int(round(g.width_m or 0))} if g.kind == "line" else style


def _core(kind, coords, radius, width, name) -> tuple:
    pts = [coords] if kind == "circle" else coords
    return (kind, tuple((round(p[0], 6), round(p[1], 6)) for p in pts), round(radius or 0) if kind == "circle" else 0,
            round(width or 0) if kind == "line" else 0, (name or "").strip())


def _same(z: Zone, g: Geozone) -> bool:
    return _core(z.kind, z.coords, z.radius, z.width, z.name) == _core(g.kind, json.loads(g.coords), g.radius_m, g.width_m, g.name)


async def _read(c, rid: int, zid: int) -> tuple[dict | None, Zone | None]:
    got = await c.call("resource/get_zone_data", {"itemId": rid, "col": [zid], "flags": 0x1F}) or []
    raw = next((x for x in got if isinstance(x, dict) and x.get("id") is not None and int(x["id"]) == zid), None)
    return raw, zone_from_wialon(raw, rid) if raw else None


def _store(g: Geozone, z: Zone) -> None:
    """SmartGPS qaytargan ko'rinish — keyingi sinxron xeshi bilan bir xil."""
    g.name, g.width_m, g.radius_m, g.color = z.name, z.width, z.radius, z.color
    g.coords = json.dumps(z.coords, separators=(",", ":"))
    g.min_lat, g.max_lat, g.min_lng, g.max_lng = z.bbox
    g.hash = z.hash


async def _target(db: AsyncSession, c, src: GpsSource, g: Geozone, w: GeozoneWrite) -> tuple[int, list[int], dict]:
    """(resurs id, guruhlar, resurs) — yangi geozona qayerga yoziladi."""
    if w.target_res and w.target_groups:  # «Tiklash» — avvalgi resurs va guruhlari
        r = await writer._resource(c, w.target_res)
        alive = [i for i in json.loads(w.target_groups) if str(i) in (r.get("zg") or {})]
        if alive:
            return w.target_res, alive, r
    mid = (await db.execute(select(MahallaGeozone.mahalla_id).where(MahallaGeozone.geozone_id == g.id).limit(1))).scalar_one_or_none()
    if mid is not None:
        links = (await db.execute(select(MahallaGeozone.mahalla_id, Geozone.ext_resource_id, Geozone.ext_id).join(
            Geozone, Geozone.id == MahallaGeozone.geozone_id).where(Geozone.source_id == src.id, Geozone.ext_resource_id != 0,
                                                                   Geozone.is_active.is_(True)))).all()
        mine = {(r, e) for m, r, e in links if m == mid}
        other = {(r, e) for m, r, e in links if m != mid} - mine
        best = None
        for rid in {r for r, _ in mine}:
            r = await writer._resource(c, rid)
            for x in (r.get("zg") or {}).values():
                keys = {(rid, int(i)) for i in x.get("zns") or []}
                own = len(keys & mine)
                if own and x.get("id") is not None and not keys & other:  # bir nechta mahallaning umumiy guruhi emas
                    best = max(best or (0,), (own, -len(keys), rid, int(x["id"])))
        if best is not None:
            return best[2], [best[3]], await writer._resource(c, best[2])
        # mahallaning o'z guruhi yo'q (geozonalari shablonga alohida qo'shilgan) — «Boshqa» guruhiga; mahalla bog'lanishi CRM'da saqlanadi
    kind = g.crm_type if g.crm_type in zone_writes.ZONE_TYPES else "other"
    gid = (writer.settings_of(src).get("zone_groups") or {}).get(kind)
    if not src.write_resource_id or not gid:
        raise NotReady("Bu tur uchun SmartGPS guruhi tanlanmagan (admin › GPS ulanishlari)")
    r = await writer._resource(c, int(src.write_resource_id))
    if str(gid) not in (r.get("zg") or {}):
        raise NotReady("Tanlangan SmartGPS guruhi resursda topilmadi (admin › GPS ulanishlari)")
    return int(src.write_resource_id), [int(gid)], r


async def _join_groups(c, rid: int, zid: int, gids: list[int]) -> None:
    zg = {int(x["id"]): x for x in ((await writer._resource(c, rid)).get("zg") or {}).values() if x.get("id") is not None}
    for gid in gids:
        x = zg.get(gid)
        if x is None:
            raise GpsError("SmartGPS guruhi topilmadi", 7)
        zns = [int(i) for i in x.get("zns") or []]
        if zid not in zns:
            await writer._set_group(c, rid, x, [*zns, zid])


async def _find_lost(db: AsyncSession, c, src: GpsSource, g: Geozone, rid: int, r: dict, since) -> int | None:
    """Oldingi urinishda yaratilgan-u, javobi kelmagan geozona (nomi va shakli aynan bir xil). Sinxron uni alohida geozona qilib
    olgan bo'lsa — o'sha nusxa chetga olinadi."""
    ids = [int(k) for k, z in (r.get("zl") or {}).items() if (z.get("n") or "").strip() == (g.name or "").strip()]
    if not ids:
        return None
    known = {x.ext_id: x for x in (await db.execute(select(Geozone).where(Geozone.source_id == src.id, Geozone.ext_resource_id == rid,
                                                                         Geozone.ext_id.in_(ids)))).scalars()}
    for zid in sorted(ids, reverse=True):
        dup = known.get(zid)
        if dup is not None and (dup.crm_state is not None or dup.updated_at is None or dup.updated_at < since):
            continue  # avvaldan bor geozona — o'zlashtirilmaydi
        _, z = await _read(c, rid, zid)
        if z is None or not _same(z, g):
            continue
        if dup is not None:
            dup.ext_id, dup.ext_resource_id = await zone_writes.next_new_id(db, src.id), 0
            dup.is_active, dup.crm_state = False, "deleted"
            await db.flush()
            await _versions(db, [dup], set(), False)
        return zid
    return None


async def _finish(db: AsyncSession, w: GeozoneWrite, g: Geozone, sent: str, z: Zone) -> None:
    """Yozildi. Shu orada CRM'da yana o'zgargan bo'lsa — navbatda qoladi (asos — hozir yozilgani)."""
    await db.flush()
    await db.refresh(g, with_for_update=True)
    await db.refresh(w, with_for_update=True)
    w.written_at, w.last_error = utcnow(), None
    if g.hash == sent and g.is_active:
        _store(g, z)
        g.crm_state, g.ext_hash = "synced", z.hash
        w.state, w.attempts, w.next_try_at, w.remote_shape = "ok", 0, None, None
        await db.flush()
        await _versions(db, [g], set(), False)
        return
    g.color, g.ext_hash = z.color, z.hash
    g.crm_state = "edited" if g.is_active else "deleted"
    w.op, w.state, w.attempts, w.next_try_at = zone_writes.OPS[g.crm_state], "pending", 0, None


async def _drift(db: AsyncSession, g: Geozone, z: Zone | None) -> None:
    if g.crm_state != "deleted":
        g.crm_state = "edited"
    if z is not None:
        g.ext_hash = zone_writes.hash_as(z, g.color)
    await zone_writes.mark_drift(db, [(g, z)])


async def _create(db: AsyncSession, c, src: GpsSource, w: GeozoneWrite, g: Geozone, cache: dict) -> None:
    rid, gids, r = await _target(db, c, src, g, w)
    sent = g.hash
    style = _style(g, await writer._style(c, rid, r, gids[0], set(), cache))
    zid = await _find_lost(db, c, src, g, rid, r, w.requested_at)
    params = writer._zone_params(rid, 0, "create", _data(g), style)
    await db.commit()
    if zid is None:
        zid = int((await c.call("resource/update_zone", params, retries=1))[0])
    _, z = await _read(c, rid, zid)
    # ID darhol saqlanadi — guruhga qo'shish xato bersa ham qayta yaratilmaydi
    await db.refresh(g, with_for_update=True)
    g.ext_resource_id, g.ext_id = rid, zid
    g.crm_state = "edited" if g.is_active else "deleted"
    g.ext_hash = z.hash if z else None
    if z:
        g.color = z.color
    w.op, w.target_res, w.target_groups, w.group_pending = zone_writes.OPS[g.crm_state], rid, json.dumps(gids), True
    await db.commit()
    await _join_groups(c, rid, zid, gids)
    w.group_pending = False
    if z is None or not _same(z, g) and g.hash == sent:
        await db.commit()
        raise GpsError("SmartGPS geozonani boshqa ko'rinishda saqladi", 4)
    await _finish(db, w, g, sent, z)


async def _update(db: AsyncSession, c, w: GeozoneWrite, g: Geozone) -> None:
    rid, zid, sent = g.ext_resource_id, g.ext_id, g.hash
    raw, z = await _read(c, rid, zid)
    if raw is None:
        await writer._resource(c, rid)  # resurs ko'rinmasa — xato (o'chirilgan deb olinmaydi)
        await _drift(db, g, None)
        return
    if w.group_pending:
        await _join_groups(c, rid, zid, json.loads(w.target_groups or "[]"))
        w.group_pending = False
        await db.commit()
    if z is None or not _same(z, g):
        if z is None or zone_writes.hash_as(z, g.color) != g.ext_hash and z.hash != g.ext_hash:
            await _drift(db, g, z)
            return
        style = _style(g, {k: raw.get(k) for k in KEEP if raw.get(k) is not None})
        params = writer._zone_params(rid, zid, "update", _data(g, raw), style)
        await db.commit()
        await c.call("resource/update_zone", params, retries=1)
        _, z = await _read(c, rid, zid)
        if z is None or not _same(z, g):
            if z is not None:
                g.ext_hash = z.hash  # o'zimiz yozganimiz — keyingi urinish «qo'lda o'zgargan» demasin
                await db.commit()
            raise GpsError("SmartGPS geozonani boshqa ko'rinishda saqladi", 4)
    await _finish(db, w, g, sent, z)


async def _delete(db: AsyncSession, c, w: GeozoneWrite, g: Geozone) -> None:
    rid, zid = g.ext_resource_id, g.ext_id
    if rid:
        r = await writer._resource(c, rid)
        if str(zid) in (r.get("zl") or {}):
            _, z = await _read(c, rid, zid)
            if z is not None and zone_writes.hash_as(z, g.color) != g.ext_hash and z.hash != g.ext_hash:
                await _drift(db, g, z)
                return
            groups = [x for x in (r.get("zg") or {}).values() if x.get("id") is not None and zid in [int(i) for i in x.get("zns") or []]]
            w.target_res, w.target_groups = rid, json.dumps([int(x["id"]) for x in groups][:40])  # «Tiklash» shu guruhlarga qaytaradi
            await db.commit()
            for x in groups:
                await writer._set_group(c, rid, x, [int(i) for i in x["zns"] if int(i) != zid])
            await c.call("resource/update_zone", {"itemId": rid, "id": zid, "callMode": "delete"}, retries=1)
    await db.refresh(g, with_for_update=True)
    await db.refresh(w, with_for_update=True)
    w.written_at, w.last_error, w.remote_shape, w.attempts, w.next_try_at = utcnow(), None, None, 0, None
    if g.is_active:  # shu orada tiklangan
        await zone_writes.make_new(db, g)
        w.op, w.state = "create", "pending"
    else:
        w.op, w.state = "delete", "ok"


async def _one(db: AsyncSession, c, src: GpsSource, wid: int, cache: dict) -> bool:
    w = await db.get(GeozoneWrite, wid)
    g = await db.get(Geozone, w.geozone_id) if w else None
    if g is None or w.state != "pending" or g.crm_state not in zone_writes.OPS:
        return False
    w.op = zone_writes.OPS[g.crm_state]
    w.attempts += 1  # oldindan — worker yozish o'rtasida o'chsa ham urinish bilinadi
    await db.commit()
    err: Exception | None = None
    try:
        if w.op == "create":
            await _create(db, c, src, w, g, cache)
        elif w.op == "update":
            await _update(db, c, w, g)
        else:
            await _delete(db, c, w, g)
        done = w.state == "ok"
        await db.commit()
        return done
    except NotReady as e:
        await db.rollback()
        w = await db.get(GeozoneWrite, wid, populate_existing=True)
        w.attempts, w.next_try_at, w.last_error = max(0, w.attempts - 1), utcnow() + WAIT, str(e)[:500]
        await db.commit()
        return False
    except GpsError as e:
        err = e
    except Exception as e:  # noqa: BLE001 — bitta geozona navbatni to'xtatmasin
        log.exception("geozona yozish #%s: kutilmagan xato", wid)
        err = e
    await db.rollback()
    w = await db.get(GeozoneWrite, wid, populate_existing=True)
    if w is None or w.state != "pending":
        return False
    src = await db.get(GpsSource, src.id, populate_existing=True)
    w.last_error = (str(err) if isinstance(err, GpsError) else "Kutilmagan xato (worker jurnalini ko'ring)")[:500]
    if isinstance(err, GpsError) and err.code == 8:
        writer._mark_dead(src, err)
    if w.attempts >= writer.MAX_ATTEMPTS:
        w.state, w.next_try_at = "error", None
        g = await db.get(Geozone, w.geozone_id, populate_existing=True)
        await zone_writes.alert(db, src.district_id, "error", g.name or f"#{g.id}", w.last_error, g.id)
    else:
        w.next_try_at = utcnow() + writer._backoff(w.attempts)
    await db.commit()
    return False


async def process(sessionmaker: async_sessionmaker, *, transport=None) -> int:
    """Navbat: manba bo'yicha, sinxron bilan navbatma-navbat. Qaytaradi: yozilganlar soni."""
    now = utcnow()
    async with sessionmaker() as db:
        plan: dict[int, list[int]] = defaultdict(list)
        for w, sid in (await db.execute(select(GeozoneWrite, Geozone.source_id).join(Geozone, Geozone.id == GeozoneWrite.geozone_id)
                                        .where(GeozoneWrite.state == "pending").order_by(GeozoneWrite.id))).all():
            if w.next_try_at is None or w.next_try_at <= now:
                plan[sid].append(w.id)
        ready = {s.id for s in (await db.execute(select(GpsSource).where(GpsSource.id.in_(list(plan) or [-1])))).scalars() if zone_writes._connected(s)}
    done = 0
    for sid in sorted(ready):
        async with source_lock(sid), sessionmaker() as db:
            src = await db.get(GpsSource, sid)
            try:
                c = await writer._open(src, transport)
            except GpsError as e:
                if e.auth:
                    writer._mark_dead(src, e)
                    await db.commit()
                continue
            cache: dict = {}
            try:
                for wid in plan[sid]:
                    done += await _one(db, c, src, wid, cache)
                    await db.refresh(src)
                    if src.write_token_status != "ok":
                        break
            finally:
                await c.close()
    return done
