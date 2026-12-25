"""R2b: rol rahbari yopa oladigan funksiyalar katalogi (qaror 2026-12-10).

Funksiya = menyu bo'limi (`section`) yoki ichidagi asosiy amal (`action`, `parent` — bo'lim). Bo'lim yopilsa — uning amallari ham.
Har funksiya server yo'llariga bog'langan: (metod, yo'l andozasi yoki «prefiks*»). Yopilgan funksiyaga oddiy xodim so'rovi — 403
`function_closed`; rahbar va admin ta'sirlanmaydi. Tuman bo'yicha yopish — so'rovdagi tuman (`district_id` yoki resursdan)."""
from dataclasses import dataclass

from app.models.enums import Role

A = "/api/v1"


@dataclass(frozen=True)
class Fn:
    key: str
    kind: str  # section | action
    group: str  # menyu guruhi (i18n: nav_g_*)
    routes: tuple[tuple[str, str], ...]
    parent: str | None = None


def _r(*items: str) -> tuple[tuple[str, str], ...]:
    out = []
    for it in items:
        method, path = it.split(" ", 1)
        out.append((method, A + path))
    return tuple(out)


FUNCTIONS: dict[Role, list[Fn]] = {
    Role.gps: [
        Fn("gps_today", "section", "nav_g_control", _r("GET /gps/today", "GET /gps/alerts")),
        Fn("gps_book", "section", "nav_g_control", _r("GET /gps/book*", "PUT /gps/book*", "GET /gps/coverage*", "GET /gps/objects*")),
        Fn("gps_requests", "section", "nav_g_appeals", _r("GET /gps/requests", "GET /gps/requests/{request_id}/vehicles")),
        Fn("gps_assign", "action", "nav_g_appeals", _r("POST /gps/requests/{request_id}/assign"), "gps_requests"),
        Fn("gps_schedule", "section", "nav_g_plans", _r("GET /gps/schedule", "GET /gps/schedule/week", "GET /gps/schedule/recalc", "GET /gps/waybills",
                                                       "GET /gps/hashar*")),
        Fn("gps_schedule_edit", "action", "nav_g_plans", _r("PUT /gps/schedule", "POST /gps/schedule/copy", "POST /gps/schedule/recalc", "POST /gps/schedule/import*",
                                                           "POST /gps/mahalla-groups*", "PUT /gps/mahalla-groups*", "DELETE /gps/mahalla-groups*"),
           "gps_schedule"),
        Fn("gps_hashar", "action", "nav_g_plans", _r("POST /gps/hashar*"), "gps_schedule"),
        Fn("gps_tex", "section", "nav_g_plans", _r("GET /gps/texnika*", "PUT /gps/texnika*")),
        Fn("gps_vehicles", "section", "nav_g_plans", _r("GET /gps/vehicles", "GET /gps/vehicles/year*", "GET /gps/vehicles/{vehicle_id}/passport", "GET /gps/vehicles/{vehicle_id}/files/{file_id}")),
        Fn("gps_vehicles_edit", "action", "nav_g_plans", _r("POST /gps/vehicles", "PATCH /gps/vehicles/{vehicle_id}", "POST /gps/schedule/unmatched/add-vehicle"), "gps_vehicles"),
        Fn("gps_passport_edit", "action", "nav_g_plans", _r("PUT /gps/vehicles/{vehicle_id}/passport", "POST /gps/vehicles/{vehicle_id}/files"), "gps_vehicles"),
        Fn("gps_drivers", "section", "nav_g_plans", _r("GET /gps/drivers*")),
        Fn("gps_drivers_edit", "action", "nav_g_plans", _r("POST /gps/drivers*", "PUT /gps/drivers/{driver_id}"), "gps_drivers"),
        Fn("gps_live", "section", "nav_g_map", _r("GET /gps/live", "GET /gps/map", "GET /gps/vehicles/{vehicle_id}/track")),
        Fn("gps_trails", "section", "nav_g_map", _r("GET /gps/trails*")),
        Fn("gps_reports", "section", "nav_g_plans", _r("GET /gps/reports*", "POST /gps/reports", "DELETE /gps/reports/{report_id}")),
        Fn("gps_locations", "section", "nav_g_map", _r("GET /gps/locations", "GET /gps/zones", "GET /gps/locations/auto-match",
                                                         "GET /gps/locations/{customer_id}/zones")),
        Fn("gps_loc_confirm", "action", "nav_g_map", _r("POST /gps/locations/{customer_id}/confirm", "POST /gps/locations/auto-match"),
           "gps_locations"),
        Fn("gps_loc_smartgps", "action", "nav_g_map", _r("POST /gps/zones*"), "gps_locations"),
        Fn("gps_geozones", "section", "nav_g_map", _r("GET /gps/geozones*")),
        Fn("gps_geozones_groups", "action", "nav_g_map", _r("POST /gps/geozones/folders*", "PATCH /gps/geozones/folders/{folder_id}",
                                                             "PUT /gps/geozones/folders/{folder_id}/items", "POST /gps/geozones/nodes", "PUT /gps/geozones/folders/{folder_id}/shape", "POST /gps/geozones/placement"), "gps_geozones"),
        Fn("gps_geozones_edit", "action", "nav_g_map", _r("POST /gps/geozones/changes*", "POST /gps/geozones/writes*"), "gps_geozones"),
        Fn("gps_sites", "action", "nav_g_map", _r("POST /sites*", "PUT /sites*"), "gps_locations"),
    ],
    Role.legal: [
        Fn("legal_new_contract", "action", "nav_g_work", _r(
            "POST /contracts/start", "POST /contracts/counterparty", "POST /contracts/branch", "POST /contracts", "POST /contracts/check",
            "POST /contracts/requests", "PUT /contracts/{contract_id}/draft", "PUT /contracts/{contract_id}", "POST /contracts/{contract_id}/check",
            "POST /contracts/{contract_id}/review")),
        Fn("legal_sign", "action", "nav_g_work", _r("POST /contracts/{contract_id}/send", "POST /contracts/{contract_id}/mark-signed",
                                                    "POST /contracts/{contract_id}/sign", "POST /contracts/{contract_id}/scan-upload")),
        Fn("legal_existing", "action", "nav_g_work", _r("POST /contracts/existing", "GET /contracts/existing/template", "POST /contracts/existing/import", "POST /contracts/existing/fix-districts")),
        Fn("legal_links", "action", "nav_g_work", _r("POST /contracts/customers*")),
        Fn("legal_appeals_review", "action", "nav_g_work", _r("POST /appeals/{appeal_id}/accept", "POST /appeals/{appeal_id}/reject")),
        Fn("legal_order_close", "action", "nav_g_work", _r("POST /order-forms/{form_id}/scan", "POST /order-forms/{form_id}/verify",
                                                           "POST /order-forms/{form_id}/close")),
    ],
    Role.operator: [
        Fn("op_request", "action", "nav_g_calls", _r("POST /requests")),
        Fn("op_new_company", "action", "nav_g_appeals", _r("POST /appeals/new-company", "POST /appeals")),
    ],
    Role.accountant: [
        Fn("acc_contract_review", "action", "nav_g_work", _r("POST /contracts/{contract_id}/review-ok", "POST /contracts/{contract_id}/approve",
                                                             "POST /contracts/{contract_id}/return")),
        Fn("acc_payments", "action", "nav_g_finance", _r("POST /accounting/payments", "POST /accounting/payments/{payment_id}/cancel",
                                                         "POST /accounting/payments/import")),
        Fn("acc_invoices", "action", "nav_g_finance", _r("POST /accounting/invoices/generate", "POST /accounting/invoices/send",
                                                         "POST /accounting/invoices/{invoice_id}/mark-sent")),
    ],
}

NAME_UZ: dict[str, str] = {
    "gps_today": "Bugun (GPS nazorat)",
    "gps_book": "Qamrov kitobi",
    "gps_requests": "Murojaatlar (qizil / sariq)",
    "gps_assign": "Murojaatga mashina biriktirish",
    "gps_schedule": "Kunlik ish jadvali",
    "gps_schedule_edit": "Grafikni tahrirlash",
    "gps_hashar": "Hashar (bir kunlik yordam) — so'rash / berish",
    "gps_tex": "Texnika",
    "gps_vehicles": "Mening mashinalarim",
    "gps_vehicles_edit": "GPS'siz mashina qo'shish / belgilash",
    "gps_passport_edit": "Texnika pasportini to'ldirish",
    "gps_drivers": "Haydovchilar",
    "gps_drivers_edit": "Haydovchi kiritish / tahrirlash",
    "gps_live": "Xarita: jonli texnika",
    "gps_trails": "Treklar (yurgan yo'li, to'xtashlar)",
    "gps_reports": "Hisobotlar",
    "gps_locations": "Joylashuvni tasdiqlash",
    "gps_loc_confirm": "Joylashuvni tasdiqlash tugmasi",
    "gps_loc_smartgps": "Geozonani SmartGPS'ga yuborish / o'chirish",
    "gps_geozones": "Xarita: geozonalar (guruh daraxti)",
    "gps_geozones_edit": "Geozonani chizish, o'zgartirish, o'chirish",
    "gps_geozones_groups": "Geozona guruhlarini yaratish / ko'chirish / o'chirish",
    "gps_sites": "Bozor joylashuvini chizish / tasdiqlash",
    "legal_new_contract": "Yangi shartnoma",
    "legal_sign": "Imzoga yuborish / imzolandi",
    "legal_existing": "Mavjud shartnomalar importi",
    "legal_links": "Filial / bozor biriktirish (mavjud shartnomalar)",
    "legal_appeals_review": "Murojaatlarni ko'rib chiqish",
    "legal_order_close": "Buyurtma varaqasini yopish",
    "op_request": "Murojaat yaratish",
    "op_new_company": "Yangi korxona arizasi",
    "acc_contract_review": "Shartnoma tekshiruvi va tasdig'i",
    "acc_payments": "To'lovlarni kiritish",
    "acc_invoices": "Schyot-fakturalar",
}

BY_KEY: dict[str, tuple[Role, Fn]] = {f.key: (role, f) for role, fns in FUNCTIONS.items() for f in fns}


def _hit(pattern: str, path: str) -> bool:
    return path.startswith(pattern[:-1]) if pattern.endswith("*") else path == pattern


def match(role: Role, method: str, route_path: str) -> list[str]:
    """So'rovga mos funksiyalar (amal + uning bo'limi)."""
    keys: list[str] = []
    for f in FUNCTIONS.get(role, []):
        if any(m == method and _hit(p, route_path) for m, p in f.routes):
            keys.append(f.key)
            if f.parent:
                keys.append(f.parent)
    return keys


def role_functions(role: Role) -> list[Fn]:
    return list(FUNCTIONS.get(role, []))
