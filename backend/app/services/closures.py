"""R2b: funksiya yopilishi — tekshiruv (`current_user` ichida) va xodim uchun xarita (`GET /auth/closed`).

Tuman: so'rovdagi `district_id` (yo'l / query / JSON tanasi) yoki resursdan (customer, contract, request, appeal, varaqa, to'lov,
schyot, mashina, ogohlantirish, geozona / guruh / so'rov, STIR). Tuman aniqlanmasa — butun rolda yopilgan yoki xodimning barcha tumanlari yopilgan bo'lsa 403."""
import json

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.core.functions import BY_KEY, match, role_functions
from app.core.permissions import HEAD_ROLES
from app.models import (Appeal, Contract, Customer, Geozone, GeozoneFolder, GeozoneRequest, GeozoneWrite, GpsAlert, GpsReport, GpsSource, Invoice, OrderForm, Payment, Request as ServiceRequest, RoleClosure, User,
                        Vehicle)


def affected(user: User) -> bool:
    return user.role in HEAD_ROLES and not user.is_head


async def rows_for(db: AsyncSession, role: str) -> list[RoleClosure]:
    return list((await db.execute(select(RoleClosure).where(RoleClosure.role == role))).scalars())


def closed_map(rows: list[RoleClosure]) -> dict[str, dict]:
    """{fn: {"all": bool, "districts": [..], "reason": str}}"""
    out: dict[str, dict] = {}
    for r in rows:
        c = out.setdefault(r.fn, {"all": False, "districts": [], "reason": r.reason})
        if r.district_id is None:
            c["all"] = True
        else:
            c["districts"].append(r.district_id)
    return out


def _expand(role, cmap: dict[str, dict]) -> dict[str, dict]:
    """Bo'lim yopilgan bo'lsa — uning amallari ham (tumanlar birlashadi)."""
    out = {k: {**v, "districts": list(v["districts"])} for k, v in cmap.items()}
    for f in role_functions(role):
        p = cmap.get(f.parent or "")
        if not p:
            continue
        c = out.setdefault(f.key, {"all": False, "districts": [], "reason": p["reason"]})
        c["all"] = c["all"] or p["all"]
        c["districts"] = sorted(set(c["districts"]) | set(p["districts"]))
    return out


async def for_user(db: AsyncSession, user: User) -> dict[str, dict]:
    """Xodim uchun (frontend menyu va tugmalar): {fn: {all, districts, reason}}, bo'lim amallari bilan."""
    return _expand(user.role, closed_map(await rows_for(db, user.role.value))) if affected(user) else {}


async def reason_if_closed(db: AsyncSession, user: User, fn: str, district_id: int | None) -> str | None:
    """Ekran javoblari uchun (masalan, grafik `can_edit`): yopiq bo'lsa — rahbar izohi."""
    c = (await for_user(db, user)).get(fn)
    return c["reason"] if is_closed(c, district_id, user.district_ids) else None


async def _scalar(db: AsyncSession, q) -> int | None:
    return (await db.execute(q)).scalar_one_or_none()


async def _cust_district(db: AsyncSession, customer_id) -> int | None:
    return await _scalar(db, select(Customer.district_id).where(Customer.id == int(customer_id)))


async def request_district(db: AsyncSession, request: Request) -> int | None:
    params = dict(request.path_params)
    params.update({k: v for k, v in request.query_params.items() if k not in params})
    if "application/json" in request.headers.get("content-type", ""):
        try:
            body = json.loads(await request.body() or b"{}")
            if isinstance(body, dict):
                params.update({k: v for k, v in body.items() if k not in params})
        except ValueError:
            pass
    try:
        if params.get("district_id") not in (None, ""):
            return int(params["district_id"])
        if "contract_id" in params:
            return await _scalar(db, select(Customer.district_id).join(Contract, Contract.customer_id == Customer.id)
                                 .where(Contract.id == int(params["contract_id"])))
        if "request_id" in params:
            return await _scalar(db, select(ServiceRequest.district_id).where(ServiceRequest.id == int(params["request_id"])))
        if "appeal_id" in params:
            return await _scalar(db, select(Appeal.district_id).where(Appeal.id == int(params["appeal_id"])))
        if "form_id" in params:
            return await _scalar(db, select(ServiceRequest.district_id).join(OrderForm, OrderForm.request_id == ServiceRequest.id)
                                 .where(OrderForm.id == int(params["form_id"])))
        if "payment_id" in params:
            return await _scalar(db, select(Customer.district_id).join(Payment, Payment.customer_id == Customer.id)
                                 .where(Payment.id == int(params["payment_id"])))
        if "invoice_id" in params:
            return await _scalar(db, select(Customer.district_id).join(Invoice, Invoice.customer_id == Customer.id)
                                 .where(Invoice.id == int(params["invoice_id"])))
        if "vehicle_id" in params:
            return await _scalar(db, select(Vehicle.district_id).where(Vehicle.id == int(params["vehicle_id"])))
        if "driver_id" in params:
            return await _scalar(db, select(User.district_id).where(User.id == int(params["driver_id"])))
        if "alert_id" in params:
            return await _scalar(db, select(GpsAlert.district_id).where(GpsAlert.id == int(params["alert_id"])))
        if "report_id" in params:
            return await _scalar(db, select(GpsReport.district_id).where(GpsReport.id == int(params["report_id"])))
        if "customer_id" in params:
            return await _cust_district(db, params["customer_id"])
        if "change_id" in params:
            return await _scalar(db, select(GeozoneRequest.district_id).where(GeozoneRequest.id == int(params["change_id"])))
        if "write_id" in params:
            return await _scalar(db, select(GpsSource.district_id).join(Geozone, Geozone.source_id == GpsSource.id)
                                 .join(GeozoneWrite, GeozoneWrite.geozone_id == Geozone.id).where(GeozoneWrite.id == int(params["write_id"])))
        if params.get("geozone_id") not in (None, ""):
            return await _scalar(db, select(GpsSource.district_id).join(Geozone, Geozone.source_id == GpsSource.id)
                                 .where(Geozone.id == int(params["geozone_id"])))
        if params.get("folder_id") not in (None, ""):
            return await _scalar(db, select(GeozoneFolder.district_id).where(GeozoneFolder.id == int(params["folder_id"])))
        if params.get("stir"):
            return await _scalar(db, select(Customer.district_id).where(Customer.stir == str(params["stir"])).limit(1))
    except (TypeError, ValueError):
        return None
    return None


def is_closed(c: dict | None, district_id: int | None, user_districts: list[int]) -> bool:
    if not c:
        return False
    if c["all"]:
        return True
    if district_id is not None:
        return district_id in c["districts"]
    return bool(user_districts) and set(user_districts) <= set(c["districts"])


async def check(db: AsyncSession, request: Request, user: User) -> None:
    """Yopilgan funksiyaga oddiy xodim so'rovi — 403 `function_closed` (sabab bilan)."""
    if not affected(user):
        return
    route = request.scope.get("route")
    path = getattr(route, "path", None)
    if not path:
        return
    keys = match(user.role, request.method, path)
    if not keys:
        return
    cmap = closed_map(await rows_for(db, user.role.value))
    hits = [k for k in keys if k in cmap]
    if not hits:
        return
    district_id = await request_district(db, request)
    for k in hits:
        if is_closed(cmap[k], district_id, user.district_ids):
            raise AppError(403, "function_closed", f"Bu funksiya rol rahbari tomonidan yopilgan: {cmap[k]['reason']}",
                           details={"fn": k, "parent": BY_KEY[k][1].parent, "reason": cmap[k]["reason"]})
