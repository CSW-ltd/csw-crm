"""МСП va konteynerlar (PR-E1): tuman uchun SmartGPS'dagi alohida hisobot shablonlari → `gps_objects`. FAQAT O'QISH.

Windows agentidagi mahalla qoidasi bilan bir xil: har tumanning o'z shabloni bor (mahalla / МСП / konteyner / texnika),
shablon nomi admin panelida tanlanadi va bazada saqlanadi (`gps_sources.settings`, repoda emas). Shablondagi har jadvalning
geozona ro'yxati («gr<resurs>_<guruh>» — geozona guruhi, «<resurs>_<geozona>» yoki «<geozona>» — alohida geozona) o'qiladi:
- guruh orqali kelgan geozona — guruhi SmartGPS geozona guruhi nomi;
- alohida kelgan geozona — guruhi jadval nomi (bo'sh bo'lsa — shablon nomi).
Obyekt markazi qaysi mahalla chegarasi ichida bo'lsa — o'sha mahalla."""
import json
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import utcnow
from app.models import Geozone, GpsObject, GpsSource, Mahalla, MahallaGeozone
from app.services.geo import in_polygon

KINDS = ("msp", "kon")
TEMPLATE_KEYS = ("mahalla", "msp", "kon", "texnika", "tezlik", "msp_tashrif", "kon_tashrif")
# texnika — motochas, tezlik — tezlik buzilishi (PR-F); *_tashrif — МСП / konteyner tashrif shablonlari (H3, agent hisobot_tashrif)
F_REPORTS = 0x2000
MAX_SEEN = 500
_REF = re.compile(r"(gr)?(?:(\d+)_)?(\d+)")


def tnorm(s: str | None) -> str:
    return " ".join(str(s or "").lower().split())


def settings_of(src: GpsSource) -> dict:
    try:
        v = json.loads(src.settings or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}


def templates_of(src: GpsSource) -> dict[str, str]:
    t = settings_of(src).get("templates") or {}
    return {k: str(t[k]) for k in TEMPLATE_KEYS if isinstance(t, dict) and t.get(k)}


def seen_templates(resources: list[dict]) -> list[str]:
    """SmartGPS'dagi barcha hisobot shablonlari nomi (admin ro'yxatdan tanlashi uchun)."""
    return sorted({str(t.get("n")).strip() for r in resources for t in (r.get("rep") or {}).values() if t.get("n")}, key=str.casefold)[:MAX_SEEN]


def find_template(resources: list[dict], name: str) -> tuple[int, int] | None:
    want = tnorm(name)
    for r in resources:
        for t in (r.get("rep") or {}).values():
            if tnorm(t.get("n")) == want and t.get("id") is not None:
                return int(r["id"]), int(t["id"])
    return None


def _clean(label: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"^\(\d+\)\s*|✅", " ", str(label or ""))).strip()


def parse_template(tpl: dict, res_id: int) -> list[tuple[str, list[tuple[int, int]], list[tuple[int, int]]]]:
    """[(jadval nomi, [(resurs, guruh)], [(resurs, geozona)])] — geozona ro'yxati bor jadvallar."""
    out = []
    for tb in tpl.get("tbl") or []:
        try:
            p = json.loads(tb.get("p") or "{}")
        except ValueError:
            continue
        raw = p.get("geozones") if isinstance(p, dict) else None
        if not isinstance(raw, str) or not raw.strip():
            continue
        groups, zones = [], []
        for part in raw.split(","):
            m = _REF.fullmatch(part.strip())
            if not m:
                continue
            rid = int(m.group(2)) if m.group(2) else res_id
            (groups if m.group(1) else zones).append((rid, int(m.group(3))))
        if groups or zones:
            out.append((_clean(tb.get("l")), groups, zones))
    return out


def resolve(tables, group_members: dict[tuple[int, int], tuple[str, list[int]]], fallback: str) -> dict[tuple[int, int], str]:
    """{(resurs, geozona): guruh nomi}. Bir geozona bir nechta joyda bo'lsa — birinchisi."""
    out: dict[tuple[int, int], str] = {}
    for label, groups, zones in tables:
        for rid, gid in groups:
            g = group_members.get((rid, gid))
            if g:
                for zid in g[1]:
                    out.setdefault((rid, zid), g[0])
        for rid, zid in zones:
            out.setdefault((rid, zid), label or fallback)
    return out


def _center(z: Geozone) -> tuple[float, float]:
    c = json.loads(z.coords)
    if z.kind == "circle":
        return float(c[1]), float(c[0])
    pts = c  # poligon / chiziq: [[lng, lat], ...]
    return sum(p[1] for p in pts) / len(pts), sum(p[0] for p in pts) / len(pts)


async def _boundaries(db: AsyncSession, district_id: int) -> list[tuple[int, tuple, list]]:
    q = (select(Mahalla.id, Geozone).join(MahallaGeozone, MahallaGeozone.mahalla_id == Mahalla.id)
         .join(Geozone, Geozone.id == MahallaGeozone.geozone_id)
         .where(Mahalla.district_id == district_id, Mahalla.is_active.is_(True), MahallaGeozone.role == "boundary",
                Geozone.kind == "polygon", Geozone.is_active.is_(True)))
    return [(mid, (g.min_lat, g.max_lat, g.min_lng, g.max_lng), [(p[1], p[0]) for p in json.loads(g.coords)])
            for mid, g in (await db.execute(q)).all()]


async def upsert(db: AsyncSession, src: GpsSource, kind: str, found: dict[tuple[int, int], str]) -> dict:
    """Shu manba va turdagi obyektlar: yangilari qo'shiladi, o'zgargani yangilanadi, yo'qolgani faolsizlanadi."""
    zones = {(z.ext_resource_id, z.ext_id): z for z in (await db.execute(select(Geozone).where(
        Geozone.source_id == src.id, Geozone.is_active.is_(True)))).scalars()}
    existing = {o.geozone_id: o for o in (await db.execute(select(GpsObject).where(
        GpsObject.district_id == src.district_id, GpsObject.source_id == src.id, GpsObject.kind == kind))).scalars()}
    bounds = await _boundaries(db, src.district_id)
    n = {"total": 0, "groups": 0, "new": 0, "changed": 0, "deactivated": 0, "missing_zones": 0}
    seen, groups = set(), set()
    for key, group in found.items():
        z = zones.get(key)
        if z is None:
            n["missing_zones"] += 1
            continue
        lat, lng = _center(z)
        mid = next((m for m, (a, b, c, d), pts in bounds if a <= lat <= b and c <= lng <= d and in_polygon(lat, lng, pts)), None)
        name, group = (z.name or f"#{z.ext_id}")[:200], group[:200]
        seen.add(z.id)
        groups.add(group)
        o = existing.get(z.id)
        if o is None:
            db.add(GpsObject(district_id=src.district_id, source_id=src.id, kind=kind, geozone_id=z.id, name=name,
                             group_name=group, mahalla_id=mid, is_active=True, updated_at=utcnow()))
            n["new"] += 1
        elif (o.name, o.group_name, o.mahalla_id, o.is_active) != (name, group, mid, True):
            o.name, o.group_name, o.mahalla_id, o.is_active = name, group, mid, True
            n["changed"] += 1
    held = {z.id for z in zones.values() if z.gone_at is not None or z.crm_state in ("new", "edited")}  # ommaviy o'chirish himoyasi — admin tasdig'igacha faol
    for zid, o in existing.items():
        if zid not in seen and o.is_active and zid not in held:
            o.is_active = False
            n["deactivated"] += 1
    n["total"], n["groups"] = len(seen), len(groups)
    return n
