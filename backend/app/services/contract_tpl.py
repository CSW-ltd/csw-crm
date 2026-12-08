"""Shartnoma shablonlari (B1, qaror 2026-12-07): bazada, versiyalar bilan; admin panelida tahrirlanadi.

- Shablon = viloyat (yetkazib beruvchi; bo'sh — standart, alohida shabloni yo'q viloyatlar uchun) + tur (main | amendment).
- Versiya — bloklar (app.services.contract_doc formatida) `{kalit}` o'rinbosarlari bilan. «Saqlash» — yangi versiya va u faol;
  eski versiyalar o'zgarmaydi, istalganini qayta faollashtirish mumkin.
- Shartnoma hujjati: imzoga yuborilgan / tasdiqlangan shartnoma — o'z versiyasi (`contracts.template_version_id`, qulf);
  loyiha — o'z viloyatining faol versiyasi.
- 1-versiya — app/services/contract_templates.py (migratsiya 0038; bo'sh bazada — birinchi murojaatda)."""
import json
import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid, not_found
from app.models import Contract, ContractTemplate, ContractTemplateVersion, Provider, User
from app.models.enums import SituationLevel
from app.services import contract_templates as legacy
from app.services import situation

KINDS = ("main", "amendment")
BLOCK_TYPES = ("title", "pair", "h", "p", "table", "req", "sign")
PH = re.compile(r"\{(\w+)\}")
# D1: brend nomi (customer_name da ham qavsda bor); D2b: o'zini o'zi band qilgan — JSHSHIR, «STIR / JSHSHIR» yorlig'i, karta bilan to'lov bandi
KEYS = [*legacy.KEYS, "customer_brand", "customer_pinfl", "customer_id_label", "customer_id", "payment_clause"]
MAX_BLOCKS = 400


def fill(x, ctx: dict):
    """Bloklardagi `{kalit}` → qiymat (noma'lum kalit o'zgarishsiz qoladi)."""
    if isinstance(x, str):
        return PH.sub(lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0), x)
    if isinstance(x, list):
        return [fill(y, ctx) for y in x]
    if isinstance(x, dict):
        return {k: fill(v, ctx) for k, v in x.items()}
    return x


def drop_empty(blocks: list) -> list:
    """To'ldirilgandan keyin bo'sh qolgan paragraflar chiqarilmaydi (masalan, yuridik shaxsda `{payment_clause}`)."""
    return [b for b in blocks if not (b and b[0] == "p" and isinstance(b[1], str) and not b[1].strip())]


def with_self_employed(blocks: list) -> tuple[list, bool]:
    """D2b: shablonga o'zini o'zi band qilganlar uchun o'rinbosarlar (yangi versiya uchun; mavjud versiya o'zgarmaydi):
    buyurtmachi rekvizitlarida `{customer_stir}` → `{customer_id_label}: {customer_id}` (STIR yoki JSHSHIR);
    narx (`{price}`) bandidan keyin `{payment_clause}` paragrafi (yuridik shaxsda bo'sh — chiqarilmaydi)."""
    out, changed = json.loads(json.dumps(blocks)), False
    for b in out:
        if b and b[0] == "req" and isinstance(b[1], dict):
            for pair in b[1].get("right", []):
                if pair[1].strip() == "{customer_stir}":
                    pair[0], pair[1], changed = "{customer_id_label}", "{customer_id}", True
    if not any("{payment_clause}" in s for s in _strings(out)):
        i = next((i for i, b in enumerate(out) if b and b[0] == "p" and "{price}" in b[1]), None)
        if i is not None:
            out.insert(i + 1, ["p", "{payment_clause}"])
            changed = True
    return out, changed


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, list):
        for y in x:
            yield from _strings(y)
    elif isinstance(x, dict):
        for y in x.values():
            yield from _strings(y)


def validate(blocks) -> list:
    """Bloklar tuzilishi va o'rinbosarlar tekshiruvi; xato — `bad_contract_template` (sabab bilan) yoki `unknown_placeholder`."""
    def bad(msg: str):
        raise invalid("bad_contract_template", msg)
    if not isinstance(blocks, list) or not blocks:
        bad("Shablon bo'sh")
    if len(blocks) > MAX_BLOCKS:
        bad(f"Ko'pi bilan {MAX_BLOCKS} blok")
    for i, b in enumerate(blocks, 1):
        if not isinstance(b, list) or not b or b[0] not in BLOCK_TYPES:
            bad(f"{i}-blok: noma'lum tur")
        t = b[0]
        if t in ("title", "h", "p") and (len(b) != 2 or not isinstance(b[1], str)):
            bad(f"{i}-blok: matn kerak")
        if t == "pair" and (len(b) != 3 or not all(isinstance(x, str) for x in b[1:])):
            bad(f"{i}-blok: ikki matn kerak")
        if t == "sign" and len(b) != 1:
            bad(f"{i}-blok: imzo blokida qiymat bo'lmaydi")
        if t == "table":
            s = b[1] if len(b) == 2 and isinstance(b[1], dict) else bad(f"{i}-blok: jadval")
            head, rows, foot = s.get("head"), s.get("rows"), s.get("foot")
            n = len(head) if isinstance(head, list) else 0
            if not n or not all(isinstance(x, str) for x in head):
                bad(f"{i}-blok: jadval sarlavhasi")
            for r in (rows or []) + ([foot] if foot else []):
                if not isinstance(r, list) or len(r) != n or not all(isinstance(x, str) for x in r):
                    bad(f"{i}-blok: jadval qatorlari ustunlar soniga teng bo'lsin ({n})")
            w = s.get("widths")
            if w is not None and (not isinstance(w, list) or len(w) != n or not all(isinstance(x, (int, float)) and x > 0 for x in w)):
                bad(f"{i}-blok: ustun kengliklari")
        if t == "req":
            s = b[1] if len(b) == 2 and isinstance(b[1], dict) else bad(f"{i}-blok: rekvizitlar")
            for side in ("left", "right"):
                if not isinstance(s.get(f"{side}_title"), str) or not isinstance(s.get(side), list) or not all(
                        isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p) for p in s[side]):
                    bad(f"{i}-blok: rekvizitlar ({side})")
    unknown = sorted({m for x in _strings(blocks) for m in PH.findall(x)} - set(KEYS))
    if unknown:
        raise invalid("unknown_placeholder", "Noma'lum o'rinbosar: " + ", ".join("{" + k + "}" for k in unknown))
    return blocks


async def ensure_defaults(db: AsyncSession) -> None:
    """Bo'sh baza (testlar, yangi o'rnatish): 0038 migratsiyasidagidek 1-versiyalar."""
    if (await db.execute(select(func.count(ContractTemplate.id)))).scalar():
        return

    async def add(pid, name, build):
        t = ContractTemplate(provider_id=pid, kind="main", name=name)
        db.add(t)
        await db.flush()
        db.add(ContractTemplateVersion(template_id=t.id, version=1, is_active=True, note="1-versiya — avvalgi shablon",
                                       blocks=json.dumps(legacy.placeholder_blocks(build), ensure_ascii=False)))
    await add(None, "Standart shartnoma", legacy.DEFAULT[1])
    for p in (await db.execute(select(Provider))).scalars():
        key, build = legacy.BY_PROVIDER.get(p.code or "", legacy.DEFAULT)
        if build is not legacy.DEFAULT[1]:
            await add(p.id, "Ommaviy shartnoma" if key == "ommaviy" else f"Shartnoma ({p.code})", build)
    await db.flush()


async def active_version(db: AsyncSession, provider_id: int | None, kind: str = "main") -> ContractTemplateVersion:
    """D1 (qaror 2026-12-07): respublika bo'yicha yagona shablon — viloyat shablonlari arxivda (faqat ularda qulflangan shartnomalar uchun).
    `provider_id` moslik uchun qoldirilgan, tanlovga ta'sir qilmaydi."""
    await ensure_defaults(db)
    for pid in (None,):
        q = (select(ContractTemplateVersion).join(ContractTemplate, ContractTemplate.id == ContractTemplateVersion.template_id)
             .where(ContractTemplate.kind == kind, ContractTemplateVersion.is_active.is_(True),
                    ContractTemplate.provider_id.is_(None) if pid is None else ContractTemplate.provider_id == pid))
        v = (await db.execute(q)).scalars().first()
        if v:
            return v
    if kind != "main":
        return await active_version(db, provider_id, "main")
    raise not_found("contract_template")


async def version_for(db: AsyncSession, ct: Contract, provider_id: int | None) -> ContractTemplateVersion:
    if ct.template_version_id:
        v = await db.get(ContractTemplateVersion, ct.template_version_id)
        if v:
            return v
    return await active_version(db, provider_id)


async def lock(db: AsyncSession, ct: Contract, provider_id: int | None) -> None:
    """Imzoga yuborilganda / mavjud shartnoma kiritilganda — versiya qulflanadi."""
    if not ct.template_version_id:
        ct.template_version_id = (await active_version(db, provider_id)).id


def blocks_of(v: ContractTemplateVersion) -> list:
    return json.loads(v.blocks)


# ---------------------------------------------------------------- admin
async def listing(db: AsyncSession) -> list[dict]:
    await ensure_defaults(db)
    await db.commit()
    provs = {p.id: p for p in (await db.execute(select(Provider))).scalars()}
    vers: dict[int, list[ContractTemplateVersion]] = {}
    for v in (await db.execute(select(ContractTemplateVersion).order_by(ContractTemplateVersion.version.desc()))).scalars():
        vers.setdefault(v.template_id, []).append(v)
    used = dict((await db.execute(select(Contract.template_version_id, func.count(Contract.id))
                                  .where(Contract.template_version_id.is_not(None)).group_by(Contract.template_version_id))).all())
    users = {u.id: u.full_name for u in (await db.execute(select(User).where(User.id.in_(
        {v.created_by_id for lst in vers.values() for v in lst if v.created_by_id} or {-1})))).scalars()}
    out = []
    for t in (await db.execute(select(ContractTemplate).order_by(ContractTemplate.provider_id.is_not(None), ContractTemplate.id))).scalars():
        p = provs.get(t.provider_id)
        out.append({"id": t.id, "name": t.name, "kind": t.kind, "provider_id": t.provider_id, "provider": p.name if p else None,
                    "archived": t.provider_id is not None,
                    "versions": [{"id": v.id, "version": v.version, "active": v.is_active, "note": v.note, "by": users.get(v.created_by_id),
                                  "at": v.created_at.isoformat(timespec="seconds"), "contracts": used.get(v.id, 0)} for v in vers.get(t.id, [])]})
    return out


async def get_version(db: AsyncSession, version_id: int) -> dict:
    v = await db.get(ContractTemplateVersion, version_id)
    if v is None:
        raise not_found("contract_template")
    return {"id": v.id, "template_id": v.template_id, "version": v.version, "active": v.is_active, "note": v.note, "blocks": blocks_of(v)}


async def create(db: AsyncSession, actor: User, provider_id: int | None, kind: str, name: str) -> dict:
    """Yangi shablon — standart shablonning faol versiyasidan nusxa (1-versiya)."""
    if kind not in KINDS:
        raise invalid("bad_kind", "Tur: " + ", ".join(KINDS))
    if provider_id is not None:
        raise invalid("single_template", "Shablon respublika bo'yicha yagona — viloyat shabloni yaratilmaydi")
    dup = (await db.execute(select(ContractTemplate.id).where(ContractTemplate.kind == kind, ContractTemplate.provider_id.is_(None)
                                                             if provider_id is None else ContractTemplate.provider_id == provider_id))).first()
    if dup:
        raise conflict("template_exists", "Bu viloyat va tur uchun shablon bor")
    base = await active_version(db, provider_id, "main")
    t = ContractTemplate(provider_id=provider_id, kind=kind, name=name.strip()[:150] or "Shablon")
    db.add(t)
    await db.flush()
    db.add(ContractTemplateVersion(template_id=t.id, version=1, is_active=True, blocks=base.blocks, created_by_id=actor.id,
                                   note="Nusxa: standart shablon"))
    _log(db, actor, t, 1, "yaratildi")
    await db.commit()
    return {"id": t.id}


async def save_version(db: AsyncSession, actor: User, template_id: int, blocks: list, note: str | None) -> dict:
    t = await db.get(ContractTemplate, template_id)
    if t is None:
        raise not_found("contract_template")
    _editable(t)
    validate(blocks)
    n = (await db.execute(select(func.max(ContractTemplateVersion.version)).where(ContractTemplateVersion.template_id == t.id))).scalar() or 0
    await _deactivate(db, t.id)
    v = ContractTemplateVersion(template_id=t.id, version=n + 1, is_active=True, blocks=json.dumps(blocks, ensure_ascii=False),
                                note=(note or "").strip()[:300] or None, created_by_id=actor.id)
    db.add(v)
    _log(db, actor, t, n + 1, "yangi versiya saqlandi")
    await db.commit()
    return {"id": v.id, "version": v.version}


async def activate(db: AsyncSession, actor: User, template_id: int, version_id: int) -> None:
    v = await db.get(ContractTemplateVersion, version_id)
    if v is None or v.template_id != template_id:
        raise not_found("contract_template")
    _editable(await db.get(ContractTemplate, template_id))
    await _deactivate(db, template_id)
    v.is_active = True
    _log(db, actor, await db.get(ContractTemplate, template_id), v.version, "faollashtirildi")
    await db.commit()


def _editable(t: ContractTemplate) -> None:
    if t.provider_id is not None:
        raise conflict("template_archived", "Viloyat shabloni arxivda — respublika shablonini tahrirlang")


async def _deactivate(db: AsyncSession, template_id: int) -> None:
    for x in (await db.execute(select(ContractTemplateVersion).where(ContractTemplateVersion.template_id == template_id,
                                                                     ContractTemplateVersion.is_active.is_(True)))).scalars():
        x.is_active = False


def _log(db: AsyncSession, actor: User, t: ContractTemplate, version: int, what: str) -> None:
    situation.add(db, SituationLevel.info, "contract_template_changed", f"Shartnoma shabloni «{t.name}» — {version}-versiya {what} ({actor.full_name})",
                  params={"name": t.name, "version": version, "what": what, "by": actor.full_name}, actor_id=actor.id)


SAMPLE = {"number": "SH-2026/0001", "place": "Test tumani", "date": "01.01.2026", "valid_from": "01.01.2026", "valid_to": "31.12.2026",
          "vf_d": "01", "vf_m": "01", "vf_y": "2026", "vt_d": "31", "vt_m": "12", "vt_y": "2026",
          "provider_name": "\"Test tozalik\" MChJ (namuna)", "provider_director": "A. Namunaviy", "provider_address": "Test sh., 1-uy",
          "provider_phone": "+998 00 000 00 00", "provider_inn": "300000000", "provider_oked": "38110", "provider_account": "20208000000000000001",
          "provider_bank": "Namuna bank", "provider_mfo": "00000", "customer_name": "\"Namuna savdo\" MChJ («Namuna»)", "customer_brand": "Namuna", "customer_director": "B. Namunaviy",
          "customer_address": "Test sh., 2-uy", "customer_phone": "+998 00 000 00 01", "customer_stir": "300000001", "customer_oked": "47110",
          "customer_account": "20208000000000000002", "customer_bank": "Namuna bank", "customer_mfo": "00000",
          "object_address": "Test sh., 2-uy", "cadastre": "______", "cadastre_clause": "", "ownership": "mulk",
          "ownership_text": "mulk huquqi asosida tegishli", "qty": "12", "unit": "oy", "unit_net": "100 000,00", "net": "1 200 000,00",
          "vat": "144 000,00", "total": "1 344 000,00", "total_words": "bir million uch yuz qirq to‘rt ming so‘m 00 tiyin",
          "price": "112 000", "price_words": "bir yuz o‘n ikki ming",
          "customer_pinfl": "", "customer_id_label": "СТИР", "customer_id": "300000001", "payment_clause": ""}


def preview(blocks: list) -> list:
    return drop_empty(fill(validate(blocks), SAMPLE))
