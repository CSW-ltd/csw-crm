"""Geozona huquqlari (G1b-2, qaror 2026-12-22/23) — GPS rol rahbari / admin tugun (papka) yoki bitta geozonaga qoida qo'yadi.

- Qoida: nishon × xodim (`user_id` NULL — barcha dispetcherlar) × amal (`ACTIONS`) × ruxsat / taqiq; qamrov (papkada): `both` — o'zi va
  ichidagilar, `self` — faqat o'zi, `inside` — faqat ichidagilar. «Merosdan» — yozuv yo'q.
- Eng yaqini ustun: geozona > yaqin papka > yuqori papka; bir darajada aniq xodim > barcha dispetcherlar.
- Geozona bir nechta papkada: har yo'lning g'olib qoidasi olinadi; aniqroq papka o'zining ustidagi papka qoidasini bekor qiladi
  (har geozona SmartGPS avto papkasida ham turadi — aks holda ichki papkadagi ruxsat ishlamasdi), qolganlari zid bo'lsa — TAQIQ.
- Qoida yo'q: Ko'rish / Yaratish / O'zgartirish / O'chirish ochiq, Tasdiqsiz yopiq; mahalla papkasi, chegarasi va tayoqchalarida — faqat
  Ko'rish. Papka tarkibi (joylashtirish) — O'zgartirish qoidasi, lekin mahalla papkasida sukut bo'yicha ochiq (chizma o'zgarmaydi).
- Rahbar / admin cheklanmaydi; tuman doirasi (`access.scope`) alohida — qoida boshqa tumanni ochmaydi.
- Dispetcher papkani ko'chirib / o'chirib yoki tarkibini o'zgartirib cheklovdan chiqib keta olmaydi (`guard` → `rule_escape`).
- edit / delete / auto geozonaning o'zida — G1b-3 (`zone_requests`: chizish, tasdiq). «Bir marta» (`GeozoneGrant`) — mahalla papkasiga
  bir martalik O'zgartirish ruxsati, taqiqdan ustun, saqlanganda yopiladi."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import forbidden, invalid, not_found
from app.models import Geozone, GeozoneFolder, GeozoneFolderItem, GeozoneGrant, GeozoneRequest, GeozoneRule, GpsSource, User
from app.models.enums import Role
from app.services import access, situation

ACTIONS = ("view", "create", "edit", "delete", "auto")
SCOPES = ("both", "self", "inside")
ACTION_UZ = {"view": "Ko'rish", "create": "Yaratish (ichida)", "edit": "O'zgartirish", "delete": "O'chirish", "auto": "Tasdiqsiz"}


def _default(action: str, mahalla: bool) -> bool:
    if action == "auto":
        return False
    return action == "view" or not mahalla


@dataclass
class Rights:
    """Bitta foydalanuvchi uchun huquqlar «surati». ORM obyektlariga bog'liq emas — `guard` avvalgi holat bilan solishtiradi."""
    free: bool  # rahbar / admin — cheklovsiz
    user_id: int | None
    parent: dict[int, int | None] = field(default_factory=dict)
    mahalla: dict[int, bool] = field(default_factory=dict)
    fdist: dict[int, int | None] = field(default_factory=dict)
    dist_folder: dict[int, int] = field(default_factory=dict)
    shape: dict[int, int] = field(default_factory=dict)  # geozona → tuguni
    zfolders: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    rules: dict[tuple[str, int, str], dict[int | None, GeozoneRule]] = field(default_factory=lambda: defaultdict(dict))
    hidden: set[int] = field(default_factory=set)  # o'chirish so'ralgan — dispetcherga ko'rinmaydi (hisobda qatnashadi)
    _memo: dict[tuple[int, str], GeozoneRule | None] = field(default_factory=dict)

    def _at(self, kind: str, tid: int, action: str, place: str | None) -> GeozoneRule | None:
        got = self.rules.get((kind, tid, action))
        if not got:
            return None
        for uid in ((self.user_id, None) if self.user_id is not None else (None,)):
            r = got.get(uid)
            if r is not None and (place is None or r.scope in ("both", place)):
                return r
        return None

    def _up(self, fid: int | None, action: str) -> GeozoneRule | None:
        """Shu papka ICHIDAGI narsaga ta'sir qiladigan eng yaqin qoida."""
        if fid is None or fid not in self.parent:
            return None
        k = (fid, action)
        if k not in self._memo:
            self._memo[k] = self._at("f", fid, action, "inside") or self._up(self.parent[fid], action)
        return self._memo[k]

    def folder_rule(self, fid: int, action: str) -> GeozoneRule | None:
        return self._at("f", fid, action, "self") or self._up(self.parent.get(fid), action)

    def _above(self, a: int, b: int) -> bool:
        """a — b ning ustidagi papkami."""
        p = self.parent.get(b)
        while p is not None:
            if p == a:
                return True
            p = self.parent.get(p)
        return False

    def zone_rule(self, gid: int, did: int | None, action: str) -> GeozoneRule | None:
        own = self._at("g", gid, action, None)
        if own is not None:
            return own
        wins = [self._up(f, action) for f in self.zfolders.get(gid, ())]
        if gid in self.shape:
            wins.append(self.folder_rule(self.shape[gid], action))
        wins.append(self._up(self.dist_folder.get(did), action))
        uniq = {r.id: r for r in wins if r is not None}
        left = [r for r in uniq.values() if not any(self._above(r.folder_id, o.folder_id) for o in uniq.values() if o is not r)]
        return next((r for r in left if not r.allow), left[0] if left else None)

    def _folder_raw(self, fid: int, action: str) -> bool:
        r = self.folder_rule(fid, action)
        return r.allow if r is not None else _default(action, self.mahalla.get(fid, False))

    def folder(self, fid: int, action: str) -> bool:
        if self.free:
            return True
        return self._folder_raw(fid, "view") and (action == "view" or self._folder_raw(fid, action))

    def items(self, fid: int) -> bool:
        """Papka tarkibini o'zgartirish: aniq «O'zgartirish» taqiqi bo'lmasa — ochiq (mahalla papkasida ham)."""
        if self.free:
            return True
        r = self.folder_rule(fid, "edit")
        return self.folder(fid, "view") and (r is None or r.allow)

    def zone(self, gid: int, did: int | None, action: str, layer: str = "other") -> bool:
        if self.free:
            return True
        if gid in self.hidden:
            return False
        v = self.zone_rule(gid, did, "view")
        if v is not None and not v.allow:
            return False
        if action == "view":
            return True
        r = self.zone_rule(gid, did, action)
        return r.allow if r is not None else _default(action, layer in ("boundary", "stick"))

    def visible(self, zd: dict[int, int]) -> dict[int, int]:
        if self.free or not (self.hidden or any(k[2] == "view" for k in self.rules)):
            return zd
        return {g: d for g, d in zd.items() if self.zone(g, d, "view")}


async def load(db: AsyncSession, user: User | None, *, as_staff: bool = False) -> Rights:
    """user — tekshirilayotgan xodim; None (as_staff) — «barcha dispetcherlar» umumiy holati."""
    r = Rights(free=not as_staff and user is not None and access.scope(user) is None, user_id=user.id if user is not None else None)
    if r.free:
        return r
    f = GeozoneFolder
    for fid, pid, did, level, mid, auto, gid in (await db.execute(select(f.id, f.parent_id, f.district_id, f.level, f.mahalla_id, f.auto,
                                                                         f.geozone_id))).all():
        r.parent[fid], r.fdist[fid], r.mahalla[fid] = pid, did, bool(auto and mid is not None)
        if level == "district" and did is not None:
            r.dist_folder[did] = fid
        if gid is not None:
            r.shape[gid] = fid
    q = select(GeozoneRule).where(GeozoneRule.user_id.is_(None) if user is None
                                  else (GeozoneRule.user_id.is_(None) | (GeozoneRule.user_id == user.id)))
    for x in (await db.execute(q)).scalars():
        kind, tid = ("f", x.folder_id) if x.folder_id is not None else ("g", x.geozone_id)
        r.rules[(kind, tid, x.action)][x.user_id] = x
    if not as_staff:
        r.hidden = set((await db.execute(select(GeozoneRequest.geozone_id).where(
            GeozoneRequest.state == "pending", GeozoneRequest.kind == "delete", GeozoneRequest.geozone_id.is_not(None)))).scalars())
    if r.rules:
        for fid, gid in (await db.execute(select(GeozoneFolderItem.folder_id, GeozoneFolderItem.geozone_id))).all():
            r.zfolders[gid].add(fid)
    return r


async def guard(db: AsyncSession, actor: User, before: Rights) -> None:
    """Dispetcher daraxtni o'zgartirgach (flush, commit'dan oldin) biror huquqi kengaysa — amal rad etiladi."""
    if before.free or not before.rules:
        return
    from app.services.gps import zone_tree
    await db.flush()
    after = await load(db, actor)
    dids = access.scope(actor) or set()
    gain = any(after.folder(fid, a) and not before.folder(fid, a) for fid in after.parent
               if fid in before.parent and after.fdist[fid] in dids for a in ACTIONS)
    if not gain:
        zd = await zone_tree._zone_districts(db, dids)
        moved = {g: d for g, d in zd.items() if before.zfolders.get(g) != after.zfolders.get(g) or before.shape.get(g) != after.shape.get(g)
                 or any(before.zone_rule(g, d, a) is not after.zone_rule(g, d, a) for a in ACTIONS)}
        layer = await zone_tree._layers(db, set(moved))
        gain = any(after.zone(g, d, a, layer.get(g, "other")) and not before.zone(g, d, a, layer.get(g, "other"))
                   for g, d in moved.items() for a in ACTIONS)
    if gain:
        raise invalid("rule_escape", "Bu amal rahbar qo'ygan cheklovni chetlab o'tadi — GPS rahbariga murojaat qiling")


# --- rahbar / admin: qoidalarni ko'rish va qo'yish ------------------------------------------------------------------------------

def _boss(actor: User) -> None:
    if access.scope(actor) is not None:
        raise forbidden("Geozona huquqlarini faqat GPS rol rahbari yoki admin belgilaydi")


async def _target(db: AsyncSession, folder_id: int | None, geozone_id: int | None) -> tuple[str, int, str, int | None, int | None]:
    """(turi, id, nomi, tuman, viloyat)"""
    if (folder_id is None) == (geozone_id is None):
        raise invalid("rule_target", "Bitta papka yoki bitta geozona tanlanadi")
    if folder_id is not None:
        f = await db.get(GeozoneFolder, folder_id)
        if f is None:
            raise not_found("Guruh")
        return "f", f.id, f.name, f.district_id, f.region_id
    g = await db.get(Geozone, geozone_id)
    src = await db.get(GpsSource, g.source_id) if g else None
    if g is None or src is None or src.district_id is None:
        raise not_found("Geozona")
    return "g", g.id, g.name or f"#{g.ext_id}", src.district_id, None


async def _staff(db: AsyncSession, district_id: int | None, region_id: int | None) -> list[User]:
    from app.models import District
    us = [u for u in (await db.execute(select(User).where(User.role == Role.gps, User.is_active.is_(True)).order_by(User.full_name))).scalars()
          if not access.is_head(u)]
    if district_id is not None:
        return [u for u in us if district_id in u.district_ids]
    if region_id is not None:
        ds = set((await db.execute(select(District.id).where(District.region_id == region_id))).scalars())
        return [u for u in us if ds & set(u.district_ids)]
    return us


async def get(db: AsyncSession, actor: User, folder_id: int | None, geozone_id: int | None, user_id: int | None) -> dict:
    """Nishondagi qoidalar va tanlangan xodim uchun amaldagi natija (qaysi papkadan kelgani bilan)."""
    _boss(actor)
    kind, tid, name, did, rid = await _target(db, folder_id, geozone_id)
    staff = await _staff(db, did, rid)
    who = next((u for u in staff if u.id == user_id), None)
    if user_id is not None and who is None:
        raise invalid("rule_user", "Xodim bu tuman GPS dispetcheri emas")
    col = GeozoneRule.folder_id if kind == "f" else GeozoneRule.geozone_id
    rows = list((await db.execute(select(GeozoneRule).where(col == tid))).scalars())
    names = {u.id: u.full_name for u in (await db.execute(select(User).where(
        User.id.in_({r.user_id for r in rows if r.user_id} or {-1})))).scalars()}
    from app.services.gps import zone_tree
    r = await load(db, who, as_staff=True)
    layer = (await zone_tree._layers(db, {tid})).get(tid, "other") if kind == "g" else "other"
    fnames = dict((await db.execute(select(GeozoneFolder.id, GeozoneFolder.name))).all())
    eff = {}
    for a in ACTIONS:
        x = r.folder_rule(tid, a) if kind == "f" else r.zone_rule(tid, did, a)
        eff[a] = {"allow": r.folder(tid, a) if kind == "f" else r.zone(tid, did, a, layer),
                  "source": None if x is None else ("own" if (x.folder_id if kind == "f" else x.geozone_id) == tid else "folder"),
                  "from": fnames.get(x.folder_id) if x is not None and x.folder_id is not None else None,
                  "personal": x is not None and x.user_id is not None}
    once = None
    if kind == "f" and r.mahalla.get(tid):
        once = [{"id": x.id, "user_id": x.user_id, "user": n, "at": x.granted_at.isoformat()} for x, n in (await db.execute(
            select(GeozoneGrant, User.full_name).outerjoin(User, User.id == GeozoneGrant.user_id)
            .where(GeozoneGrant.folder_id == tid, GeozoneGrant.used_at.is_(None)).order_by(GeozoneGrant.id))).all()]
    return {"once": once, "kind": "folder" if kind == "f" else "zone", "id": tid, "name": name, "staff": [{"id": u.id, "name": u.full_name} for u in staff],
            "rules": [{"user_id": x.user_id, "user": names.get(x.user_id), "action": x.action, "allow": x.allow, "scope": x.scope}
                      for x in sorted(rows, key=lambda x: (x.user_id or 0, ACTIONS.index(x.action)))],
            "effective": eff}


async def put(db: AsyncSession, actor: User, folder_id: int | None, geozone_id: int | None, user_id: int | None,
              items: list[tuple[str, bool | None, str]]) -> dict:
    """items: [(amal, ruxsat / taqiq / None — merosdan, qamrov)] — faqat yuborilgan amallar o'zgaradi."""
    _boss(actor)
    kind, tid, name, did, rid = await _target(db, folder_id, geozone_id)
    who = None
    if user_id is not None:
        who = next((u for u in await _staff(db, did, rid) if u.id == user_id), None)
        if who is None:
            raise invalid("rule_user", "Xodim bu tuman GPS dispetcheri emas")
    done = []
    for action, allow, scope in items:
        if action not in ACTIONS or scope not in SCOPES:
            raise invalid("rule_value", "Noto'g'ri amal yoki qamrov")
        key = f"{kind}{tid}:{user_id or 'all'}:{action}"
        x = (await db.execute(select(GeozoneRule).where(GeozoneRule.rule_key == key))).scalar_one_or_none()
        if kind == "g":
            scope = "self"
        if (x is None and allow is None) or (x is not None and x.allow == allow and x.scope == scope):
            continue
        if allow is None:
            await db.delete(x)
        elif x is None:
            db.add(GeozoneRule(rule_key=key, folder_id=tid if kind == "f" else None, geozone_id=tid if kind == "g" else None, user_id=user_id,
                               action=action, allow=allow, scope=scope, created_by_id=actor.id))
        else:
            x.allow, x.scope, x.created_by_id = allow, scope, actor.id
        await db.flush()
        done.append(f"{ACTION_UZ[action]} — {'merosdan' if allow is None else 'ruxsat' if allow else 'taqiq'}")
    if done:
        target = f"{'papka' if kind == 'f' else 'geozona'} «{name}»"
        whom = who.full_name if who else "barcha dispetcherlar"
        situation.activity(db, "act_geozone_rule", f"Geozona huquqi: {target}, {whom}: {'; '.join(done)} — {actor.full_name}",
                           params={"target": name, "user": whom, "by": actor.full_name}, district_id=did, actor_id=actor.id)
    await db.commit()
    return {"changed": len(done)}


async def drop_folder(db: AsyncSession, folder_id: int) -> None:
    await db.execute(delete(GeozoneRule).where(GeozoneRule.folder_id == folder_id))
