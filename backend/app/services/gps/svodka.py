"""ТЕХ СВОДКА Excel importi (GPS PR-D, o'tish davri): Telegram'dan keladigan kunlik biriktirish fayli → CRM ish jadvali.

Format (Windows agentdagi o'qish qoidalari bilan bir xil):
- har list — bir kun; sana list nomida yoki sarlavhagacha bo'lgan qatorlarning birinchi uchta katagida («02.12.2026»);
- sarlavha qatori: «Техника» va «Йўналиш» (majburiy), «Ҳайдовчи» (ixtiyoriy);
- «Йўналиш» — mahallalar («... МФЙ, ... МФЙ»); «Юридик» — yuridik xizmat; «Наряд», «Захира», «Таъмир» — mahalla emas.

Moslash: mashina — davlat raqami; mahalla — mfy_key + o'xshashlik (raqamli mahallalar adashmaydi); haydovchi — ism.
Topilmagan mahalla nomlari qator izohida qoladi (keyin qo'lda tanlanadi). Qator hech qachon tashlanmaydi (agentdagidek):
mashinasi CRM'da topilmasa — `work_schedule_unmatched`ga (raqam matni, biriktirish, haydovchi), mashina qo'shilganda bog'lanadi
(`services/gps/unmatched.py`); haydovchi topilmasa — ismi `driver_text`da. «Наряд», «Захира» kabi maxsus ish — `task`
(prefikslar — qamrov sozlamalarida `special_prefixes`).
Bazaga faqat `apply` yozadi; `analyze` — dry-run. Fayl ikkala bosqichda qayta yuboriladi (serverda saqlanmaydi)."""
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import invalid
from app.models import User, Vehicle, WorkSchedule, WorkScheduleUnmatched
from app.models.enums import Role
from app.services import schedule
from app.services.gps import cov_settings
from app.services.gps.names import match_person, match_plate, mfy_key, plate_key, resolve_mfy, special_task, split_mfy_names

MAX_BYTES = 5 * 1024 * 1024
MAX_EMPTY_ROWS = 30
LEGAL_WORDS = ("ЮРИДИК",)


@dataclass
class RawRow:
    texnika: str
    yonalish: list[str] = field(default_factory=list)
    haydovchi: str = ""


def parse_date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", str(v or ""))
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def read(content: bytes) -> dict[date, list[RawRow]]:
    """{kun: [qator]} — bir mashina bir necha qatorda bo'lsa birlashtiriladi; bir xil sana ikki listda — keyingisi ustun."""
    if len(content) > MAX_BYTES:
        raise invalid("svodka_too_big", "Fayl 5 MB dan katta")
    try:
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 — har qanday buzuq fayl
        raise invalid("svodka_bad_file", "Excel fayli o'qilmadi (.xlsx kerak)") from None
    out: dict[date, list[RawRow]] = {}
    try:
        for ws in wb.worksheets:
            day, hdr, rows, empty = parse_date(ws.title), None, {}, 0
            for row in ws.iter_rows(values_only=True):
                if not any(v not in (None, "") for v in row):
                    empty += 1
                    if empty > MAX_EMPTY_ROWS:
                        break
                    continue
                empty = 0
                cells = list(row)
                if hdr is None:
                    if day is None:
                        for v in cells[:3]:
                            day = day or parse_date(v)
                    low = [str(v or "").lower() for v in cells]
                    ti = next((i for i, v in enumerate(low) if "техника" in v), None)
                    yi = next((i for i, v in enumerate(low) if "йуналиш" in v or "йўналиш" in v or "yo'nalish" in v), None)
                    hi = next((i for i, v in enumerate(low) if "ҳайдовчи" in v or "хайдовчи" in v or "haydovchi" in v
                               or "водител" in v), None)
                    if ti is not None and yi is not None and ti != yi:
                        hdr = (ti, yi, hi)
                    continue
                g = lambda i: cells[i] if i is not None and i < len(cells) else None  # noqa: E731
                tex = str(g(hdr[0]) or "").strip()
                if not tex or not plate_key(tex):
                    continue
                r = rows.setdefault(plate_key(tex), RawRow(texnika=tex))
                yo = str(g(hdr[1]) or "").strip()
                if yo and yo not in r.yonalish:
                    r.yonalish.append(yo)
                hd = re.sub(r"\s+", " ", str(g(hdr[2]) or "")).strip()
                if hd and not r.haydovchi:
                    r.haydovchi = hd
            if day and hdr and rows:
                out[day] = list(rows.values())
    finally:
        wb.close()
    if not out:
        raise invalid("svodka_empty", "Faylda «Техника» va «Йўналиш» ustunli kunlik jadval topilmadi")
    return out


async def _context(db: AsyncSession, district_id: int) -> dict:
    vs = list((await db.execute(select(Vehicle).where(Vehicle.district_id == district_id, Vehicle.is_active))).scalars())
    vehicles = {v.id: v.plate for v in vs}
    gps_names = {v.id: v.gps_name for v in vs if v.gps_name}
    drivers = {u.id: u.full_name for u in (await db.execute(select(User).where(
        User.role == Role.driver, User.district_id == district_id, User.is_active))).scalars()}
    names = await schedule.mahalla_map(db, district_id)
    keys: dict[str, int] = {}
    for i, n in names.items():
        keys.setdefault(mfy_key(n), i)
    return {"vehicles": vehicles, "gps_names": gps_names, "drivers": drivers, "names": names, "keys": keys,
            "prefixes": cov_settings.prefixes(await cov_settings.get(db))}


def _plan_day(ctx: dict, raw: list[RawRow]) -> dict:
    """Bir kun: CRM jadval qatorlari (rows) + mashinasi topilmagan, lekin saqlanadigan qatorlar (unlinked).
    Haydovchi kuniga bir marta (birinchisi olinadi); topilmagan haydovchi ismi qatorda qoladi."""
    rows, unlinked, unknown_vehicles, unknown_drivers, unmatched, letters = [], [], [], [], [], []
    seen_d: set[int] = set()
    merged: dict[object, RawRow] = {}  # bir mashina turli yozuvda bir necha qatorda — birlashtiriladi
    for r in raw:
        w: list[str] = []
        vid = match_plate(ctx["vehicles"], r.texnika, w, ctx.get("gps_names"))
        if vid is None:
            key: object = ("?", plate_key(r.texnika))
            if key not in merged:
                unknown_vehicles.append(r.texnika)  # xato emas — qator saqlanadi (bog'lanmagan), ogohlantirish yoziladi
        else:
            key = vid
            if w:
                letters.append({"texnika": r.texnika, "vehicle_id": vid, "text": w[0]})
        m = merged.setdefault(key, RawRow(texnika=r.texnika))
        m.yonalish += [y for y in r.yonalish if y not in m.yonalish]
        m.haydovchi = m.haydovchi or r.haydovchi
    pre = ctx.get("prefixes")
    for key, r in merged.items():
        text = ", ".join(r.yonalish)
        found, rest = [], []
        for nm in split_mfy_names(text, pre):
            k = resolve_mfy(ctx["keys"], nm)
            (found if k else rest).append(ctx["keys"][k] if k else nm)
        task = special_task(r.yonalish, pre)
        legal = not found and any(w in mfy_key(y) for y in r.yonalish for w in LEGAL_WORDS)
        did = match_person(ctx["drivers"], r.haydovchi) if r.haydovchi else None
        if did is not None and did in seen_d:
            did = None
        if did is not None:
            seen_d.add(did)
        elif r.haydovchi:
            unknown_drivers.append(r.haydovchi)
        unmatched += rest
        ids = list(dict.fromkeys(found))
        row = {"texnika": r.texnika, "driver_id": did, "driver_name": ctx["drivers"].get(did),
               "driver_text": r.haydovchi if did is None and r.haydovchi else None,
               "service": "legal" if legal or not (ids or rest) else "individual", "task": task,
               "mahalla_ids": ids, "mahalla_names": [ctx["names"][i] for i in ids], "mahallas": ", ".join(rest)[:500] or None}
        if isinstance(key, tuple):
            unlinked.append({"vehicle_id": None, "plate": None, "raw_plate": r.texnika.strip()[:40], "plate_key": key[1][:40],
                             "not_found": True, **row})
        else:
            rows.append({"vehicle_id": key, "plate": ctx["vehicles"][key], **row})
    return {"rows": rows, "unlinked": unlinked, "unknown_vehicles": unknown_vehicles, "unknown_drivers": unknown_drivers,
            "unmatched_mahallas": list(dict.fromkeys(unmatched)), "letter_warnings": letters}


async def _warn(db: AsyncSession, district_id: int, day: date, p: dict) -> int:
    """ТЕХ СВОДКА ogohlantirishlari GPS xodimi oynasiga (gps_alerts): «… mashinasi GPS tizimida topilmadi» (sv_missing) va
    «harflari mos emas — raqam bo'yicha olindi» (sv_letters). Kun + tuman + raqam bo'yicha takrorlanmaydi."""
    from app.db.base import utcnow
    from app.models import GpsAlert
    want: dict[str, dict] = {}
    for t in p["unknown_vehicles"]:
        want.setdefault(f"sv_missing:{plate_key(t)}"[:60], {"kind": "sv_missing", "vehicle_id": None, "note": t.strip()[:150]})
    for x in p["letter_warnings"]:
        want.setdefault(f"sv_letters:{plate_key(x['texnika'])}"[:60], {"kind": "sv_letters", "vehicle_id": x["vehicle_id"],
                                                                       "note": x["texnika"].strip()[:150]})
    if not want:
        return 0
    have = set((await db.execute(select(GpsAlert.key).where(GpsAlert.district_id == district_id, GpsAlert.day == day,
                                                            GpsAlert.key.in_(list(want))))).scalars())
    now = utcnow()
    n = 0
    for key, spec in want.items():
        if key not in have:
            db.add(GpsAlert(district_id=district_id, day=day, key=key, started_at=now, **spec))
            n += 1
    return n


async def _existing(db: AsyncSession, district_id: int, days: list[date]) -> set[date]:
    out = set((await db.execute(select(WorkSchedule.day).where(WorkSchedule.district_id == district_id,
                                                               WorkSchedule.day.in_(days)))).scalars())
    return out | set((await db.execute(select(WorkScheduleUnmatched.day).where(
        WorkScheduleUnmatched.district_id == district_id, WorkScheduleUnmatched.day.in_(days)))).scalars())


async def save_unlinked(db: AsyncSession, actor: User | None, district_id: int, day: date, items: list[dict]) -> None:
    """Kunning bog'lanmagan qatorlari to'liq almashtiriladi (svodka qayta import qilinganda)."""
    from sqlalchemy import delete
    await db.execute(delete(WorkScheduleUnmatched).where(WorkScheduleUnmatched.district_id == district_id,
                                                         WorkScheduleUnmatched.day == day))
    for x in items:
        db.add(WorkScheduleUnmatched(day=day, district_id=district_id, raw_plate=x["raw_plate"], plate_key=x["plate_key"],
                                     driver_id=x["driver_id"], driver_text=(x["driver_text"] or "")[:150] or None,
                                     service=x["service"], mahalla_ids=",".join(map(str, x["mahalla_ids"])) or None,
                                     mahallas=x["mahallas"], task=x["task"], created_by_id=actor.id if actor else None))


async def analyze(db: AsyncSession, district_id: int, content: bytes) -> dict:
    """Dry-run: fayldagi har kun bo'yicha natija; CRM'da shu kunga jadval bormi (almashtirish belgisi kerak)."""
    data = read(content)
    ctx = await _context(db, district_id)
    existing = await _existing(db, district_id, list(data))
    days = []
    for day in sorted(data):
        p = _plan_day(ctx, data[day])
        days.append({"day": day.isoformat(), "exists": day in existing, **p})
    return {"district_id": district_id, "days": days}


async def apply(db: AsyncSession, actor: User, district_id: int, content: bytes, days: list[date], replace: bool,
                reason: str | None = None) -> dict:
    """Tanlangan kunlarni yozadi. CRM'da jadvali bor kun — faqat replace=True bo'lsa almashtiriladi."""
    data = read(content)
    ctx = await _context(db, district_id)
    want = [d for d in dict.fromkeys(days) if d in data]
    if not want:
        raise invalid("svodka_no_days", "Import uchun kun tanlanmagan")
    existing = await _existing(db, district_id, want)
    written, skipped = [], []
    for day in sorted(want):
        if day in existing and not replace:
            skipped.append(day.isoformat())
            continue
        p = _plan_day(ctx, data[day])
        await schedule.save_day(db, actor, district_id, day, [
            {k: r[k] for k in ("vehicle_id", "driver_id", "service", "mahalla_ids", "mahallas", "driver_text", "task")}
            for r in p["rows"]], change_reason=reason)
        await save_unlinked(db, actor, district_id, day, p["unlinked"])
        warned = await _warn(db, district_id, day, p)
        written.append({"day": day.isoformat(), "rows": len(p["rows"]), "unlinked": len(p["unlinked"]), "warnings": warned})
    await db.commit()
    return {"written": written, "skipped_existing": skipped}
