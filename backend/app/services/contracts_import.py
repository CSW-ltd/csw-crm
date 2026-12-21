"""Mavjud (qo'lda tuzilgan) shartnomalarni Excel orqali kiritish (avval sinov). Bittalab forma — contracts.create_existing.

Yangi shartnoma bilan bir xil to'liq ma'lumot (rekvizitlar majburiy). Har bir shartnoma «Tugallanmagan»da asl PDF'ini kutadi;
PDF yuklangach buxgalter navbatiga tushadi va bittalab tasdiqlanadi. source = import, tarixda «imported».
Korxona: tuman + STIR (yoki tuman + nom) bo'yicha topiladi, topilmasa yaratiladi.
J (2026-12-14): «STIR» ustunida 14 raqam — JSHSHIR, o'zini o'zi band qilgan (kind=self_employed; direktor va bank rekvizitlari ixtiyoriy). Kub turidagi shartnomada hisob — ta'rif bo'yicha.
"""
import io
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import conflict, invalid, not_found
from app.db.base import utcnow
from app.models import Contract, ContractEvent, Customer, District, User
from app.models.enums import CLOSED_CONTRACT_TYPES, ContractType, LocationStatus
from app.services import access, situation
from app.services.geo import coords_error
from app.services.tariffs import price_for
from app.services.customer_service import _check_stir
from app.services.normalize import format_phone, key as name_key, place_key
from app.services.customer_import import next_fixed_no_start

TYPES = {"kub": ContractType.by_volume, "hajm": ContractType.by_volume, "by_volume": ContractType.by_volume,
         "reys": ContractType.per_trip, "per_trip": ContractType.per_trip, "oylik": ContractType.monthly, "abonent": ContractType.monthly,
         "monthly": ContractType.monthly, "bir martalik": ContractType.one_off, "one_off": ContractType.one_off}


async def _check(db: AsyncSession, cust: Customer, number: str, platform_id: str | None, ctype: ContractType, price, vf: date, vt: date,
                 seen_numbers: set[str] | None = None) -> str | None:
    """Xato kodi yoki None."""
    from app.services.contracts import _overlap
    if vt < vf:
        return "bad_dates"
    if ctype != ContractType.by_volume and not price:
        return "price_required"
    if (seen_numbers is not None and number in seen_numbers) or (await db.execute(select(Contract.id).where(Contract.number == number))).first():
        return "contract_number_taken"
    if platform_id and (await db.execute(select(Contract.id).where(Contract.platform_id == platform_id))).first():
        return "platform_id_taken"
    if cust.id and await _overlap(db, cust.id, vf, vt, None):
        return "overlap"
    return None


def _make(cust_id: int, actor: User, number: str, platform: str | None, platform_id: str | None, ctype: ContractType, price, volume,
          signed_on: date, vf: date, vt: date, method: str, source: str) -> Contract:
    return Contract(customer_id=cust_id, number=number, platform=platform if platform_id else None, platform_id=platform_id or None,
                    type=ctype, price=price, annual_volume=volume, signed_on=signed_on, valid_from=vf, valid_to=vt, sign_method=method,
                    status="draft", is_active=False, created_by_id=actor.id,  # PDF yuklangach — buxgalter tasdig'iga
                    source=source, events=[ContractEvent(actor_id=actor.id, action="imported")])


def _len(model, col: str) -> int:
    return model.__table__.c[col].type.length


# (xato maydoni, model, ustun) — qiymat ustun uzunligidan oshsa sinovda `too_long` (MySQL «Data too long» → 500 bo'lmasin)
LIMITS = [("name", Customer, "name"), ("director", Customer, "director"), ("phone", Customer, "phone"),
          ("legal_address", Customer, "legal_address"), ("address", Customer, "address"), ("bank", Customer, "bank"), ("oked", Customer, "oked"),
          ("number", Contract, "number"), ("platform_id", Contract, "platform_id"), ("price_reason", Contract, "price_reason")]


# --- Excel ---
# 2026-12-21: oxirgi ustun «Filial nomi» (ixtiyoriy) — to'ldirilsa qator shu STIR egasining filiali (o'z tumanida; rekvizitlar —
# bosh tashkilotniki). Oxirida — eski to'ldirilgan fayllar va ustunlar tartibi buzilmasin.
COLUMNS = [("district", "Tuman / shahar", 22), ("name", "Korxona nomi", 32), ("stir", "STIR (9) / JSHSHIR (14)", 18), ("director", "Direktor F.I.Sh.", 24),
           ("phone", "Telefon", 16), ("legal_address", "Yuridik manzil", 30), ("address", "Obyekt manzili", 30), ("bank", "Bank", 22),
           ("mfo", "MFO (5)", 9), ("account", "Hisob raqam (20)", 24), ("oked", "OKED", 9), ("number", "Shartnoma raqami", 18),
           ("platform_id", "Platforma ID (Didox / hujjat.uz)", 22), ("type", "Turi (kub / reys / oylik)", 14),
           ("price", "Narx, QQS bilan (shartnomadagi)", 16), ("price_reason", "Narx sababi (ta'rifdan farq qilsa)", 30),
           ("annual_volume", "Yillik hajm, m³", 12),
           ("signed_on", "Imzolangan sana", 14), ("valid_from", "Boshlanish", 13), ("valid_to", "Tugash", 13),
           ("lat", "Kenglik (ixtiyoriy)", 13), ("lng", "Uzunlik (ixtiyoriy)", 13), ("branch", "Filial nomi (ixtiyoriy)", 24)]


# J2 (2026-12-14): o'zini o'zi band qilganlar — alohida shablon (direktor va bank rekvizitlarisiz, JSHSHIR — matn)
COLUMNS_SE = [("district", "Tuman / shahar", 22), ("name", "F.I.Sh. (o'zini o'zi band qilgan)", 32), ("stir", "JSHSHIR (14 raqam)", 18),
              ("phone", "Telefon", 16), ("legal_address", "Yashash (yuridik) manzili", 30), ("address", "Obyekt manzili", 30),
              ("oked", "OKED", 9), ("number", "Shartnoma raqami", 18), ("platform_id", "Platforma ID (Didox / hujjat.uz)", 22),
              ("type", "Turi (kub / reys / oylik)", 14), ("price", "Narx, QQS bilan (shartnomadagi)", 16),
              ("price_reason", "Narx sababi (ta'rifdan farq qilsa)", 30), ("annual_volume", "Yillik hajm, m³", 12),
              ("signed_on", "Imzolangan sana", 14), ("valid_from", "Boshlanish", 13), ("valid_to", "Tugash", 13),
              ("lat", "Kenglik (ixtiyoriy)", 13), ("lng", "Uzunlik (ixtiyoriy)", 13), ("branch", "Filial nomi (ixtiyoriy)", 24)]
SELF_EMPLOYED = "self_employed"
HEAD_FIELDS = ("director", "legal_address", "bank", "mfo", "account", "oked")  # filial qatorida — bosh tashkilotga (bo'sh bo'lsa)


def template_xlsx(kind: str = "legal") -> bytes:
    se = kind == SELF_EMPLOYED
    cols = COLUMNS_SE if se else COLUMNS
    wb = Workbook()
    ws = wb.active
    ws.title = "O'zini o'zi band" if se else "Shartnomalar"
    for i, (k, title, width) in enumerate(cols, start=1):
        c = ws.cell(row=1, column=i, value=title)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0277BD" if se else "00A651")
        ws.column_dimensions[c.column_letter].width = width
        if se and k == "stir":  # 14 raqam Excel'da son bo'lib buzilmasin (3,12E+13) — matn formati
            ws.column_dimensions[c.column_letter].number_format = "@"
    if se:
        sample = ["Asaka tumani", "\"Namuna\" Shaxs", "30000000000000", "90 123 45 67", "Asaka, Namuna ko'chasi 1", "Asaka, Namuna ko'chasi 1",
                  "", "1234", "", "kub", "75000", "2025 yilgi shartnoma, eski ta'rif", "12", "01.03.2026", "01.03.2026", "31.12.2026", "", ""]
    else:
        sample = ["Asaka tumani", "\"Namuna\" MChJ", "300000000", "Namuna Direktor", "90 123 45 67", "Asaka, Namuna ko'chasi 1",
                  "Asaka, Namuna ko'chasi 1", "DEMO bank", "00000", "20208000000000000000", "56290", "1234", "", "kub", "75000", "2025 yilgi shartnoma, eski ta'rif", "120",
                  "01.03.2026", "01.03.2026", "31.12.2026", "40.6415", "72.2390"]
    for i, v in enumerate(sample, start=1):
        ws.cell(row=2, column=i, value=v).font = Font(italic=True, color="888888")
    ws.freeze_panes = "A2"
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def _date(v) -> date | None:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v or "").strip()
    for fmt in ("%d.%m.%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _dec(v) -> Decimal | None:
    s = re.sub(r"[\s ]", "", str(v or "")).replace(",", ".")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _digits(v) -> str:
    s = str(v or "").strip()
    if re.fullmatch(r"\d+\.0", s):  # Excel son sifatida saqlagan
        s = s[:-2]
    return re.sub(r"\D", "", s)


async def import_file(db: AsyncSession, actor: User, file_name: str, content: bytes, dry_run: bool, kind: str = "legal") -> dict:
    from app.services.table_readers import read_tables
    _, tables = read_tables(file_name, content)
    only_se = kind == SELF_EMPLOYED
    if only_se:  # J2: o'zini o'zi band qilganlar shabloni (+ «JSHSHIR», «ПИНФЛ» kabi sarlavhalar)
        titles = {t.lower(): k for k, t, _ in COLUMNS_SE} | {a: "stir" for a in ("jshshir", "jshshir (14)", "пинфл", "pinfl", "stir (9) / jshshir (14)")} \
            | {a: "name" for a in ("f.i.sh.", "fish", "korxona nomi")}
    else:  # eski shablonlar ham o'qiladi (PR #20, «STIR (9 raqam)»)
        titles = {t.lower(): k for k, t, _ in COLUMNS} | {"narx (reys/oylik uchun, qqs bilan)": "price", "stir (9 raqam)": "stir"}
    manual = actor.can("customers.existing_price")
    districts = list((await db.execute(select(District).where(District.is_active.is_(True)))).scalars())
    by_dname = {name_key(d.name): d for d in districts}
    scope = access.scope(actor)
    customers = list((await db.execute(select(Customer))).scalars())
    rows, errors, seen_numbers = [], [], set()
    warnings: list[dict] = []
    other_base = _district_bases(districts)
    pending: dict[tuple, tuple] = {}       # ("stir"|"name", tuman, kalit) → faylda yaratiladigan korxona guruhi
    pending_stir: dict[tuple, str] = {}    # guruh → STIR
    file_stirs: dict[str, tuple[int, int]] = {}  # E2: faylda korxonaga beriladigan STIR → (tuman, qator); boshqa tumanda takror — sinovda xato
    periods: dict[tuple, list] = {}        # guruh → [(boshlanish, tugash, qator)] — faylning o'zida ustma-ust davr
    file_heads: dict[str, tuple] = {}      # faylda yaratiladigan (filial emas) korxona STIR'i → guruh: keyingi filial qatorlari uchun
    header = None
    table = tables[0] if tables else []
    for i, row in enumerate(table.rows if hasattr(table, "rows") else table):
        cells = [str(x or "").strip() for x in row]
        if header is None:
            m = {titles[c.lower()]: j for j, c in enumerate(cells) if c.lower() in titles}
            if {"district", "name", "number", "valid_from", "valid_to"} <= set(m):
                header = m
            continue
        if not any(cells):
            continue
        g = lambda k: row[header[k]] if k in header and header[k] < len(row) else None  # noqa: E731
        line = i + 1
        dname, name, number = str(g("district") or "").strip(), str(g("name") or "").strip(), str(g("number") or "").strip()
        branch = str(g("branch") or "").strip()
        if name.startswith('"Namuna"') and number == "1234":
            continue  # shablondagi namuna qatori
        d = by_dname.get(name_key(dname))
        stir = _digits(g("stir"))
        se = len(stir) == 14  # J: JSHSHIR — o'zini o'zi band qilgan
        attr = "pinfl" if se else "stir"
        account, mfo = _digits(g("account")), _digits(g("mfo"))
        ctype = TYPES.get(str(g("type") or "kub").strip().lower())
        vf, vt, signed = _date(g("valid_from")), _date(g("valid_to")), _date(g("signed_on"))
        price, volume = _dec(g("price")), _dec(g("annual_volume"))
        lat, lng = _dec(g("lat")), _dec(g("lng"))
        err = None
        if not d:
            err = "district_not_found"
        elif scope is not None and d.id not in scope:
            err = "out_of_scope"
        elif len(name) < 2:
            err = "name_required"
        elif only_se and len(stir) == 9:
            err = "pinfl_is_stir"  # J2: STIR — yuridik shaxslar shablonidan
        elif only_se and len(stir) != 14:
            err = "pinfl"
        elif len(stir) not in (9, 14):
            err = "stir"
        elif not se and not str(g("director") or "").strip():
            err = "director_required"
        elif len(_digits(g("phone"))[-9:]) != 9:
            err = "phone"
        elif not str(g("legal_address") or "").strip():
            err = "legal_address_required"
        elif not se and not str(g("bank") or "").strip():
            err = "bank_required"
        elif (not se or account) and len(account) != 20:
            err = "account"
        elif (not se or mfo) and len(mfo) != 5:
            err = "mfo"
        elif not number:
            err = "number_required"
        elif not ctype:
            err = "bad_type"
        elif ctype in CLOSED_CONTRACT_TYPES:
            err = "type_closed"
        elif not vf or not vt or not signed:
            err = "bad_date"
        elif ctype == ContractType.by_volume and not volume:
            err = "volume_required"
        elif (lat is None) != (lng is None):
            err = "coords_pair"  # koordinata ixtiyoriy, lekin ikkalasi birga
        elif lat is not None and coords_error(float(lat), float(lng)):
            err = f"coords_{coords_error(float(lat), float(lng))}"
        tariff, reason = None, str(g("price_reason") or "").strip() or None
        if not err and ctype == ContractType.by_volume:
            # Kub: ruxsat bo'lsa — shartnomadagi (eski) narx majburiy, ta'rifdan farq qilsa sababi bilan; aks holda — ta'rif
            tariff = await price_for(db, d.id, vf)
            if manual:
                if not price:
                    err = "price_required"
                elif price != tariff and (not reason or len(reason) < 3):
                    err = "price_reason_required"
            else:
                price, reason = tariff, None
                if not price:
                    err = "no_tariff"
        field, extra = None, {}
        if not err:
            vals = {"name": name, "director": str(g("director") or "").strip(), "phone": format_phone(str(g("phone") or "")) or "",
                    "legal_address": str(g("legal_address") or "").strip(), "address": str(g("address") or "").strip(),
                    "bank": str(g("bank") or "").strip(), "oked": _digits(g("oked")), "number": number,
                    "platform_id": str(g("platform_id") or "").strip(), "price_reason": reason or ""}
            for f, model, col in LIMITS:
                if len(vals[f]) > _len(model, col):
                    err, field, extra = "too_long", f, {"max": _len(model, col)}
                    break
        nk = name_key(name) if d else ""
        gkey, cust, head, head_g, bk = None, None, None, None, ""
        if not err and branch:
            # Filial: bosh tashkilot — bazada (istalgan tumanda) yoki faylda shu qatordan oldin (filial emas) shu STIR bilan
            bk = name_key(branch)
            head = next((c for c in customers if getattr(c, attr) == stir and c.parent_id is None), None)
            head_g = None if head else file_heads.get(stir)
            if len(branch) < 2:
                err = "branch_name"
            elif len(branch) > _len(Customer, "name"):
                err, field, extra = "too_long", "branch", {"max": _len(Customer, "name")}
            elif head is None and head_g is None:
                err = "branch_head_missing"
            else:
                in_d = [c for c in customers if c.district_id == d.id]
                cust = next((c for c in in_d if c.name_key == bk and head is not None and c.parent_id == head.id), None)
                clash = next((c for c in in_d if c.name_key == bk and c is not cust), None)
                other = pending.get(("name", d.id, bk))
                if clash is not None or (cust is None and other is not None and other[0] != "branch"):
                    err = "branch_name_taken"  # tumanda shu nomli boshqa korxona bor (nom tumanda yagona)
                gkey = ("id", cust.id) if cust else ("branch", d.id, stir, bk)
        elif not err:
            in_d = [c for c in customers if c.district_id == d.id]
            cust = next((c for c in in_d if stir and getattr(c, attr) == stir), None) or next((c for c in in_d if c.name_key == nk), None)
            if cust is not None:
                gkey = ("id", cust.id)
                if stir and ((getattr(cust, attr) and getattr(cust, attr) != stir) or (se and cust.stir) or (not se and cust.pinfl)):
                    err = "stir_mismatch"  # shu nomli korxona bazada boshqa STIR / JSHSHIR bilan
                elif stir and not getattr(cust, attr) and any(getattr(c, attr) == stir for c in customers):
                    err = "stir_taken"
                elif stir and not getattr(cust, attr) and stir in file_stirs and file_stirs[stir][0] != d.id:
                    err, extra = "stir_other_district_in_file", {"other_line": file_stirs[stir][1]}
            elif stir and any(getattr(c, attr) == stir for c in customers):
                err = "stir_taken"
            elif stir and stir in file_stirs and file_stirs[stir][0] != d.id:
                # bitta yangi STIR faylda ikki tumanda — haqiqiy importda baza rad etardi (butun fayl kiritilmasdi)
                err, extra = "stir_other_district_in_file", {"other_line": file_stirs[stir][1]}
            else:
                # Faylning o'zida bitta yangi korxona bir necha qatorda — bitta korxona yaratiladi (oldin: ikkinchisi 500 berardi)
                by_stir = pending.get(("stir", d.id, stir)) if stir else None
                by_name = pending.get(("name", d.id, nk))
                if by_name and by_name[0] == "branch":
                    err = "branch_name_taken"  # shu nom faylda filialga berilgan
                elif by_stir and by_name and by_stir != by_name or (by_name and stir and pending_stir.get(by_name) not in (None, stir)):
                    err, extra = "stir_mismatch_in_file", {"other_line": int((by_name or by_stir)[1])}
                gkey = by_stir or by_name or ("new", line)
        if not err and gkey is not None:
            for ovf, ovt, oline in periods.get(gkey, []):
                if vf <= ovt and vt >= ovf:
                    err, extra = "overlap_in_file", {"other_line": oline}
                    break
        if not err and gkey is not None:
            err = await _check(db, cust or Customer(id=None), number, str(g("platform_id") or "").strip() or None,
                               ctype, price, vf, vt, seen_numbers)
        if err:
            errors.append({"line": line, "error": err, "value": number or name, **({"field": field} if field else {}), **extra})
            continue
        seen_numbers.add(number)
        periods.setdefault(gkey, []).append((vf, vt, line))
        if branch:
            pending[("name", d.id, bk)] = gkey
        else:
            if stir and (gkey[0] == "new" or (cust is not None and not getattr(cust, attr))):
                file_stirs.setdefault(stir, (d.id, line))
            if gkey[0] == "new":
                if stir:
                    pending[("stir", d.id, stir)] = gkey
                    pending_stir[gkey] = stir
                    file_heads.setdefault(stir, gkey)
                pending[("name", d.id, nk)] = gkey
        w = _address_hint(d, other_base, str(g("legal_address") or ""), str(g("address") or ""))
        if w:
            warnings.append({"line": line, "warning": "address_other_district", "district": d.name, "other": w, "value": number or name})
        rows.append({"line": line, "district_id": d.id, "district": d.name, "name": name, "stir": stir or None, "number": number,
                     "branch": branch or None, "type": ctype.value, "valid_from": vf, "valid_to": vt, "existing_customer": cust.id if cust else None,
                     "_cust": cust, "_group": gkey, "_se": se, "_head": head, "_head_group": head_g, "_data": {"director": str(g("director") or "").strip() or None, "phone": format_phone(str(g("phone") or "")),
                                             "legal_address": str(g("legal_address") or "").strip() or None,
                                             "address": str(g("address") or "").strip() or None, "bank": str(g("bank") or "").strip() or None,
                                             "mfo": mfo or None, "account": account or None, "oked": _digits(g("oked")) or None},
                     "_coords": (float(lat), float(lng)) if lat is not None else None,
                     "_contract": (str(g("platform_id") or "").strip() or None, price, volume, signed or vf,
                                   tariff, reason if tariff is None or price != tariff else None)})
    if header is None:
        raise invalid("bad_template", "Ustunlar topilmadi — shablondan foydalaning")
    created = 0
    if not dry_run and rows:
        fixed = await next_fixed_no_start(db)
        made: dict[tuple, Customer] = {}
        for r in rows:
            if r["branch"]:  # filial: korxona — bosh tashkilot ostida (o'z tumanida), rekvizitlar bosh tashkilotga (bo'sh bo'lsa)
                head = r["_head"] or made[r["_head_group"]]
                cust = r["_cust"] or made.get(r["_group"])
                if cust is None:
                    cust = Customer(fixed_no=f"A-{fixed:04d}", name=r["branch"], name_key=name_key(r["branch"]), district_id=r["district_id"],
                                    parent_id=head.id, kind=head.kind, source="import", location_status=LocationStatus.none)
                    fixed += 1
                    db.add(cust)
                    await db.flush()
                    customers.append(cust)
                    made[r["_group"]] = cust
                for k, v in r["_data"].items():
                    target = head if k in HEAD_FIELDS else cust
                    if v and not getattr(target, k):
                        setattr(target, k, v)
            else:
                cust = r["_cust"] or made.get(r["_group"])
                if cust is None:
                    se = r["_se"]
                    cust = Customer(fixed_no=f"A-{fixed:04d}", name=r["name"], name_key=name_key(r["name"]), district_id=r["district_id"],
                                    stir=None if se else r["stir"], pinfl=r["stir"] if se else None, kind="self_employed" if se else "legal",
                                    source="import", location_status=LocationStatus.none)
                    fixed += 1
                    db.add(cust)
                    await db.flush()
                    customers.append(cust)
                    made[r["_group"]] = cust
                for k, v in r["_data"].items():
                    if v and not getattr(cust, k):
                        setattr(cust, k, v)
                if r["stir"] and r["_se"] and not cust.pinfl:
                    cust.pinfl, cust.kind = r["stir"], "self_employed"
                elif r["stir"] and not r["_se"] and not cust.stir:
                    cust.stir = r["stir"]
            if r["_coords"] and cust.location_status != LocationStatus.confirmed:
                # Exceldagi nuqta — shartnomadagi kabi «kutilmoqda» (manba legal); tasdiqlangan nuqtaga tegilmaydi
                cust.lat, cust.lng = r["_coords"]
                cust.location_status, cust.location_source = LocationStatus.pending, "legal"
            pid, price, volume, signed, tariff, reason = r["_contract"]
            c = _make(cust.id, actor, r["number"], "didox" if pid else None, pid, ContractType(r["type"]), price, volume, signed,
                      r["valid_from"], r["valid_to"], "electronic" if pid else "paper", "import")
            if c.type == ContractType.by_volume:
                c.tariff_price, c.price_reason = tariff, reason
            db.add(c)
            created += 1
        situation.activity(db, "act_contract_import", f"Excel'dan mavjud shartnomalar kiritildi (tasdiqqa): {created} ta ({file_name})",
                           params={"count": created, "file": file_name}, actor_id=actor.id)
        await db.commit()
    by_d: dict[int, dict] = {}
    for r in rows:
        x = by_d.setdefault(r["district_id"], {"district_id": r["district_id"], "district": r["district"], "count": 0})
        x["count"] += 1
    return {"dry_run": dry_run, "ok": len(rows), "total": len(rows) + len(errors), "created": created, "errors": errors,
            "branches": len({r["_group"] for r in rows if r["branch"]}), "branch_rows": sum(1 for r in rows if r["branch"]),
            "warnings": warnings[:500], "warnings_total": len(warnings),
            "by_district": sorted(by_d.values(), key=lambda x: -x["count"]),
            # I: hisobda bir nechta tuman, fayldagi hamma qator bitta tumanda — «Tuman / shahar» ustuni tekshirilsin
            "one_district_warn": len(by_d) == 1 and len(rows) >= 20 and (scope is None or len(scope) > 1),
            "rows": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows[:500]]}


def _district_bases(districts: list[District]) -> dict[str, District]:
    """Tuman nomi asosi («asaka», «oltinkol») → tuman; bir nechta tumanda bir xil asos («andijon» — shahar va tuman) — olinmaydi."""
    seen: dict[str, list[District]] = {}
    for d in districts:
        b = place_key(d.name)
        if len(b) >= 4:
            seen.setdefault(b, []).append(d)
    return {b: ds[0] for b, ds in seen.items() if len(ds) == 1}


def _address_hint(d: District, bases: dict[str, District], *texts: str) -> str | None:
    """I: manzilda boshqa tuman nomi bo'lsa — o'sha tuman nomi (ogohlantirish, xato emas)."""
    own = place_key(d.name)
    txt = " " + name_key(" ".join(texts)).replace("'", "") + " "
    for b, other in bases.items():
        if other.id != d.id and b != own and own not in b and f" {b} " in txt:
            return other.name
    return None


async def fix_districts(db: AsyncSession, actor: User, file_name: str, content: bytes, dry_run: bool, reason: str | None) -> dict:
    """I: noto'g'ri tumanga tushgan import shartnomalari — to'g'rilangan o'sha Excel bilan: shartnoma raqami bo'yicha topiladi,
    «Tuman / shahar» ustunidagi tumanga korxonasi bilan ko'chiriladi. Faqat Excel'dan / qo'lda kiritilgan, hali tasdiqlanmagan
    (loyiha / buxgalter tasdig'ida / qaytarilgan) shartnomalar; korxonaning boshqa shartnomalari ham shu tumanga ko'chishi kerak."""
    from app.services.table_readers import read_tables
    if not dry_run and len((reason or "").strip()) < 10:
        raise invalid("reason_required", "Izoh kamida 10 belgi")
    _, tables = read_tables(file_name, content)
    titles = {t.lower(): k for k, t, _ in COLUMNS + COLUMNS_SE} | {"stir (9 raqam)": "stir"}  # ikkala shablon
    districts = list((await db.execute(select(District).where(District.is_active.is_(True)))).scalars())
    by_dname = {name_key(d.name): d for d in districts}
    scope = access.scope(actor)
    header, want, errors, lines = None, {}, [], {}
    table = tables[0] if tables else []
    for i, row in enumerate(table.rows if hasattr(table, "rows") else table):
        cells = [str(x or "").strip() for x in row]
        if header is None:
            m = {titles[c.lower()]: j for j, c in enumerate(cells) if c.lower() in titles}
            if {"district", "number"} <= set(m):
                header = m
            continue
        if not any(cells):
            continue
        g = lambda k: row[header[k]] if k in header and header[k] < len(row) else None  # noqa: E731
        line, number = i + 1, str(g("number") or "").strip()
        if not number or (str(g("name") or "").startswith('"Namuna"') and number == "1234"):
            continue
        d = by_dname.get(name_key(str(g("district") or "")))
        if not d:
            errors.append({"line": line, "error": "district_not_found", "value": number})
        elif scope is not None and d.id not in scope:
            errors.append({"line": line, "error": "out_of_scope", "value": number})
        else:
            want[number], lines[number] = d, line
    if header is None:
        raise invalid("bad_template", "Ustunlar topilmadi — shablondan foydalaning")
    cts = []
    nums = list(want)
    for i in range(0, len(nums), 500):
        cts += list((await db.execute(select(Contract).where(Contract.number.in_(nums[i:i + 500])))).scalars())
    found = {c.number: c for c in cts}
    moves: dict[int, int] = {}          # korxona → yangi tuman
    by_cust: dict[int, list[Contract]] = {}
    for num, d in want.items():
        c = found.get(num)
        line = lines[num]
        if not c:
            errors.append({"line": line, "error": "contract_not_found", "value": num})
            continue
        cust = await db.get(Customer, c.customer_id)
        if cust.district_id == d.id:
            continue
        if c.source not in ("import", "manual") or c.status not in ("draft", "signed", "returned"):
            errors.append({"line": line, "error": "move_locked", "value": num})
            continue
        if scope is not None and cust.district_id not in scope:
            errors.append({"line": line, "error": "out_of_scope", "value": num})
            continue
        if moves.get(cust.id, d.id) != d.id:
            errors.append({"line": line, "error": "move_two_districts", "value": num})
            continue
        moves[cust.id] = d.id
        by_cust.setdefault(cust.id, []).append(c)
    plan, moved_ct = [], 0
    for cid, did in moves.items():
        cust = await db.get(Customer, cid)
        mine = {c.id for c in by_cust[cid]}
        others = (await db.execute(select(Contract.id).where(Contract.customer_id == cid, Contract.status != "deleted",
                                                              Contract.id.not_in(mine)))).first()
        line = lines[by_cust[cid][0].number]
        if others:
            errors.append({"line": line, "error": "move_customer_has_other", "value": by_cust[cid][0].number})
            continue
        if cust.parent_id or cust.site_id or (await db.execute(select(Customer.id).where(Customer.parent_id == cid))).first():
            errors.append({"line": line, "error": "move_linked", "value": by_cust[cid][0].number})
            continue
        if (await db.execute(select(Customer.id).where(Customer.district_id == did, Customer.name_key == cust.name_key,
                                                      Customer.id != cid))).first():
            errors.append({"line": line, "error": "customer_exists_target", "value": by_cust[cid][0].number})
            continue
        plan.append((cust, did))
        moved_ct += len(by_cust[cid])
    dn = {d.id: d.name for d in districts}
    summary: dict[tuple, int] = {}
    for cust, did in plan:
        k = (dn.get(cust.district_id, str(cust.district_id)), dn[did])
        summary[k] = summary.get(k, 0) + len(by_cust[cust.id])
    if not dry_run and plan:
        for cust, did in plan:
            cust.district_id = did
            for c in by_cust[cust.id]:
                db.add(ContractEvent(contract_id=c.id, actor_id=actor.id, action="district_moved", comment=(reason or "").strip()[:500]))
        situation.activity(db, "act_contract_moved", f"Shartnomalar boshqa tumanga ko'chirildi: {moved_ct} ta ({file_name}) — {(reason or '').strip()}",
                           params={"count": moved_ct, "file": file_name}, actor_id=actor.id)
        await db.commit()
    return {"dry_run": dry_run, "contracts": moved_ct, "customers": len(plan), "errors": errors[:500], "errors_total": len(errors),
            "moves": [{"from": a, "to": b, "count": n} for (a, b), n in sorted(summary.items(), key=lambda kv: -kv[1])]}
