"""Vaziyat paneli jurnali: hodisa turi bo'yicha alohida PDF (bitta tur — PDF, hammasi — ZIP ichida turlar bo'yicha PDF'lar)."""
import io
import zipfile
from datetime import timedelta
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.services.order_form_pdf import _fonts

KIND_UZ = {
    "act_contract_review": "Buxgalter tekshiruviga yuborildi",
    "act_contract_review_ok": "Didox'ga yuborishga ruxsat berildi",
    "act_contract_sent": "Kontragentga yuborildi (Didox)",
    "act_contract_didox_signed": "Kontragent Didox'da imzoladi",
    "act_contract_didox_rejected": "Kontragent Didox'da rad etdi",
    "didox_account_changed": "Didox ulanishi o'zgardi",
    "didox_down": "Didox ulanishi ishlamayapti",
    "didox_ok": "Didox ulanishi tiklandi",
    "contract_template_changed": "Shartnoma shabloni o'zgardi",
    "act_request_created": "Murojaat yaratildi", "act_request_cancelled": "Murojaat bekor qilindi",
    "act_assigned": "Mashina biriktirildi", "act_reassigned": "Qayta biriktirildi", "request_reassigned": "Qayta biriktirildi (ogohlantirish)", "contract_deleted": "Shartnoma o'chirildi", "act_form_printed": "Varaqa chop etildi",
    "act_print_confirmed": "Varaqa printerdan chiqdi", "act_form_closed": "Murojaat varaqa bilan yopildi",
    "act_act_completed": "Dalolatnoma bilan yakunlandi", "act_contract_started": "Shartnoma boshlandi", "act_contract_request": "Kontragent so'rovi", "act_branch_created": "Yangi filial", "act_site_created": "Yangi bozor nuqtasi", "act_site_confirmed": "Bozor joylashuvi tarkibi bilan tasdiqlandi", "act_site_moved": "Bozor nuqtasi ko'chirildi",
    "act_contract_saved": "Shartnoma ma'lumotlari saqlandi", "act_contract_signed": "Shartnoma imzolandi",
    "act_contract_imported": "Mavjud shartnoma kiritildi", "act_contract_import": "Excel'dan shartnomalar kiritildi",
    "act_registry_batch_deleted": "Reestr yuklamasi o'chirildi", "act_registry_moved": "Reestr qatorlari o'z tumaniga ko'chirildi",
    "act_contract_moved": "Shartnomalar boshqa tumanga ko'chirildi",
    "act_contract_approved": "Shartnoma tasdiqlandi", "act_contract_returned": "Shartnoma qaytarildi",
    "act_tariff_set": "Ta'rif o'zgardi", "act_tariff_lock": "Ta'rif qulfi", "act_payment": "To'lov kiritildi",
    "act_payment_cancelled": "To'lov bekor qilindi", "act_payment_import": "To'lovlar importi",
    "act_invoices_generated": "Oy yopildi (fakturalar)", "act_invoices_sent": "Fakturalar jo'natildi",
    "act_invoice_manual_sent": "Faktura qo'lda topshirildi", "act_gps_import": "GPS geozonalari importi", "act_gps_connect": "GPS ulanishi", "act_gps_sync": "GPS sinxronlash", "act_vehicle_no_gps": "GPS'siz mashina qo'shildi", "act_vehicle_passport": "Texnika pasporti o'zgardi", "act_vehicle_firm": "Firma / mashina firmasi", "act_driver_created": "Haydovchi kiritildi", "act_driver_updated": "Haydovchi kartasi o'zgardi", "act_driver_archived": "Haydovchi arxivga o'tkazildi", "act_driver_restored": "Haydovchi arxivdan qaytarildi", "act_gps_token_ok": "GPS tokeni tiklandi", "gps_token_dead": "GPS tokeni yaroqsiz (zaxiraga o'tildi)", "gps_token_down": "GPS ma'lumoti to'xtadi (token yo'q)", "gps_zones_gone": "SmartGPS'da geozonalar ommaviy yo'qoldi (himoya)", "act_gps_zones_gone": "Yo'qolgan geozonalar: tasdiqlandi / saqlab qolindi", "act_geozone_folder": "Geozona guruhi (yaratildi / o'zgardi / o'chirildi)", "act_geozone_rule": "Geozona huquqi", "act_geozone_request": "Geozona so'rovi (yuborildi / rad etildi / bekor qilindi)", "geozone_change": "Geozona yaratildi / o'zgardi / o'chirildi", "gps_no_entry": "Mahallaga texnika kirmagan", "gps_day_summary": "GPS kun yakuni",
    "act_location_confirmed": "Shartnomadagi koordinata tasdiqlandi", "act_customer_link": "Filial / bozor biriktirildi yoki uzildi", "location_mismatch": "Koordinata mos kelmadi", "location_changed": "GPS joylashuvni o'zgartirdi", "schedule_changed": "Grafik o'zgartirildi (izoh bilan)", "head_staff": "Rol rahbari xodim bo'yicha amal", "head_function": "Rol rahbari funksiyani yopdi / ochdi", "head_cleanup": "Rol rahbari tumanni tozaladi (shartnomalar o'chirildi)", "vehicle_repair": "Mashina nosoz / nosozdan chiqdi", "vehicle_transfer": "Texnika boshqa tumanga ko'chirildi", "hashar": "Hashar (bir kunlik yordam)", "smartgps_zone": "SmartGPS geozonasi (xato / o'zgargan / o'chirildi)", "schedule_missed": "Grafik to'ldirilmadi (15 kundan o'tdi)", "server_error": "Kutilmagan server xatosi", "data_error": "Baza cheklovi (takror / uzun qiymat)",
    "request_overdue": "Muddati o'tgan murojaatlar", "act_suspect": "Shubhali dalolatnoma", "order_locked": "Varaqa bloklandi",
    "order_reprint": "Qayta chop etishga ruxsat", "customer_updated": "Korxona o'zgartirildi", "customer_created": "Korxona qo'shildi",
    "mfa_enabled": "2FA ulandi", "mfa_reset": "2FA qayta o'rnatildi", "mfa_backup_used": "Zaxira kod bilan kirildi",
}


def kind_label(kind: str) -> str:
    return KIND_UZ.get(kind, kind)


def render(kind: str, rows: list[tuple], districts: dict[int, str], period: str) -> bytes:
    """rows: (created_at UTC, district_id, actor_name, message, level)."""
    _fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=kind_label(kind))
    st = ParagraphStyle("n", fontName="DejaVu", fontSize=8.5, leading=11)
    h = ParagraphStyle("h", fontName="DejaVu-Bold", fontSize=14, leading=18)
    story = [Paragraph(escape(f"Vaziyat paneli — {kind_label(kind)}"), h),
             Paragraph(escape(f"Davr: {period} · Yozuvlar: {len(rows)}"), st), Spacer(1, 4 * mm)]
    data = [[Paragraph(f"<b>{x}</b>", st) for x in ("№", "Sana, vaqt", "Tuman", "Xodim", "Hodisa")]]
    for i, (at, did, actor, msg, _lvl) in enumerate(rows, start=1):
        local = (at + timedelta(hours=5)).strftime("%d.%m.%Y %H:%M")
        data.append([str(i), local, Paragraph(escape(districts.get(did, "—") if did else "—"), st),
                     Paragraph(escape(actor or "—"), st), Paragraph(escape(msg), st)])
    t = Table(data, colWidths=[10 * mm, 30 * mm, 38 * mm, 45 * mm, 150 * mm], repeatRows=1)
    t.setStyle(TableStyle([("FONTNAME", (0, 0), (-1, -1), "DejaVu"), ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                           ("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2ee")),
                           ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(t)
    doc.build(story)
    return buf.getvalue()


def bundle(groups: dict[str, list[tuple]], districts: dict[int, str], period: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for kind, rows in sorted(groups.items(), key=lambda x: kind_label(x[0])):
            z.writestr(f"{kind}.pdf", render(kind, rows, districts, period))
    return out.getvalue()
