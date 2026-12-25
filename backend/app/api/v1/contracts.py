"""«Yangi shartnoma» jarayoni: forma → tekshirish → hujjat (PDF/DOCX) → imzolandi → buxgalter tasdig'i yoki qaytarish."""
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import DB, get_storage, require_perm
from app.models import User
from app.services import contract_oked
from app.services import contracts as svc
from app.services import customer_links as links
from app.services import contracts_import as imp
from app.services.storage import Storage

router = APIRouter(prefix="/contracts", tags=["contracts"])
Legal = Depends(require_perm("customers.contract"))
Viewer = Depends(require_perm("customers.contract", "accounting.view"))
Accountant = Depends(require_perm("accounting.payments"))


def _file(data: bytes, ctype: str, name: str, inline: bool = True) -> Response:
    disp = "inline" if inline else "attachment"
    return Response(data, media_type=ctype, headers={"Content-Disposition": f"{disp}; filename*=UTF-8''{quote(name)}",
                                                     "Cache-Control": "private, no-store"})


@router.post("/check")
async def check(body: svc.ContractDraftIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """«Tekshirish»: majburiy maydonlar, formatlar, STIR, muddatlar va ustma-ust faol shartnoma; jami summa va QQS."""
    return await svc.check(db, user, body)


@router.post("/{contract_id}/check")
async def check_existing(contract_id: int, body: svc.ContractDraftIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    ct = await svc.get(db, user, contract_id)
    body.customer_id = ct.customer_id
    return await svc.check(db, user, body, own_id=ct.id)


@router.post("", status_code=201)
async def create(body: svc.ContractDraftIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    return svc.out(await svc.create(db, user, body), with_events=True)


# --- mavjud (qo'lda tuzilgan) shartnomalarni kiritish ---
@router.post("/existing", status_code=201)
async def create_existing(body: svc.ContractDraftIn, user: User = Legal, db: AsyncSession = DB, storage: Storage = Depends(get_storage)) -> dict:
    """Mavjud shartnoma: to'liq ma'lumot (rekvizitlar, shartlar + raqam, imzolangan sana, platforma ID) → buxgalter tasdig'iga."""
    return svc.out(await svc.create_existing(db, storage, user, body), with_events=True)


KIND = Query("legal", pattern="^(legal|self_employed)$")  # J2: yuridik shaxslar / o'zini o'zi band qilganlar shabloni


@router.get("/existing/template")
async def existing_template(kind: str = KIND, user: User = Legal) -> Response:
    name = "ozini_ozi_band_shablon.xlsx" if kind == "self_employed" else "mavjud_shartnomalar_shablon.xlsx"
    return _file(imp.template_xlsx(kind), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", name, inline=False)


@router.post("/existing/import")
async def existing_import(dry_run: bool = True, kind: str = KIND, file: UploadFile = File(...), user: User = Legal, db: AsyncSession = DB) -> dict:
    """Excel: avval dry_run=true (xatolar ro'yxati), keyin dry_run=false."""
    return await imp.import_file(db, user, file.filename or "shartnomalar.xlsx", await file.read(), dry_run, kind)


@router.post("/existing/fix-districts")
async def existing_fix_districts(dry_run: bool = True, file: UploadFile = File(...), reason: str | None = Form(None), user: User = Legal,
                                 db: AsyncSession = DB) -> dict:
    """I: noto'g'ri tumanga tushgan import shartnomalari — to'g'rilangan Excel bo'yicha (raqam → «Tuman / shahar») ko'chirish."""
    return await imp.fix_districts(db, user, file.filename or "shartnomalar.xlsx", await file.read(), dry_run, reason)


@router.post("/{contract_id}/scan-upload")
async def scan_upload(contract_id: int, file: UploadFile = File(...), user: User = Legal, db: AsyncSession = DB,
                      storage: Storage = Depends(get_storage)) -> dict:
    """Mavjud shartnoma skanini biriktirish."""
    return svc.out(await svc.attach_scan(db, storage, user, contract_id, (await file.read(), file.content_type or "", file.filename or "")),
                   with_events=True)


class StartIn(BaseModel):
    customer_id: int
    appeal_id: int | None = None  # yangi korxona murojaatidan


@router.post("/start", status_code=201)
async def start(body: StartIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Usta: korxona tanlandi — tugallanmagan loyiha (raqamsiz) yaratiladi."""
    return svc.out(await svc.start(db, user, body.customer_id, body.appeal_id), with_events=True)


@router.get("/lookup")
async def lookup(stir: str = Query(pattern=r"^(\d{9}|\d{14})$"), user: User = Legal, db: AsyncSession = DB) -> dict:
    """STIR (9) yoki JSHSHIR (14) bo'yicha korxona va amaldagi shartnoma (bo'lsa — qo'shimcha shartnoma taklif qilinadi)."""
    return await svc.lookup(db, user, stir)


@router.get("/requisites/{customer_id}")
async def requisites(customer_id: int, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Mavjud shartnoma kiritishda tanlangan korxona rekvizitlari (filialda — bosh tashkilotniki + filial manzili)."""
    return await svc.requisites_of(db, user, customer_id)


# --- Mavjud shartnomalar uchun filial va bozor (2026-12-21): shartnoma o'zgarmaydi, faqat korxona site_id / parent_id ---
@router.post("/customers/{customer_id}/site")
async def link_site(customer_id: int, body: links.SiteLinkIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Bozorga biriktirish (site_id) yoki chiqarish (site_id = null); izoh ≥10."""
    return await links.set_site(db, user, customer_id, body.site_id, body.note)


@router.post("/customers/{customer_id}/market")
async def open_market(customer_id: int, body: links.MarketIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """T1c: shartnoma bozor bilan — ichiga tashkilotlar biriktiriladi, GPS joylashuvini tarkibi bilan tasdiqlaydi."""
    return await links.open_market(db, user, customer_id, body)


@router.post("/customers/{customer_id}/market/undo")
async def close_market(customer_id: int, body: links.SiteLinkIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    return await links.close_market(db, user, customer_id, body.note)


@router.post("/customers/market-member", status_code=201)
async def add_market_member(body: links.MemberIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Bozordagi, CRM'da hali yo'q tashkilot (shartnomasiz) — yaratib biriktirish."""
    return await links.add_member(db, user, body)


@router.post("/customers/{customer_id}/parent")
async def link_parent(customer_id: int, body: links.ParentLinkIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Bosh tashkilotga filial sifatida bog'lash (STIR / JSHSHIR) yoki uzish (stir = null); izoh ≥10."""
    return await links.set_parent(db, user, customer_id, body.stir, body.note)


@router.get("/head")
async def head_preview(stir: str = Query(pattern=r"^(\d{9}|\d{14})$"), user: User = Legal, db: AsyncSession = DB) -> dict:
    return await links.head_preview(db, user, stir)


@router.get("/sites/{site_id}/candidates")
async def site_candidates(site_id: int, q: str | None = Query(None, max_length=100), user: User = Legal, db: AsyncSession = DB) -> list[dict]:
    """Bozor kartasi: biriktirish uchun shu tumandagi korxonalar (qidiruv)."""
    return await links.site_candidates(db, user, site_id, q)


@router.post("/branch", status_code=201)
async def create_branch(body: svc.BranchIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """D3a: bosh tashkilot ostida filial (o'z tumani, manzili); keyin shu filial uchun shartnoma loyihasi (/start)."""
    b = await svc.create_branch(db, user, body)
    return {"id": b.id, "name": b.name, "district_id": b.district_id, "code": b.code, "parent_id": b.parent_id}


@router.post("/requests", status_code=201)
async def create_request(body: svc.RequestIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Mavjud kontragent: qo'shimcha shartnoma (buxgalterga), yangi filial yoki manzil o'zgartirish (GPS'ga) so'rovi."""
    r = await svc.create_request(db, user, body)
    return {"id": r.id, "kind": r.kind, "status": r.status, "contract_id": r.contract_id, "customer_id": r.customer_id}


@router.get("/requests")
async def list_requests(kind: str | None = Query(None, pattern="^(amendment|branch|address)$"),
                        status: str | None = Query(None, pattern="^(new|done|cancelled)$"),
                        user: User = Depends(require_perm("customers.contract", "accounting.view", "requests.view")),
                        db: AsyncSession = DB) -> list[dict]:
    """So'rovlar navbati (buxgalter — qo'shimcha shartnoma, GPS — filial/manzil; 2–3-qismlarda bajariladi)."""
    return await svc.list_requests(db, user, kind, status)


@router.post("/counterparty", status_code=201)
async def counterparty(body: svc.CounterpartyIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Kontragent → korxona: STIR bazada bo'lsa o'sha, aks holda rekvizitlardan yangi korxona."""
    c = await svc.counterparty(db, user, body)
    return {"id": c.id, "name": c.name, "district_id": c.district_id, "code": c.code}


@router.put("/{contract_id}/draft")
async def save_draft(contract_id: int, body: svc.ContractDraftIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Formani tekshiruvsiz saqlash (usta yopilganda / «Orqaga»)."""
    return svc.out(await svc.save_draft(db, user, contract_id, body), with_events=True)


SIGN = Query(None, pattern="^(electronic|paper)$")
SOURCE = Query(None, pattern="^(flow|manual|import|existing)$")


PERIOD = Query(None, pattern="^(today|week|month|year|range)$")
CAT = Query(None, max_length=20)
OKED = Query(None, pattern=r"^\d{2,5}$")


@router.get("")
async def search(status: str | None = Query(None, max_length=60), q: str | None = Query(None, max_length=100), district_id: int | None = None,
                 sign: str | None = SIGN, source: str | None = SOURCE, cat: str | None = CAT, period: str | None = PERIOD,
                 d_from: date | None = Query(None, alias="from"), d_to: date | None = Query(None, alias="to"),
                 limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0), sort: str | None = Query(None, max_length=20), desc: bool = False,
                 oked: str | None = OKED, user: User = Viewer, db: AsyncSession = DB) -> dict:
    """S8: cat — panel toifasi; period (+from/to) — shu davrda kiritilganlar (Statistikadagi kabi)."""
    since = until = None
    if period:
        from app.services.stats_topics import window
        w = window(period, d_from, d_to)
        since, until = w.since, w.until
    rows, total = await svc.search(db, user, status, q, district_id, limit, offset, sign, source, cat, since, until, sort, desc, oked)
    money = await svc.money_rows(db, user, rows)
    return {"items": [{**svc.out(c, money[c.id]["used"]), **{k: money[c.id][k] for k in svc.BALANCE_SORTS if k in money[c.id]}} for c in rows],
            "total": total}


@router.get("/oked")
async def oked_suggest(q: str = Query(min_length=2, max_length=100), district_id: int | None = None, sign: str | None = SIGN, source: str | None = SOURCE,
                       cat: str | None = CAT, period: str | None = PERIOD, d_from: date | None = Query(None, alias="from"),
                       d_to: date | None = Query(None, alias="to"), user: User = Viewer, db: AsyncSession = DB) -> dict:
    """Qidiruv taklifi: korxona turi nomi → uning OKED kodlari; OKED kodi → turi (va shu turning hamma kodlari)."""
    since = until = None
    if period:
        from app.services.stats_topics import window
        w = window(period, d_from, d_to)
        since, until = w.since, w.until
    return await contract_oked.suggest(db, user, q, district_id, sign, source, cat, since, until)


@router.get("/kpis")
async def kpis(period: str = Query("month", pattern="^(today|week|month|year|range)$"), d_from: date | None = Query(None, alias="from"),
               d_to: date | None = Query(None, alias="to"), q: str | None = Query(None, max_length=100), district_id: int | None = None,
               sign: str | None = SIGN, source: str | None = SOURCE, oked: str | None = OKED, user: User = Viewer,
               db: AsyncSession = DB) -> dict:
    """S8: shartnomalar paneli — toifalar soni (davrda kiritilganlar) va joriy hafta / oy / yil."""
    return await svc.kpis(db, user, period, d_from, d_to, q, district_id, sign, source, oked=oked)


@router.get("/counts")
async def counts(q: str | None = Query(None, max_length=100), district_id: int | None = None, sign: str | None = SIGN, source: str | None = SOURCE,
                 user: User = Viewer, db: AsyncSession = DB) -> dict:
    """D1: holatlar bo'yicha sonlar (joriy filtrlar bilan)."""
    return await svc.counts(db, user, q, district_id, sign, source)


@router.get("/{contract_id}")
async def get(contract_id: int, user: User = Viewer, db: AsyncSession = DB) -> dict:
    ct = await svc.get(db, user, contract_id)
    d = svc.out(ct, (await svc.used_m3(db, [ct])).get(ct.id), with_events=True)
    d["didox_auto"] = await svc.didox_auto(db, ct.id) if ct.status == "sent" else None
    return d


@router.put("/{contract_id}")
async def update(contract_id: int, body: svc.ContractDraftIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    return svc.out(await svc.update(db, user, contract_id, body), with_events=True)


class DeleteIn(BaseModel):
    reason: str = Field("", max_length=500)


@router.post("/{contract_id}/delete", status_code=204)
async def delete(contract_id: int, body: DeleteIn, user: User = Legal, db: AsyncSession = DB) -> Response:
    """Tugallanmagan shartnomani izoh bilan o'chirish (arxivga)."""
    await svc.delete_draft(db, user, contract_id, body.reason)
    return Response(status_code=204)


@router.get("/{contract_id}/document")
async def document(contract_id: int, format: str = Query("pdf", pattern="^(pdf|docx)$"), user: User = Viewer,
                   db: AsyncSession = DB) -> Response:
    data, ctype, name = await svc.document(db, user, contract_id, format)
    return _file(data, ctype, name, inline=format == "pdf")


@router.post("/{contract_id}/sign")
async def sign(contract_id: int, signed_on: date | None = Form(None), sign_method: str = Form(...), platform: str | None = Form(None),
               platform_id: str | None = Form(None, max_length=40), file: UploadFile | None = File(None),
               paper_reason: str | None = Form(None, max_length=20), paper_note: str | None = Form(None, max_length=500), user: User = Legal,
               db: AsyncSession = DB, storage: Storage = Depends(get_storage)) -> dict:
    """«Buxgalterga yuborish»: imzo usuli (qog'oz — skan PDF va sana). Imzolanganini faqat buxgalter tasdiqlaydi; tasdiqqacha faol emas."""
    f = (await file.read(), file.content_type or "", file.filename or "") if file and file.filename else None
    return svc.out(await svc.sign(db, storage, user, contract_id, signed_on, sign_method, platform, platform_id, f, paper_reason, paper_note),
                   with_events=True)


# --- B2: elektron jarayon ---
class SendIn(BaseModel):
    didox_id: str = Field(min_length=6, max_length=40)


class MarkSignedIn(BaseModel):
    signed_on: date | None = None


@router.post("/{contract_id}/review")
async def submit_review(contract_id: int, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Legal: loyiha → buxgalter oldindan tekshiruvi."""
    return svc.out(await svc.submit_review(db, user, contract_id), with_events=True)


@router.post("/{contract_id}/review-ok")
async def review_ok(contract_id: int, user: User = Accountant, db: AsyncSession = DB) -> dict:
    """Buxgalter: tekshirdi — Didox'ga yuborish mumkin."""
    return svc.out(await svc.review_ok(db, user, contract_id), with_events=True)


@router.post("/{contract_id}/send")
async def send(contract_id: int, body: SendIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Legal: Didox'da kontragentga yubordi — Didox ID."""
    return svc.out(await svc.send(db, user, contract_id, body.didox_id), with_events=True)


@router.post("/{contract_id}/mark-signed")
async def mark_signed(contract_id: int, body: MarkSignedIn, user: User = Legal, db: AsyncSession = DB) -> dict:
    """Legal: kontragent imzoladi (qo'lda) — faqat viloyatda Didox ulanishi bo'lmasa."""
    return svc.out(await svc.mark_signed(db, user, contract_id, body.signed_on), with_events=True)


@router.get("/{contract_id}/scan")
async def scan(contract_id: int, user: User = Viewer, db: AsyncSession = DB, storage: Storage = Depends(get_storage)) -> Response:
    data, ctype, name = await svc.scan(db, storage, user, contract_id)
    return _file(data, ctype, name)


class ReturnIn(BaseModel):
    comment: str = Field(min_length=3, max_length=500)


@router.post("/{contract_id}/approve")
async def approve(contract_id: int, body: svc.ApproveIn | None = None, user: User = Accountant, db: AsyncSession = DB) -> dict:
    return svc.out(await svc.approve(db, user, contract_id, body), with_events=True)


@router.post("/{contract_id}/return")
async def return_(contract_id: int, body: ReturnIn, user: User = Accountant, db: AsyncSession = DB) -> dict:
    return svc.out(await svc.return_(db, user, contract_id, body.comment), with_events=True)
