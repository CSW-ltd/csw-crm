"""Barcha modellar shu yerdan import qilinadi (Alembic autogenerate ham shuni ishlatadi)."""
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Enum as SAEnum, Double, Float, ForeignKey, Index, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint, false as sa_false, true as sa_true
from sqlalchemy.dialects.mysql import MEDIUMBLOB, MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, utcnow
from app.models.enums import (AppealStatus, ContractType, FailReason, FileKind, LocationStatus, RequestSource, RequestStatus, Role,
                              ShiftStatus, SituationLevel, WasteType)


def enum_col(enum_cls):
    # VARCHAR sifatida saqlanadi: yangi qiymat qo'shish migratsiyasiz ishlaydi
    return SAEnum(enum_cls, native_enum=False, length=20, validate_strings=True)


class Region(Base):
    __tablename__ = "regions"
    # Admin yopib qo'ysa — managerlar bu viloyat tumanlarining ta'rifini o'zgartira olmaydi
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    tariff_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class Provider(Base):
    """Xizmat ko'rsatuvchi kompaniya (viloyat bo'yicha). `code` avtonaryad raqamida ishlatiladi."""
    __tablename__ = "providers"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    code: Mapped[str] = mapped_column(String(10), unique=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), unique=True)
    # Rekvizitlar (schyot-faktura uchun)
    full_name: Mapped[str | None] = mapped_column(String(200))
    inn: Mapped[str | None] = mapped_column(String(9))
    address: Mapped[str | None] = mapped_column(String(255))
    bank: Mapped[str | None] = mapped_column(String(150))
    mfo: Mapped[str | None] = mapped_column(String(5))
    account: Mapped[str | None] = mapped_column(String(20))
    phone: Mapped[str | None] = mapped_column(String(30))
    oked: Mapped[str | None] = mapped_column(String(10))
    director: Mapped[str | None] = mapped_column(String(150))
    chief_accountant: Mapped[str | None] = mapped_column(String(150))
    region: Mapped[Region] = relationship()


class District(Base):
    __tablename__ = "districts"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Tuman GPS radiusi (100–300 m); bo'sh bo'lsa umumiy sozlama ishlaydi
    gps_radius_m: Mapped[int | None] = mapped_column(Integer)
    # Printer agentisiz rejim: GPS «Varaqa chiqdi»ni o'zi tasdiqlaydi (agent o'rnatilguncha). Admin o'chiradi.
    print_manual_confirm: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    tariff_locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())  # manager o'zgartira olmaydi
    soato: Mapped[str | None] = mapped_column(String(7))  # R4: SOATO boshi (viloyat + tuman, 7 raqam) — reestr qatorlarini yo'naltirish
    region: Mapped[Region] = relationship()


class UserDistrict(Base):
    """Manager, yurist va operator uchun tumanlar doirasi (bir nechta bo'lishi mumkin)."""
    __tablename__ = "user_districts"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), primary_key=True)


class UserPermission(TimestampMixin, Base):
    """Xodimga berilgan ruxsat (masalan, "customers.edit"). Admin uchun yozilmaydi — admin hammasiga ega."""
    __tablename__ = "user_permissions"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    granted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    full_name: Mapped[str] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(30))
    role: Mapped[Role] = mapped_column(enum_col(Role), index=True)
    # Haydovchi va GPS xodimi uchun: qaysi tumanga biriktirilgan
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    language: Mapped[str] = mapped_column(String(5), default="uz")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Admin bergan vaqtinchalik paroldan keyin birinchi kirishda almashtirish shart
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime)
    # Manager yaratgan xodim admin tasdiqlamaguncha "pending" (kira olmaydi)
    approval_status: Mapped[str] = mapped_column(String(10), default="approved", server_default="approved")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # Admin 2FA (TOTP): kalit Fernet bilan shifrlangan; totp_last_step — oxirgi qabul qilingan kod (qayta ishlatilmaydi)
    totp_secret_enc: Mapped[str | None] = mapped_column(String(255))
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    totp_last_step: Mapped[int | None] = mapped_column(Integer)
    is_head: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())  # R1: rol rahbari (doira — respublika, 2FA)
    prefs: Mapped[str | None] = mapped_column(Text)  # JSON: shaxsiy UI sozlamalari (stats_topics / stats_roles — orolcha tartibi)
    district: Mapped[District | None] = relationship()
    # Xodimlar soni kichik (~20) — ruxsat va doira har doim birga yuklanadi
    perm_rows: Mapped[list[UserPermission]] = relationship(lazy="selectin", cascade="all, delete-orphan",
                                                           foreign_keys=[UserPermission.user_id])
    district_rows: Mapped[list[UserDistrict]] = relationship(lazy="selectin", cascade="all, delete-orphan")

    @property
    def permissions(self) -> list[str]:
        from app.core.permissions import ALL_CODES
        return sorted(ALL_CODES) if self.role == Role.admin else sorted(p.code for p in self.perm_rows)

    @property
    def district_ids(self) -> list[int]:
        """Ishlash doirasi: GPS/haydovchi — bitta tuman; manager/yurist/operator — biriktirilgan tumanlar."""
        ids = {d.district_id for d in self.district_rows}
        if self.district_id:
            ids.add(self.district_id)
        return sorted(ids)

    def can(self, code: str) -> bool:
        return self.role == Role.admin or any(p.code == code for p in self.perm_rows)


class UserLogin(Base):
    """Xodimning tizimdagi kuni (Toshkent): login / 2FA (logins) va sessiya yangilanishi (last_at) — Statistika «Ishchilar»."""
    __tablename__ = "user_logins"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    first_at: Mapped[datetime] = mapped_column(DateTime)
    last_at: Mapped[datetime] = mapped_column(DateTime)
    logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class UserBackupCode(Base):
    """Admin 2FA zaxira kodlari (bir martalik, HMAC xeshi). Qayta ulashda eskilari o'chiriladi."""
    __tablename__ = "user_backup_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class Vehicle(Base):
    __tablename__ = "vehicles"
    id: Mapped[int] = mapped_column(primary_key=True)
    plate: Mapped[str] = mapped_column(String(20), unique=True)
    model: Mapped[str | None] = mapped_column(String(80))
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # manual — admin qo'shgan; gps — sinxron SmartGPS/Wialon «Мониторинг» ro'yxatidan yaratgan (ro'yxatdan chiqsa faolsizlanadi)
    origin: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")
    gps_name: Mapped[str | None] = mapped_column(String(150))  # SmartGPS'dagi obyekt nomi (oxirgi sinxron)
    # GPS o'rnatilmagan (agent `gps_siz`): texnikada yurgan = o'sha kuni grafik / ТЕХ СВОДКА'da bor; «topilmadi» ogohlantirishi chiqmaydi
    no_gps: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    firm_id: Mapped[int | None] = mapped_column(ForeignKey("vehicle_firms.id", name="fk_vehicles_firm"))  # balansida turgan MChJ


class Shift(TimestampMixin, Base):
    """Kunlik smena: GPS xodimi haydovchini mashina bilan juftlaydi."""
    __tablename__ = "shifts"
    id: Mapped[int] = mapped_column(primary_key=True)
    driver_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"), index=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    opened_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[ShiftStatus] = mapped_column(enum_col(ShiftStatus), default=ShiftStatus.opened, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    odometer_start: Mapped[int | None] = mapped_column(Integer)
    odometer_end: Mapped[int | None] = mapped_column(Integer)
    fuel_start: Mapped[float | None] = mapped_column(Numeric(6, 1))
    fuel_end: Mapped[float | None] = mapped_column(Numeric(6, 1))
    vehicle_photo_key: Mapped[str | None] = mapped_column(String(255))
    last_lat: Mapped[float | None] = mapped_column(Double)
    last_lng: Mapped[float | None] = mapped_column(Double)
    last_location_at: Mapped[datetime | None] = mapped_column(DateTime)
    driver: Mapped[User] = relationship(foreign_keys=[driver_id])
    vehicle: Mapped[Vehicle] = relationship()


class Customer(TimestampMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("district_id", "name_key", name="uq_customers_district_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    fixed_no: Mapped[str] = mapped_column(String(20), unique=True)  # eski doimiy raqam, masalan A-0101
    # Korxona maxsus raqami: 3 harf + 2 raqam (KTR47). STIR o'rniga — maktablar kabi tashkilotlarda STIR bir xil bo'lishi mumkin.
    # Yangi korxonaga avtomatik beriladi (app.services.customer_code), o'zgarmaydi.
    code: Mapped[str | None] = mapped_column(String(5), unique=True)
    # STIR Excel'da yo'q — keyin yuridik bo'lim to'ldiradi; takrorlanmaydi (keyin Soliq API orqali tekshiriladi)
    stir: Mapped[str | None] = mapped_column(String(9), unique=True)
    # D2b: legal — yuridik shaxs / YaTT; self_employed — o'zini o'zi band qilgan shaxs (JSHSHIR bilan, bank hisobisiz, karta orqali to'laydi)
    kind: Mapped[str] = mapped_column(String(20), default="legal", server_default="legal")
    pinfl: Mapped[str | None] = mapped_column(String(14), unique=True)  # JSHSHIR (14 raqam) — o'zini o'zi band qilganlar uchun majburiy
    # D3a: filial — bosh tashkilot (bitta STIR, bitta hisob) ostida; STIR va bank rekvizitlari bosh tashkilotda, filialda — o'z manzili,
    # joylashuvi, tumani, maxsus raqami, shartnomasi va hisob-kitobi. Bir pog'onali (filialning filiali yo'q).
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), index=True)
    # D3b: bozor (umumiy nuqta) ichidagi korxona — joylashuv nuqtadan olinadi (GPS bir marta tasdiqlaydi), shartnoma — o'ziniki
    site_id: Mapped[int | None] = mapped_column(ForeignKey("sites.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    name_key: Mapped[str] = mapped_column(String(200))  # birlashtirish uchun normallashtirilgan nom
    brand: Mapped[str | None] = mapped_column(String(150))  # D1: ko'chadagi (brend) nomi, ixtiyoriy
    activity_type: Mapped[str | None] = mapped_column(String(100))
    director: Mapped[str | None] = mapped_column(String(150))
    phone: Mapped[str | None] = mapped_column(String(30))
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    address: Mapped[str | None] = mapped_column(String(255))  # obyekt (xizmat ko'rsatiladigan joy) manzili
    # Rekvizitlar (shartnoma uchun)
    legal_address: Mapped[str | None] = mapped_column(String(255))
    bank: Mapped[str | None] = mapped_column(String(150))
    mfo: Mapped[str | None] = mapped_column(String(5))
    account: Mapped[str | None] = mapped_column(String(20))
    oked: Mapped[str | None] = mapped_column(String(10))
    cadastre: Mapped[str | None] = mapped_column(String(40))
    is_rented: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())  # obyekt ijarada
    lat: Mapped[float | None] = mapped_column(Double)
    lng: Mapped[float | None] = mapped_column(Double)
    location_status: Mapped[LocationStatus] = mapped_column(enum_col(LocationStatus), default=LocationStatus.none, server_default="none")
    # Koordinata kim tomonidan: legal (shartnomada) | driver (birinchi tashrif) | manager (tasdiq/qo'lda)
    location_source: Mapped[str | None] = mapped_column(String(10))
    # Obyekt chegarasi (JSON: circle radius yoki polygon nuqtalari) va uni tasdiqlagan GPS xodimi
    geofence: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    location_confirmed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    location_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(10), default="manual", server_default="manual")
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id"))
    district: Mapped[District] = relationship()
    parent: Mapped["Customer | None"] = relationship(remote_side=[id], lazy="selectin", join_depth=1)
    contacts: Mapped[list["CustomerContact"]] = relationship(order_by="CustomerContact.id", cascade="all, delete-orphan")
    contracts: Mapped[list["Contract"]] = relationship(order_by="Contract.id", viewonly=True)

    def active_contract(self, today: date | None = None) -> "Contract | None":
        """Bugun amal qiladigan shartnoma (contracts oldindan yuklangan bo'lishi kerak)."""
        today = today or date.today()
        return next((c for c in reversed(self.contracts) if c.is_active and c.valid_from <= today <= c.valid_to), None)

    @property
    def new_contract(self) -> bool:
        """GPS kartasida «Yangi shartnoma» belgisi: amaldagi shartnoma oxirgi 30 kunda imzolangan."""
        from app.services.contracts import is_new
        return is_new(self.active_contract())

    @property
    def missing_fields(self) -> list[str]:
        """Mashina biriktirish uchun yetishmayotgan ma'lumot: amaldagi shartnoma (STIR o'rniga maxsus raqam ishlatiladi)."""
        return [] if self.active_contract() is not None else ["contract"]


class Site(TimestampMixin, Base):
    """D3b: umumiy nuqta (bozor) — bir nechta korxona bitta idish/maydondan foydalanadi. T1c (2026-12-25): legal bozor shartnomasidan
    ochadi (customer_id — bozor boshqaruvi) va tashkilotlarni biriktiradi → `pending`; GPS joylashuvini tarkibi bilan tasdiqlaydi
    (`confirmed`) — ichidagi barcha korxonalar joylashuvi ham tasdiqlanadi. Hajm korxonalarga taqsimlanmaydi."""
    __tablename__ = "sites"
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20), default="market", server_default="market")
    name: Mapped[str] = mapped_column(String(200))
    lat: Mapped[float | None] = mapped_column(Double)
    lng: Mapped[float | None] = mapped_column(Double)
    geofence: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", name="fk_sites_customer", use_alter=True), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="confirmed", server_default="confirmed")  # pending | confirmed
    confirmed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)


class CustomerPhoto(Base):
    """D2c: bino (obyekt) rasmi — korxonaga 3 tagacha; JPEG (serverda o'tkazilgan, kichraytirilgan, metama'lumotsiz), S3'da."""
    __tablename__ = "customer_photos"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(255))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(Integer)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class CustomerContact(TimestampMixin, Base):
    __tablename__ = "customer_contacts"
    __table_args__ = (UniqueConstraint("customer_id", "phone", name="uq_customer_contacts_phone"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    name: Mapped[str | None] = mapped_column(String(150))
    phone: Mapped[str] = mapped_column(String(30))


class ImportBatch(TimestampMixin, Base):
    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    file_name: Mapped[str] = mapped_column(String(255))
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    rows_total: Mapped[int] = mapped_column(Integer, default=0)
    customers_created: Mapped[int] = mapped_column(Integer, default=0)
    customers_merged: Mapped[int] = mapped_column(Integer, default=0)
    rows_skipped: Mapped[int] = mapped_column(Integer, default=0)
    report: Mapped[str | None] = mapped_column(Text)  # JSON: xatolar ro'yxati


class Contract(TimestampMixin, Base):
    __tablename__ = "contracts"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    number: Mapped[str | None] = mapped_column(String(40), unique=True)  # tugallanmagan loyihada bo'sh
    signed_on: Mapped[date | None] = mapped_column(Date)
    type: Mapped[ContractType] = mapped_column(enum_col(ContractType))
    price: Mapped[float | None] = mapped_column(Numeric(14, 2))
    valid_from: Mapped[date] = mapped_column(Date)
    valid_to: Mapped[date] = mapped_column(Date)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # «Yangi shartnoma» jarayoni: draft → signed (faol, buxgalteriya tasdig'ini kutadi) → approved; signed → returned → signed.
    # Hisob-kitob (faktura, debitor) faqat approved. Eski/qo'lda kiritilgan shartnomalar — approved.
    status: Mapped[str] = mapped_column(String(10), default="approved", server_default="approved", index=True)
    annual_volume: Mapped[float | None] = mapped_column(Numeric(12, 2))  # yillik hajm, m³
    annual_trips: Mapped[int | None] = mapped_column(Integer)  # reys bo'yicha shartnomada yillik reyslar soni
    place: Mapped[str | None] = mapped_column(String(100))  # tuzilgan joyi
    sign_method: Mapped[str | None] = mapped_column(String(10))  # electronic | paper
    platform: Mapped[str | None] = mapped_column(String(15))  # didox | hujjat | soliq | other
    platform_id: Mapped[str | None] = mapped_column(String(40))
    scan_key: Mapped[str | None] = mapped_column(String(200))
    scan_name: Mapped[str | None] = mapped_column(String(150))
    scan_type: Mapped[str | None] = mapped_column(String(60))
    signed_at: Mapped[datetime | None] = mapped_column(DateTime)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime)
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    return_comment: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    draft_data: Mapped[str | None] = mapped_column(Text)  # tugallanmagan forma (JSON) — tekshiruvdan o'tmagan
    source: Mapped[str] = mapped_column(String(10), default="flow", server_default="flow")  # flow | manual | import (mavjud shartnoma)
    # Mavjud shartnoma: legal narxni qo'lda kiritgan bo'lsa — o'sha sanadagi ta'rif (solishtirish uchun) va farq sababi
    tariff_price: Mapped[float | None] = mapped_column(Numeric(14, 2))
    price_reason: Mapped[str | None] = mapped_column(String(255))
    # O'chirilgan (arxiv) tugallanmagan shartnoma: raqam/platforma ID bo'shatiladi (qayta kiritish uchun), eskisi shu yerda saqlanadi
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    delete_reason: Mapped[str | None] = mapped_column(String(500))
    archived_number: Mapped[str | None] = mapped_column(String(90))
    # B1: hujjat shu shablon versiyasi bilan chiqadi (imzoga yuborilganda qulflanadi; loyiha — faol versiya)
    template_version_id: Mapped[int | None] = mapped_column(ForeignKey("contract_template_versions.id"))
    # B2 (0039): elektron jarayon — buxgalter oldindan tekshiruvi, Didox'ga yuborish, holatni avtomatik o'qish; qog'oz — istisno (sabab)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    didox_state: Mapped[str | None] = mapped_column(String(12))  # sent | signed | rejected | cancelled | unknown
    didox_raw: Mapped[int | None] = mapped_column(Integer)  # Didox hujjat holati kodi (tekshiruv uchun)
    didox_checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    paper_reason: Mapped[str | None] = mapped_column(String(20))  # no_eri | no_didox | gov | other
    paper_note: Mapped[str | None] = mapped_column(String(500))
    customer: Mapped["Customer"] = relationship(viewonly=True)
    events: Mapped[list["ContractEvent"]] = relationship(order_by="ContractEvent.id", cascade="all, delete-orphan")

    @property
    def display_number(self) -> str:
        """Platforma (Didox / hujjat.uz) raqami bo'lsa — o'sha, aks holda ichki raqam."""
        return self.platform_id or self.number or ""


class DidoxAccount(TimestampMixin, Base):
    """Ijrochi (viloyat) korxonasining Didox akkaunti (B2): STIR + parol, parol DIDOX_ENC_KEY bilan shifrlangan.
    API har 10 daqiqada «Kontragentga yuborildi» shartnomalar holatini o'qiydi — faqat o'qish, Didox'da hech narsa o'zgarmaydi."""
    __tablename__ = "didox_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"), unique=True)
    inn: Mapped[str] = mapped_column(String(14))
    password_enc: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending")  # pending | ok | invalid | down
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(500))


class ContractTemplate(TimestampMixin, Base):
    """Shartnoma shabloni (B1): viloyat (yetkazib beruvchi; bo'sh — standart, boshqa viloyatlar uchun) + tur (main | amendment)."""
    __tablename__ = "contract_templates"
    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("providers.id"))
    kind: Mapped[str] = mapped_column(String(12), default="main")
    name: Mapped[str] = mapped_column(String(150))


class ContractTemplateVersion(Base):
    """Shablon versiyasi: bloklar (JSON, `{kalit}` o'rinbosarlari bilan). Saqlash — yangi versiya; eskisi o'zgarmaydi."""
    __tablename__ = "contract_template_versions"
    __table_args__ = (UniqueConstraint("template_id", "version", name="uq_ctv_template_version"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("contract_templates.id", ondelete="CASCADE"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    blocks: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    note: Mapped[str | None] = mapped_column(String(300))
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Tariff(Base):
    """Davlat ta'rifi (QQS bilan), shartnoma turi bo'yicha: 1 m³ / 1 reys / 1 oy / bir martalik xizmat (D2a). Viloyat bo'yicha (district_id bo'sh) yoki tuman/shahar uchun alohida.
    Sanadan kuchga kiradi; hisob-kitob varaqa yopilgan kundagi ta'rif bo'yicha (tuman ta'rifi bo'lsa — u, aks holda viloyatniki)."""
    __tablename__ = "tariffs"
    id: Mapped[int] = mapped_column(primary_key=True)
    region_id: Mapped[int] = mapped_column(ForeignKey("regions.id"), index=True)
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    type: Mapped[ContractType] = mapped_column(enum_col(ContractType), default=ContractType.by_volume, server_default="by_volume", index=True)
    price: Mapped[float] = mapped_column(Numeric(14, 2))
    valid_from: Mapped[date] = mapped_column(Date, index=True)
    # Ta'rif har yili buyruq asosida o'zgaradi: buyruq raqami va sanasi (yangi ta'rifda majburiy, 0046 dan oldingilarida bo'sh)
    order_no: Mapped[str | None] = mapped_column(String(50))
    order_date: Mapped[date | None] = mapped_column(Date)
    note: Mapped[str | None] = mapped_column(String(255))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by: Mapped["User | None"] = relationship(lazy="selectin")


class ContractEvent(Base):
    """Shartnoma tarixi: kim, qachon, nima qildi (created, edited, signed, approved, returned, resubmitted)."""
    __tablename__ = "contract_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    contract_id: Mapped[int] = mapped_column(ForeignKey("contracts.id", ondelete="CASCADE"), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(15))
    comment: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    actor: Mapped["User | None"] = relationship(lazy="selectin")


class Request(TimestampMixin, Base):
    __tablename__ = "requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(20), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id"))
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    status: Mapped[RequestStatus] = mapped_column(enum_col(RequestStatus), default=RequestStatus.new, index=True)
    waste_type: Mapped[WasteType] = mapped_column(enum_col(WasteType), default=WasteType.household)
    volume_estimate: Mapped[float | None] = mapped_column(Numeric(8, 2))
    preferred_time: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    shift_id: Mapped[int | None] = mapped_column(ForeignKey("shifts.id"), index=True)
    naryad_no: Mapped[str | None] = mapped_column(String(30), unique=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    fail_reason: Mapped[FailReason | None] = mapped_column(enum_col(FailReason))
    fail_note: Mapped[str | None] = mapped_column(Text)
    # Call-center: kim qo'ng'iroq qildi, qayerdan keldi, 72 soatlik muddat, takroriy ariza
    source: Mapped[RequestSource] = mapped_column(enum_col(RequestSource), default=RequestSource.phone, server_default="phone")
    caller_name: Mapped[str | None] = mapped_column(String(150))
    caller_phone: Mapped[str | None] = mapped_column(String(30))
    due_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    is_repeat: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    repeat_of_id: Mapped[int | None] = mapped_column(ForeignKey("requests.id"))
    overdue_notified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    cancel_reason: Mapped[str | None] = mapped_column(String(500))
    # Uch bosqichli jarayon: GPS mashina biriktiradi (haydovchi — kunlik ish jadvalidan)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id"), index=True)

    @property
    def driver_name(self) -> str | None:
        return self.driver.full_name if self.driver else None

    @property
    def stage(self) -> str:
        """Kartaning rangi: red — mashina biriktirilmagan, yellow — chiqindi olinishi kutilmoqda, green — bajarilgan."""
        st = self.status.value
        if st in ("new", "printing"):  # printing — varaqa printerdan chiqqani tasdiqlanmaguncha qizil
            from app.db.base import utcnow
            return "black" if self.created_at and (utcnow() - self.created_at).total_seconds() >= 72 * 3600 else "red"
        if st in ("done", "suspect"):
            return "green"
        if st == "cancelled":
            return "cancelled"
        return "yellow"

    @property
    def overdue(self) -> bool:
        """Normativ muddat (72 soat) o'tgan va hali bajarilmagan."""
        from app.db.base import utcnow
        from app.models.enums import OPEN_STATUSES
        return bool(self.due_at) and self.status.value in OPEN_STATUSES and utcnow() > self.due_at

    customer: Mapped[Customer] = relationship()
    contract: Mapped[Contract | None] = relationship()
    shift: Mapped[Shift | None] = relationship()
    vehicle: Mapped[Vehicle | None] = relationship()
    driver: Mapped[User | None] = relationship(foreign_keys=[driver_id])
    order_form: Mapped["OrderForm | None"] = relationship(back_populates="request", uselist=False)


class Appeal(TimestampMixin, Base):
    """Birinchi murojaat: bazada yo'q korxona qo'ng'iroq qildi — yuridik bo'lim karta va shartnoma ochadi."""
    __tablename__ = "appeals"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(20), unique=True)
    status: Mapped[AppealStatus] = mapped_column(enum_col(AppealStatus), default=AppealStatus.new, index=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    org_name: Mapped[str] = mapped_column(String(200))
    stir: Mapped[str | None] = mapped_column(String(14))  # STIR (9) yoki JSHSHIR (14) — 0060
    address: Mapped[str | None] = mapped_column(String(255))
    activity_type: Mapped[str | None] = mapped_column(String(100))
    caller_name: Mapped[str | None] = mapped_column(String(150))
    caller_phone: Mapped[str | None] = mapped_column(String(30))
    source: Mapped[RequestSource] = mapped_column(enum_col(RequestSource), default=RequestSource.phone)
    waste_type: Mapped[WasteType] = mapped_column(enum_col(WasteType), default=WasteType.household)
    volume_estimate: Mapped[float | None] = mapped_column(Numeric(8, 2))
    preferred_time: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str | None] = mapped_column(Text)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime)
    reject_reason: Mapped[str | None] = mapped_column(String(500))
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"))
    request_id: Mapped[int | None] = mapped_column(ForeignKey("requests.id"))
    # Yangi korxona: yurist shu murojaatdan shartnoma boshladi; shartnoma raqam olganda murojaat yopiladi
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id"))


class ContractRequest(TimestampMixin, Base):
    """Mavjud kontragent bo'yicha so'rov (yangi shartnoma o'rniga): amendment — qo'shimcha shartnoma (buxgalterga),
    branch — yangi filial, address — manzilni o'zgartirish (GPS'ga). Holat: new → done | cancelled."""
    __tablename__ = "contract_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), index=True)
    status: Mapped[str] = mapped_column(String(10), default="new", index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id"))
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    note: Mapped[str | None] = mapped_column(String(500))
    data: Mapped[str | None] = mapped_column(Text)  # JSON: bajarilganda (narx, Didox ID, filial/manzil ma'lumotlari)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    handled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    handled_at: Mapped[datetime | None] = mapped_column(DateTime)


class Notification(TimestampMixin, Base):
    """Xodimga shaxsiy bildirishnoma (masalan, GPS joylashuvni o'zgartirdi — shartnomani kiritgan legal'ga)."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    message: Mapped[str] = mapped_column(String(500))
    params: Mapped[str | None] = mapped_column(Text)  # JSON: tarjima uchun qiymatlar
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    ref_type: Mapped[str | None] = mapped_column(String(20))
    ref_id: Mapped[int | None] = mapped_column(Integer)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)


class WorkSchedule(TimestampMixin, Base):
    """Kunlik ish jadvali: GPS xodimi har tuman uchun mashinani haydovchi va xizmat turi (yuridik/jismoniy) bilan biriktiradi.
    Kelajakdagi GPS-monitoring tizimi shu jadvalni API orqali o'qiydi va to'ldiradi."""
    __tablename__ = "work_schedule"
    __table_args__ = (UniqueConstraint("day", "vehicle_id", name="uq_work_schedule_day_vehicle"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id"))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    service: Mapped[str] = mapped_column(String(12), default="legal")  # "legal" | "individual"
    mahallas: Mapped[str | None] = mapped_column(String(500))  # izoh: ro'yxatda topilmagan mahalla nomlari / erkin matn (PR-D)
    driver_text: Mapped[str | None] = mapped_column(String(150))  # ТЕХ СВОДКА'dagi haydovchi ismi — CRM'da topilmagan bo'lsa
    task: Mapped[str | None] = mapped_column(String(40))  # maxsus topshiriq («Наряд», «Захира») — mahalla emas
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    hashar_id: Mapped[int | None] = mapped_column(ForeignKey("hashar.id", ondelete="SET NULL"))  # bir kunlik yordam (0070) — boshqa tuman texnikasi
    vehicle: Mapped[Vehicle] = relationship()
    driver: Mapped[User | None] = relationship(foreign_keys=[driver_id])
    mahalla_rows: Mapped[list["WorkScheduleMahalla"]] = relationship(lazy="selectin", cascade="all, delete-orphan")

    @property
    def mahalla_ids(self) -> list[int]:
        return sorted(m.mahalla_id for m in self.mahalla_rows)

    object_rows: Mapped[list["WorkScheduleObject"]] = relationship(lazy="selectin", cascade="all, delete-orphan")

    @property
    def object_ids(self) -> list[int]:
        return sorted(o.object_id for o in self.object_rows)


class WorkScheduleMahalla(Base):
    """Jadval qatori ↔ mahalla (ТЕХ СВОДКА o'rnida, PR-D). Bitta mahallaga bir nechta mashina biriktirilishi mumkin."""
    __tablename__ = "work_schedule_mahallas"
    work_schedule_id: Mapped[int] = mapped_column(ForeignKey("work_schedule.id", ondelete="CASCADE"), primary_key=True)
    mahalla_id: Mapped[int] = mapped_column(ForeignKey("mahallas.id", ondelete="CASCADE"), primary_key=True, index=True)


class WorkScheduleObject(Base):
    """Jadval qatori ↔ МСП / konteyner (PR-E1). Bitta obyekt bir nechta mashinada bo'lishi mumkin."""
    __tablename__ = "work_schedule_objects"
    work_schedule_id: Mapped[int] = mapped_column(ForeignKey("work_schedule.id", ondelete="CASCADE"), primary_key=True)
    object_id: Mapped[int] = mapped_column(ForeignKey("gps_objects.id", ondelete="CASCADE"), primary_key=True, index=True)


class WorkScheduleUnmatched(Base):
    """ТЕХ СВОДКА qatori, mashinasi CRM'da topilmagan (agentdagidek qator tashlanmaydi): biriktirish, haydovchi, maxsus ish
    saqlanadi; mashina qo'shilganda (GPS'siz yoki SmartGPS sinxroni) plate_key bo'yicha work_schedule'ga ko'chadi.
    Qamrov / texnika hisobiga kirmaydi — faqat ko'rinish va bog'lash uchun."""
    __tablename__ = "work_schedule_unmatched"
    __table_args__ = (UniqueConstraint("district_id", "day", "plate_key", name="uq_ws_unmatched"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    raw_plate: Mapped[str] = mapped_column(String(40))
    plate_key: Mapped[str] = mapped_column(String(40))
    driver_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    driver_text: Mapped[str | None] = mapped_column(String(150))
    service: Mapped[str] = mapped_column(String(12), default="legal")
    mahalla_ids: Mapped[str | None] = mapped_column(String(1000))  # vergul bilan
    mahallas: Mapped[str | None] = mapped_column(String(500))
    task: Mapped[str | None] = mapped_column(String(40))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def ids(self) -> list[int]:
        return [int(x) for x in (self.mahalla_ids or "").split(",") if x.strip().isdigit()]


class VehicleDayOff(Base):
    """W3a: Grafik'da «Chiqmaydi» — mashina shu kuni ishga chiqmaydi, sabab majburiy (ta'mir, yoqilg'i va h.k.)."""
    __tablename__ = "vehicle_day_off"
    __table_args__ = (UniqueConstraint("day", "vehicle_id", name="uq_vehicle_day_off"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(200))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class VehicleRepair(Base):
    """G2: «Nosoz» — from_day dan to_day gacha (None — hali nosoz); har kun grafikda avtomatik «Nosoz», biriktirib bo'lmaydi.
    Qo'yish va chiqarish izohi majburiy. to_day < from_day — o'sha kuni bekor qilingan (hech bir kunni qoplamaydi)."""
    __tablename__ = "vehicle_repairs"
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    from_day: Mapped[date] = mapped_column(Date)
    to_day: Mapped[date | None] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(1000))
    close_reason: Mapped[str | None] = mapped_column(String(1000))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (Index("ix_vehicle_repairs_vehicle", "vehicle_id", "from_day"), Index("ix_vehicle_repairs_district", "district_id", "from_day"))


class ScheduleUnlock(Base):
    """G2: 15 kundan eski kun grafigini admin GPS xodimiga ochdi."""
    __tablename__ = "schedule_unlocks"
    __table_args__ = (UniqueConstraint("district_id", "day", name="uq_schedule_unlocks"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date)
    by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ScheduleMissed(Base):
    """G2: ish kuni (GPS bo'yicha mashina chiqqan) grafigi 15 kun ichida to'ldirilmadi — bir marta xabar berilgan."""
    __tablename__ = "schedule_missed"
    __table_args__ = (UniqueConstraint("district_id", "day", name="uq_schedule_missed"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date)
    staff: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GpsRecalcJob(Base):
    """G2: «15 kunni qayta hisoblash» — GPS xodimi navbatga qo'yadi, gps-worker bajaradi (queued → running → done / error)."""
    __tablename__ = "gps_recalc_jobs"
    __table_args__ = (Index("ix_gps_recalc_jobs_status", "status", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    days: Mapped[str] = mapped_column(Text)  # JSON ["2026-12-03", ...]
    status: Mapped[str] = mapped_column(String(10), default="queued", server_default="queued")
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    result: Mapped[str | None] = mapped_column(Text)


class Waybill(Base):
    """W: yo'l varaqasi (Путевой лист, 4-c) — grafik saqlanganda (tuman, kun, mashina) uchun; raqam tumanda yil bo'yicha.
    data — chop etish uchun nusxa (JSON); o'zgarsa eskisi «annulled», yangi raqam. token — QR orqali ochiq tekshiruv."""
    __tablename__ = "waybills"
    __table_args__ = (UniqueConstraint("district_id", "year", "number", name="uq_waybills_number"),
                      UniqueConstraint("token", name="uq_waybills_token"), Index("ix_waybills_district_day", "district_id", "day"))
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date)
    year: Mapped[int] = mapped_column(Integer)
    number: Mapped[int] = mapped_column(Integer)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    data: Mapped[str] = mapped_column(Text)
    data_hash: Mapped[str] = mapped_column(String(64))
    token: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(10), default="active", server_default="active")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    annulled_at: Mapped[datetime | None] = mapped_column(DateTime)


class ScheduleChange(Base):
    """G1: saqlangan bugungi / o'tgan kun grafigi o'zgartirildi — izoh (majburiy) va avtomatik xulosa; manager, rahbar, admin ogohlantiriladi."""
    __tablename__ = "schedule_changes"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(1000))
    summary: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_schedule_changes_district_day", "district_id", "day"),)


class RoleJournal(Base):
    """R2: rol rahbari amallari jurnali (xodim yaratish / bloklash / tahrir / parol / huquqlar; keyin — funksiya yopish, sozlamalar)."""
    __tablename__ = "role_journal"
    id: Mapped[int] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    kind: Mapped[str] = mapped_column(String(40))
    target_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    text: Mapped[str] = mapped_column(String(1000))
    params: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_role_journal_role_id", "role", "id"),)


class RoleClosure(Base):
    """R2b: rol rahbari yopgan funksiya (`app/core/functions.py`). district_id bo'sh — butun rolda; aks holda o'sha tumanda."""
    __tablename__ = "role_closures"
    id: Mapped[int] = mapped_column(primary_key=True)
    role: Mapped[str] = mapped_column(String(20))
    fn: Mapped[str] = mapped_column(String(40))
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"))
    reason: Mapped[str] = mapped_column(String(500))
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_role_closures_role_fn", "role", "fn"),)


class VehiclePosition(Base):
    """Mashinaning oxirgi joylashuvi: tashqi GPS-monitoring tizimi (API kalit bilan) yoki haydovchi plansheti yuboradi."""
    __tablename__ = "vehicle_positions"
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    lat: Mapped[float] = mapped_column(Double)
    lng: Mapped[float] = mapped_column(Double)
    at: Mapped[datetime] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(20), default="monitoring")
    speed: Mapped[float | None] = mapped_column(Float)    # km/soat (GPS)
    course: Mapped[int | None] = mapped_column(Integer)   # yo'nalish, gradus (0 — shimol)


class VehicleTrack(Base):
    """Mashina izi (GPS PR-C): gps-worker har daqiqada oxirgi xabarni yozadi (takror xabar yozilmaydi). 6 oydan eskisi o'chiriladi."""
    __tablename__ = "vehicle_tracks"
    __table_args__ = (Index("ix_vehicle_tracks_vehicle_at", "vehicle_id", "at"),)
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime, index=True)
    lat: Mapped[float] = mapped_column(Double)
    lng: Mapped[float] = mapped_column(Double)
    speed: Mapped[float | None] = mapped_column(Float)
    course: Mapped[int | None] = mapped_column(Integer)


# --- GPS dispatch (docs/plans/gps-dispatch.md): tashqi GPS tizimidan geozonalar, mahallalar, mashina bog'lanishi ---
class GpsSource(TimestampMixin, Base):
    """Tashqi GPS akkaunti (Wialon Local: smartgps / wialon). PR-B: token admin «Ulash» orqali olinadi (faqat o'qish, 0x300),
    bazada GPS_ENC_KEY bilan shifrlangan. SmartGPS'ga faqat gps-worker chiqadi (API emas)."""
    __tablename__ = "gps_sources"
    __table_args__ = (UniqueConstraint("server", "account", name="uq_gps_sources_server_account"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    system: Mapped[str] = mapped_column(String(20))  # "smartgps" | "wialon"
    server: Mapped[str] = mapped_column(String(120))  # GPS server host'i (Wialon Local)
    account: Mapped[str] = mapped_column(String(100))  # SmartGPS login nomi — token egasi shu bo'lishi tekshiriladi
    token_env: Mapped[str | None] = mapped_column(String(64))  # eskirgan (PR-A), ishlatilmaydi
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"))
    token_enc: Mapped[str | None] = mapped_column(Text)  # Fernet (GPS_ENC_KEY)
    # none | pending (saqlandi, worker tekshiradi) | ok | invalid
    token_status: Mapped[str] = mapped_column(String(10), default="none", server_default="none")
    token_user: Mapped[str | None] = mapped_column(String(100))
    token_set_at: Mapped[datetime | None] = mapped_column(DateTime)
    unit_group: Mapped[str | None] = mapped_column(String(150))  # tuman mashinalari guruhi (SmartGPS obyekt guruhi)
    settings: Mapped[str | None] = mapped_column(Text)  # JSON: hisobot shablonlari va h.k. (keyingi bosqichlar)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    sync_requested_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(500))
    # Zaxira token (0028): asosiysi o'lsa worker o'zi zaxiraga o'tadi. Boshqa akkauntdan bo'lishi mumkin (bo'sh — asosiy akkaunt).
    backup_account: Mapped[str | None] = mapped_column(String(100))
    backup_token_enc: Mapped[str | None] = mapped_column(Text)
    backup_token_status: Mapped[str] = mapped_column(String(10), default="none", server_default="none")
    backup_token_user: Mapped[str | None] = mapped_column(String(100))
    backup_token_set_at: Mapped[datetime | None] = mapped_column(DateTime)
    active_slot: Mapped[str] = mapped_column(String(10), default="main", server_default="main")  # main | backup
    token_checked_at: Mapped[datetime | None] = mapped_column(DateTime)  # oxirgi har soatlik tekshiruv
    # ok | degraded (bitta token o'lik, ikkinchisi ishlayapti) | down (ishlaydigan token yo'q) — ogohlantirish faqat o'zgarganda
    alert_state: Mapped[str] = mapped_column(String(10), default="ok", server_default="ok")
    # Yozish tokeni (0071, 2026-12-21): faqat shartnoma geozonalari, korxona turi bo'yicha mavjud guruhga (app/gps/writer.py, gps-worker).
    # O'qish tokenlaridan alohida; resurs — admin tanlaydi (write_resource_id). Ro'yxat va sinov natijasi — settings JSON'da.
    write_token_enc: Mapped[str | None] = mapped_column(Text)
    write_token_status: Mapped[str] = mapped_column(String(10), default="none", server_default="none")
    write_token_user: Mapped[str | None] = mapped_column(String(100))
    write_token_set_at: Mapped[datetime | None] = mapped_column(DateTime)
    write_resource_id: Mapped[int | None] = mapped_column(Integer)
    write_resource_name: Mapped[str | None] = mapped_column(String(150))


class CustomerZone(TimestampMixin, Base):
    """Shartnoma (korxona) geozonasi SmartGPS'da (0071): tuman ulanishining korxona turi guruhiga gps-worker yozadi.
    API faqat navbatga qo'yadi (state=pending, op=create|update|delete), worker bajaradi. Holat: pending | ok | error (5 urinishdan
    keyin) | drift (SmartGPS'da qo'lda o'zgargan / o'chirilgan — CRM o'zgarmaydi) | deleted. payload — yuboriladigan geozona (JSON),
    payload_hash / remote_hash — solishtirish uchun."""
    __tablename__ = "customer_zones"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), unique=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    source_id: Mapped[int | None] = mapped_column(ForeignKey("gps_sources.id"))
    ext_resource_id: Mapped[int | None] = mapped_column(Integer)
    ext_zone_id: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    payload: Mapped[str] = mapped_column(Text)
    payload_hash: Mapped[str] = mapped_column(String(64))
    remote_hash: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(10), default="pending", server_default="pending", index=True)
    op: Mapped[str] = mapped_column(String(10), default="create", server_default="create")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(500))
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[datetime | None] = mapped_column(DateTime)
    written_at: Mapped[datetime | None] = mapped_column(DateTime)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime)
    delete_note: Mapped[str | None] = mapped_column(String(500))
    # 0072: SmartGPS'dagi mavjud (CRM yaratmagan) geozonaga bog'langan — nomi / guruhi / ko'rinishiga tegilmaydi, faqat shakli
    # yangilanadi; bog'lanish uzilsa SmartGPS'dan o'chirilmaydi
    linked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class GeozoneGroup(Base):
    """SmartGPS/Wialon geozona guruhi (resurs ichida): nomi va tarkibi (tashqi geozona id'lari). МСП/konteyner guruhlarini
    tekshirish uchun. Yo'qolsa — is_active=False."""
    __tablename__ = "geozone_groups"
    __table_args__ = (UniqueConstraint("source_id", "ext_resource_id", "ext_id", name="uq_geozone_groups_ext"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id"), index=True)
    ext_resource_id: Mapped[int] = mapped_column(Integer)
    ext_id: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(200))
    zone_ids: Mapped[str] = mapped_column(Text)  # JSON [ext_id, ...] (shu resurs ichida)
    hash: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class GpsSyncLog(Base):
    """gps-worker sinxronlash jurnali: har ishga tushish — natija sonlari yoki xato."""
    __tablename__ = "gps_sync_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id", ondelete="CASCADE"), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    ok: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    stats: Mapped[str | None] = mapped_column(Text)  # JSON
    error: Mapped[str | None] = mapped_column(String(500))


class Mahalla(TimestampMixin, Base):
    """Mahalla (МФЙ): tuman ichida name_key (mfy_key) bo'yicha yagona. Importda yo'qolsa — o'chirilmaydi, is_active=False."""
    __tablename__ = "mahallas"
    __table_args__ = (UniqueConstraint("district_id", "name_key", name="uq_mahallas_district_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    name_key: Mapped[str] = mapped_column(String(150))
    source_id: Mapped[int | None] = mapped_column(ForeignKey("gps_sources.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())


class Geozone(Base):
    """Tashqi geozona nusxasi: chiziq (tayoqcha, width_m — kenglik), poligon (mahalla chegarasi) yoki doira.
    coords — GeoJSON tartibida [lng, lat]; hash — o'zgarishni aniqlash uchun (qayta import/sinxronlash)."""
    __tablename__ = "geozones"
    __table_args__ = (UniqueConstraint("source_id", "ext_resource_id", "ext_id", name="uq_geozones_ext"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id"), index=True)
    ext_resource_id: Mapped[int] = mapped_column(Integer)
    ext_id: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(10))  # line | polygon | circle
    name: Mapped[str | None] = mapped_column(String(200))
    width_m: Mapped[float | None] = mapped_column(Float)
    radius_m: Mapped[float | None] = mapped_column(Float)
    coords: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    min_lat: Mapped[float] = mapped_column(Double)
    max_lat: Mapped[float] = mapped_column(Double)
    min_lng: Mapped[float] = mapped_column(Double)
    max_lng: Mapped[float] = mapped_column(Double)
    color: Mapped[str | None] = mapped_column(String(9))
    hash: Mapped[str] = mapped_column(String(64))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    # SmartGPS'da yo'qolgan, lekin ommaviy o'chirish himoyasi bilan admin tasdig'igacha faol qoldirilgan (services/gps/zones_gone.py)
    gone_at: Mapped[datetime | None] = mapped_column(DateTime)
    # G1b-3: CRM'da yaratilgan (new, ext_resource_id=0, manfiy ext_id) | o'zgartirilgan (edited) | o'chirilgan (deleted) — SmartGPS sinxroni
    # shaklini / holatini qaytarmaydi; synced — SmartGPS'ga yozilgan (G1b-4), qo'lda o'zgarsa — farq (drift). ext_hash — CRM o'zgartirgan
    # paytdagi SmartGPS holati. crm_type — CRM'da yaratilganda tanlangan tur (msp | kon | poligon | other; stick — mahalla tayoqchasi;
    # area — respublika / viloyat / tuman chegarasi, SmartGPS'ga yozilmaydi): SmartGPS guruhi.
    crm_state: Mapped[str | None] = mapped_column(String(10))
    ext_hash: Mapped[str | None] = mapped_column(String(64))
    crm_type: Mapped[str | None] = mapped_column(String(10))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MahallaGeozone(Base):
    """Mahalla ↔ geozona: role="stick" (tayoqcha) yoki "boundary" (chegara). Bitta tayoqcha bir nechta mahallada bo'lishi mumkin.
    Geozona SmartGPS'da yo'qolsa bog'lanish o'chirilmaydi (geozona faolsiz — hisoblarda qatnashmaydi; qaytsa bog'lanish tiklanadi)."""
    __tablename__ = "mahalla_geozones"
    mahalla_id: Mapped[int] = mapped_column(ForeignKey("mahallas.id", ondelete="CASCADE"), primary_key=True)
    geozone_id: Mapped[int] = mapped_column(ForeignKey("geozones.id", ondelete="CASCADE"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(10), primary_key=True)


class GeozoneFolder(Base):
    """Geozonalar guruh daraxti (G1a, 2026-12-22) — faqat CRM'da, chuqurlik cheklanmagan: Respublika › Viloyat › Tuman › … .
    level: republic | region | district — avtomatik (services/gps/zone_tree.ensure), boshqaruvi faqat GPS rol rahbari / admin;
    group — oddiy guruh. auto=True — SmartGPS geozona guruhi (geozone_group_id) papkasi: nomi va tarkibi har sinxronda SmartGPS'dan.
    district_id — tuman papkasi va uning ichidagi hamma guruhlarda (doira tekshiruvi); region_id — viloyat papkasida."""
    __tablename__ = "geozone_folders"
    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("geozone_folders.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    level: Mapped[str] = mapped_column(String(10), default="group", server_default="group")
    region_id: Mapped[int | None] = mapped_column(ForeignKey("regions.id"))
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    geozone_group_id: Mapped[int | None] = mapped_column(ForeignKey("geozone_groups.id"), unique=True)
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    # G1b-1: tugunning o'z chizmasi (respublika / viloyat / tuman chegarasi yoki «papkaga aylantirilgan» geozona) — bitta geozona
    # faqat bitta tugunda; mahalla_id — mahalla avto papkasi (chizma — chegara, tayoqchalar — avto tarkib, sinxrondan)
    geozone_id: Mapped[int | None] = mapped_column(ForeignKey("geozones.id", ondelete="SET NULL"), unique=True)
    mahalla_id: Mapped[int | None] = mapped_column(ForeignKey("mahallas.id", ondelete="SET NULL"), unique=True)
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class GeozoneFolderItem(Base):
    """Guruh ↔ geozona: bitta geozona bir nechta guruhda bo'lishi mumkin (SmartGPS'dagi kabi)."""
    __tablename__ = "geozone_folder_items"
    folder_id: Mapped[int] = mapped_column(ForeignKey("geozone_folders.id", ondelete="CASCADE"), primary_key=True)
    geozone_id: Mapped[int] = mapped_column(ForeignKey("geozones.id", ondelete="CASCADE"), primary_key=True, index=True)
    added_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # sinxron qo'ygan a'zolik (mahalla tayoqchalari) — qo'lda olinmaydi
    auto: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GeozoneRule(Base):
    """Geozona huquqi (G1b-2, services/gps/zone_rules.py): papka YOKI geozona × xodim (NULL — barcha dispetcherlar) × amal.
    action: view | create | edit | delete | auto (tasdiqsiz); scope: both | self | inside (geozonada — self).
    rule_key — «f12:all:view» / «g7:5:edit»: NULL ustunlarda ham yagonalik uchun."""
    __tablename__ = "geozone_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_key: Mapped[str] = mapped_column(String(60), unique=True)
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("geozone_folders.id", ondelete="CASCADE"), index=True)
    geozone_id: Mapped[int | None] = mapped_column(ForeignKey("geozones.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    action: Mapped[str] = mapped_column(String(10))
    allow: Mapped[bool] = mapped_column(Boolean)
    scope: Mapped[str] = mapped_column(String(10), default="both", server_default="both")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class GeozoneRequest(Base):
    """Geozona o'zgarishi (G1b-3, services/gps/zone_requests.py): create | update | delete | restore («Tiklash», G1b-4). state: pending | applied | rejected |
    cancelled; via: approval (rahbar tasdig'i) | once («Bir marta») | auto («Tasdiqsiz») | head (rahbar / admin o'zi).
    *_shape — JSON {name, kind, coords, radius, width}; final_shape — faqat rahbar tuzatib tasdiqlagan bo'lsa.
    open_key — «g{id}» ochiq so'rovda, yopilganda NULL: bitta geozonaga bitta ochiq so'rov."""
    __tablename__ = "geozone_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(10), index=True)
    via: Mapped[str] = mapped_column(String(10))
    open_key: Mapped[str | None] = mapped_column(String(40), unique=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    geozone_id: Mapped[int | None] = mapped_column(ForeignKey("geozones.id", ondelete="SET NULL"), index=True)
    folder_id: Mapped[int | None] = mapped_column(ForeignKey("geozone_folders.id", ondelete="SET NULL"))
    name: Mapped[str | None] = mapped_column(String(200))
    old_shape: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    new_shape: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    final_shape: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    base_hash: Mapped[str | None] = mapped_column(String(64))
    note: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_note: Mapped[str | None] = mapped_column(String(500))


class GeozoneWrite(Base):
    """SmartGPS'ga yozish navbati (G1b-4, services/gps/zone_writes.py; yozadi app/gps/zone_writer.py): geozonaga bitta qator.
    state: pending | ok | error (5 urinishdan keyin) | drift (SmartGPS'da qo'lda o'zgargan / o'chirilgan — rahbar tanlaydi).
    remote_shape — farqda SmartGPS'dagi shakl (NULL — o'chirilgan); target_* — yozilgan / o'chirilgan paytdagi resurs va guruhlar."""
    __tablename__ = "geozone_writes"
    id: Mapped[int] = mapped_column(primary_key=True)
    geozone_id: Mapped[int] = mapped_column(ForeignKey("geozones.id", ondelete="CASCADE"), unique=True)
    op: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(10), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    next_try_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(String(500))
    target_res: Mapped[int | None] = mapped_column(Integer)
    target_groups: Mapped[str | None] = mapped_column(String(500))
    group_pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    remote_shape: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    requested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    written_at: Mapped[datetime | None] = mapped_column(DateTime)


class GeozoneGrant(Base):
    """«Bir marta» (G1b-3): rahbar bitta mahalla papkasiga chegara / tayoqchani bir marta o'zgartirish ruxsatini beradi
    (user_id NULL — tuman dispetcherlaridan istalgan biri); dispetcher saqlaganda used_at yoziladi — ruxsat yopiladi."""
    __tablename__ = "geozone_grants"
    id: Mapped[int] = mapped_column(primary_key=True)
    folder_id: Mapped[int] = mapped_column(ForeignKey("geozone_folders.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    granted_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    used_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class GpsObject(Base):
    """МСП yoki konteyner (PR-E1): tumanning SmartGPS'dagi МСП / konteyner hisobot shablonidagi geozona. Worker kunlik
    sinxronda yozadi; group_name — SmartGPS geozona guruhi (yoki shablon jadvali nomi); mahalla_id — markazi qaysi mahalla
    chegarasi ichida. Shablondan yo'qolsa — is_active=False (o'chirilmaydi, eski jadvallar saqlanadi)."""
    __tablename__ = "gps_objects"
    __table_args__ = (UniqueConstraint("district_id", "kind", "geozone_id", name="uq_gps_objects_district_kind_zone"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id"))
    kind: Mapped[str] = mapped_column(String(10))  # msp | kon
    geozone_id: Mapped[int] = mapped_column(ForeignKey("geozones.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    group_name: Mapped[str] = mapped_column(String(200))
    mahalla_id: Mapped[int | None] = mapped_column(ForeignKey("mahallas.id", ondelete="SET NULL"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class CoverageDay(Base):
    """MFY qamrovi (PR-E): tuman × kun × mahalla — worker har 5 daqiqada yozadi, ertasi 10:05 da yakunlanadi (final).
    sticks JSON: {"ok": {geozona_id: t_epoch}, "tez": {geozona_id: km/soat}, "near": {geozona_id: m}} — geozona_id CRM'dagi.
    Nazorat soati foizlari o'qishda «ok» vaqtlaridan hisoblanadi (hafta boshidan davom etuvchi)."""
    __tablename__ = "coverage_days"
    __table_args__ = (UniqueConstraint("district_id", "day", "mahalla_id", name="uq_coverage_days_district_day_mahalla"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date, index=True)
    mahalla_id: Mapped[int] = mapped_column(ForeignKey("mahallas.id", ondelete="CASCADE"), index=True)
    total: Mapped[int] = mapped_column(Integer, default=0)
    n_ok: Mapped[int] = mapped_column(Integer, default=0)
    sticks: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))
    vehicle_ids: Mapped[str] = mapped_column(String(500), default="[]")  # JSON
    has_gps: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    computed_at: Mapped[datetime] = mapped_column(DateTime)
    final: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class CoverageVehicle(Base):
    """Mashina × kun (PR-E): ish kunida hududdan tashqari vaqt, har mahallaga birinchi kirgan vaqt va ichida bo'lgan vaqt."""
    __tablename__ = "coverage_vehicles"
    __table_args__ = (UniqueConstraint("day", "vehicle_id", name="uq_coverage_vehicles_day_vehicle"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    has_gps: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    points: Mapped[int] = mapped_column(Integer, default=0)
    outside_s: Mapped[int | None] = mapped_column(Integer)
    first_in: Mapped[str] = mapped_column(Text, default="{}")  # JSON {mahalla_id: t_epoch}
    inside_s: Mapped[str] = mapped_column(Text, default="{}")  # JSON {mahalla_id: soniya}
    # PR-G: ish kunidagi holat oraliqlari [[t0, t1, "in"|"out"|"no"]] (epoch) — ogohlantirishlar va vaqt chizig'i uchun
    segments: Mapped[str | None] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), default="[]")
    computed_at: Mapped[datetime] = mapped_column(DateTime)


class GpsAlert(Base):
    """GPS ogohlantirishi (PR-G): gps-worker yozadi, hudud manageri «Ko'rdim» bosadi (izoh majburiy, 2026-12-16). Turlar: out_long (mahallalardan uzoq
    tashqarida), no_gps (signal yo'q), no_entry (nazorat vaqtigacha mahallaga kirilmagan), cov_same (nazorat soatida qamrov
    o'zgarmagan), gps_missing (grafikdagi mashina GPS tizimida topilmadi), sv_missing / sv_letters (ТЕХ СВОДКА raqami
    topilmadi / harflari mos emas — raqam bo'yicha olindi). `key` — takror yozilmasligi uchun (tur + obyekt + boshlanish); ended_at — holat tugagan vaqt (ochiq — null)."""
    __tablename__ = "gps_alerts"
    __table_args__ = (UniqueConstraint("district_id", "day", "key", name="uq_gps_alerts_district_day_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date, index=True)
    kind: Mapped[str] = mapped_column(String(20))
    key: Mapped[str] = mapped_column(String(60))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    mahalla_id: Mapped[int | None] = mapped_column(ForeignKey("mahallas.id", ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime)
    value: Mapped[float | None] = mapped_column(Float)  # out_long/no_gps — daqiqa; cov_same — foiz
    note: Mapped[str | None] = mapped_column(String(150))  # sv_missing / sv_letters — ТЕХ СВОДКА'dagi raqam (CRM'da mashina bo'lmasa ham)
    acked_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    acked_at: Mapped[datetime | None] = mapped_column(DateTime)
    ack_note: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)  # javob vaqti shundan (eski yozuv — started_at)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class GpsVisit(Base):
    """МСП / konteyner tashrifi (H3, agent msp_qamrov.py): SmartGPS tashrif shablonidan (tumanning mashinalar guruhi) —
    barcha tashriflar, kun 05:00 dan ertasi 05:00 gacha. Har hisobda kun bo'yicha qaytadan yoziladi. object_id — nom kaliti
    bo'yicha topilgan obyekt (ro'yxatda yo'q geozona — null); vehicle_id — davlat raqami bo'yicha CRM mashinasi (yo'q — null)."""
    __tablename__ = "gps_visits"
    __table_args__ = (Index("ix_gps_visits_district_day", "district_id", "day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date)
    kind: Mapped[str] = mapped_column(String(10))  # msp | kon — qaysi tashrif shablonidan
    zone_name: Mapped[str] = mapped_column(String(200))
    object_id: Mapped[int | None] = mapped_column(ForeignKey("gps_objects.id", ondelete="SET NULL"))
    unit_name: Mapped[str] = mapped_column(String(150), default="")
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    entered_at: Mapped[datetime | None] = mapped_column(DateTime)
    exited_at: Mapped[datetime | None] = mapped_column(DateTime)
    dur_s: Mapped[int] = mapped_column(Integer, default=0)


class GpsVisitDay(Base):
    """Tuman × kun tashrif hisobi holati (H3): yakuniy — kun oxiridan 1 soat o'tgach; error — oxirgi xato (bo'lsa)."""
    __tablename__ = "gps_visit_days"
    __table_args__ = (UniqueConstraint("district_id", "day", name="uq_gps_visit_days_district_day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date)
    final: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    visits: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(300))
    computed_at: Mapped[datetime] = mapped_column(DateTime)


class VehicleDay(Base):
    """Texnika kunlik hisoboti (PR-F): mashina × kun — smena (o'z ish oralig'i), SmartGPS motochas va tezlik shablonlari
    qiymatlari (report JSON: boshi, oxiri, umumiy, turish, motor, harakat, xolostoy, gaz, poligon, probeg, yoqilgi,
    toxtash_soni, toxtash_vaqt, tezlik_soni, maxv; GPS izidan: tezlik_list [[boshi, tezlik, t, lat, lng]], reyslar [[chiqqan,
    poligonga kirgan, chiqqan, poligonda s]], iz 1/0), smena chizig'i (timeline JSON [[t0, t1, "mv"|"st"]])."""
    __tablename__ = "vehicle_days"
    __table_args__ = (UniqueConstraint("day", "vehicle_id", name="uq_vehicle_days_day_vehicle"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    has_gps: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    went: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    shift_start: Mapped[datetime | None] = mapped_column(DateTime)
    shift_end: Mapped[datetime | None] = mapped_column(DateTime)
    shift_open: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    report: Mapped[str] = mapped_column(Text, default="{}")
    timeline: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"), default="[]")
    error: Mapped[str | None] = mapped_column(String(300))
    computed_at: Mapped[datetime] = mapped_column(DateTime)
    final: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


class VehicleDayTrack(Base):
    """Mashinaning bir kunlik aniq izi (smena ichidagi SmartGPS xabarlari) — zlib + JSON farqlar (app/gps/texnika.pack_track).
    Jonli iz (vehicle_tracks, daqiqada bitta nuqta) kabi 6 oy saqlanadi; jami ko'rsatkichlar vehicle_days'da qoladi."""
    __tablename__ = "vehicle_day_tracks"
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    n: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))


class GpsReport(Base):
    """Hisobotlar (G3): SmartGPS shablonini bajarish so'rovi — API navbatga qo'yadi, gps-worker bajaradi (app/gps/reports.py), 30 kun.
    target: {"vehicles": [id]} | {"group": SmartGPS obyektlar guruhi id}; status: queued | running | done | error; data — zlib JSON."""
    __tablename__ = "gps_reports"
    __table_args__ = (Index("ix_gps_reports_status", "status", "id"), Index("ix_gps_reports_district", "district_id", "id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    template: Mapped[str] = mapped_column(String(200))
    target: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(200))
    t_from: Mapped[int] = mapped_column(Integer)
    t_to: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="queued", server_default="queued")
    done: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    total: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    rows: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(300))
    data: Mapped[bytes | None] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))
    requested_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class VehicleTrailDay(Base):
    """Treklar (G2, app/gps/trails.py): to'liq kunlik iz (00:00–24:00, Toshkent), siqish — texnika.pack_track; 13 oy.
    status: ok | empty (SmartGPS tarixida yo'q) | error. final — kun tugagach to'liq qayta olingan. district_id — o'sha kundagi tuman."""
    __tablename__ = "vehicle_trail_days"
    __table_args__ = (Index("ix_vehicle_trail_days_district_day", "district_id", "day"),)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True, index=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    status: Mapped[str] = mapped_column(String(10))
    n: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_ts: Mapped[int | None] = mapped_column(Integer)
    data: Mapped[bytes | None] = mapped_column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))
    final: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    tries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(300))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class VehicleIdle(Base):
    """Mashinaning oxirgi harakat kuni (turib qolgan kunlar, PR-F). GPS tarixidan bir marta topiladi (checked), keyin har kuni
    yuritiladi. manual_date — GPS tarixi bo'lmasa GPS xodimi qo'lda kiritgan to'xtagan sana (ustun)."""
    __tablename__ = "vehicle_idle"
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    last_move: Mapped[date | None] = mapped_column(Date)
    checked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    manual_date: Mapped[date | None] = mapped_column(Date)
    manual_set: Mapped[date | None] = mapped_column(Date)  # qo'lda kiritilgan kun: shu kungacha yozilgan yurishlardan ustun
    manual_place: Mapped[str | None] = mapped_column(String(200))
    manual_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))  # kim kiritgan: rahbarnikini dispetcher o'zgartirmaydi
    min_since: Mapped[date | None] = mapped_column(Date)  # tarixda yurgani topilmadi — kamida shu kundan beri turibdi
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class MahallaGroup(TimestampMixin, Base):
    """GPS xodimi tuzgan mahallalar to'plami (masalan «1-marshrut»): «+ MFY» oynasida bitta belgi bilan qo'shiladi (PR-E1)."""
    __tablename__ = "mahalla_groups"
    __table_args__ = (UniqueConstraint("district_id", "name", name="uq_mahalla_groups_district_name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    items: Mapped[list["MahallaGroupItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")

    @property
    def mahalla_ids(self) -> list[int]:
        return sorted(i.mahalla_id for i in self.items)


class MahallaGroupItem(Base):
    __tablename__ = "mahalla_group_items"
    group_id: Mapped[int] = mapped_column(ForeignKey("mahalla_groups.id", ondelete="CASCADE"), primary_key=True)
    mahalla_id: Mapped[int] = mapped_column(ForeignKey("mahallas.id", ondelete="CASCADE"), primary_key=True, index=True)


class VehicleLink(Base):
    """CRM mashinasi ↔ tashqi GPS obyekti (unit). Davlat raqami bo'yicha bog'lanadi; sinxron CRM'da yo'q mashinani yaratadi (`gps/fleet`)."""
    __tablename__ = "vehicle_links"
    __table_args__ = (UniqueConstraint("source_id", "ext_unit_id", name="uq_vehicle_links_unit"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id"))
    ext_unit_id: Mapped[int] = mapped_column(Integer)
    ext_name: Mapped[str | None] = mapped_column(String(150))
    has_gps: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())


class OrderForm(TimestampMixin, Base):
    """Buyurtma varaqasi (ko'rsatilgan xizmat bo'yicha buyurtma cheki): mashina biriktirilganda yaratiladi.
    Ochiq raqam hamma ko'radi; maxfiy tasdiq kodi faqat chop etilgan qog'ozda bo'ladi, bazada — HMAC xeshi."""
    __tablename__ = "order_forms"
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(12), unique=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), unique=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    code_hash: Mapped[str | None] = mapped_column(String(64))
    print_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    printed_at: Mapped[datetime | None] = mapped_column(DateTime)
    printed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reprint_allowed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    scan_key: Mapped[str | None] = mapped_column(String(255))
    scan_content_type: Mapped[str | None] = mapped_column(String(50))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    verified_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    volume_m3: Mapped[float | None] = mapped_column(Numeric(8, 2))
    waste_kind: Mapped[str | None] = mapped_column(String(10))  # "solid" | "liquid"
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    closed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_via: Mapped[str | None] = mapped_column(String(10))  # "form" — legal varaqa bilan, "act" — planshetdagi dalolatnoma
    # Printerdan chiqqani tasdig'i: agent (printer navbati «chop etildi») yoki qo'lda (agentsiz rejim)
    print_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    print_confirmed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    print_confirm_via: Mapped[str | None] = mapped_column(String(10))  # "agent" | "manual"
    request: Mapped["Request"] = relationship(back_populates="order_form")


class Invoice(TimestampMixin, Base):
    """Oylik schyot-faktura: har korxonaga oyiga bitta. draft → sent (yuborilgach o'zgarmaydi).
    Raqam faqat yuborishda beriladi: SF-<provider>-<yil>-<NNNNN> (InvoiceCounter); qoralamada — NULL."""
    __tablename__ = "invoices"
    __table_args__ = (UniqueConstraint("customer_id", "period", name="uq_invoices_customer_period"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str | None] = mapped_column(String(30), unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    provider_id: Mapped[int | None] = mapped_column(ForeignKey("providers.id"))
    period: Mapped[date] = mapped_column(Date, index=True)  # oyning 1-kuni
    status: Mapped[str] = mapped_column(String(10), default="draft")  # draft | sent
    total: Mapped[float] = mapped_column(Numeric(14, 2))
    vat: Mapped[float] = mapped_column(Numeric(14, 2))
    token: Mapped[str] = mapped_column(String(64), unique=True)  # SMS havolasi uchun (login talab qilmaydi)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    sent_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    sms_phone: Mapped[str | None] = mapped_column(String(30))
    sent_via: Mapped[str | None] = mapped_column(String(10))  # "sms" | "manual" (telefoni yo'q — buxgalter qo'lda topshirgan)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    customer: Mapped["Customer"] = relationship()
    lines: Mapped[list["InvoiceLine"]] = relationship(order_by="InvoiceLine.id", cascade="all, delete-orphan", lazy="selectin")


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))  # form | monthly | one_off | annex (oylik shartnomada summasiz varaqa)
    request_id: Mapped[int | None] = mapped_column(ForeignKey("requests.id"))
    day: Mapped[date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(String(255))
    qty: Mapped[float] = mapped_column(Numeric(10, 2))
    unit: Mapped[str] = mapped_column(String(10))
    price: Mapped[float] = mapped_column(Numeric(14, 2))
    amount: Mapped[float] = mapped_column(Numeric(14, 2))


class Payment(TimestampMixin, Base):
    """Korxona to'lovi (kreditor tomoni). Buxgalter qo'lda yoki bank ko'chirmasidan kiritadi; o'chirilmaydi — bekor qilinadi."""
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    paid_on: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[float] = mapped_column(Numeric(14, 2))
    doc_no: Mapped[str | None] = mapped_column(String(50))
    note: Mapped[str | None] = mapped_column(String(255))
    source: Mapped[str] = mapped_column(String(10), default="manual")  # "manual" | "import"
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime)
    cancelled_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    cancel_reason: Mapped[str | None] = mapped_column(String(255))
    customer: Mapped["Customer"] = relationship()



class NaryadCounter(Base):
    """Avtonaryad tartib raqami: har bir xizmat ko'rsatuvchi uchun har yili 1 dan."""
    __tablename__ = "naryad_counters"
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer, default=0)


class InvoiceCounter(Base):
    """Schyot-faktura tartib raqami: har bir xizmat ko'rsatuvchi uchun har yili 1 dan (yuborishda beriladi)."""
    __tablename__ = "invoice_counters"
    provider_id: Mapped[int] = mapped_column(ForeignKey("providers.id"), primary_key=True)
    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_value: Mapped[int] = mapped_column(Integer, default=0)


class Act(Base):
    """Elektron dalolatnoma — haydovchi qo'lda kiritadigan va GPS natijasi."""
    __tablename__ = "acts"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), unique=True)
    containers: Mapped[int] = mapped_column(Integer)
    volume_m3: Mapped[float] = mapped_column(Numeric(8, 2))
    note: Mapped[str] = mapped_column(Text)
    lat: Mapped[float] = mapped_column(Double)
    lng: Mapped[float] = mapped_column(Double)
    distance_m: Mapped[int | None] = mapped_column(Integer)
    radius_m: Mapped[int] = mapped_column(Integer)
    in_radius: Mapped[bool | None] = mapped_column(Boolean)  # None — koordinatasiz korxona, radius tekshirilmadi
    vehicle_plate: Mapped[str] = mapped_column(String(20))
    completed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ActFile(TimestampMixin, Base):
    __tablename__ = "act_files"
    __table_args__ = (UniqueConstraint("request_id", "kind", name="uq_act_files_request_kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    kind: Mapped[FileKind] = mapped_column(enum_col(FileKind))
    storage_key: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(50))
    size_bytes: Mapped[int] = mapped_column(Integer)
    lat: Mapped[float | None] = mapped_column(Double)
    lng: Mapped[float | None] = mapped_column(Double)
    accuracy_m: Mapped[int | None] = mapped_column(Integer)  # rasm olingan paytdagi GPS aniqligi (planshet)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))


class RequestEvent(TimestampMixin, Base):
    __tablename__ = "request_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id"), index=True)
    status: Mapped[RequestStatus] = mapped_column(enum_col(RequestStatus))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    note: Mapped[str | None] = mapped_column(String(255))


class RequestSeen(TimestampMixin, Base):
    """Xodim arizani ko'rganmi ("Yangi" belgisi har xodim uchun alohida)."""
    __tablename__ = "request_seen"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    request_id: Mapped[int] = mapped_column(ForeignKey("requests.id", ondelete="CASCADE"), primary_key=True)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text)  # 0057: JSON sozlamalar 255 belgidan uzun (MySQL'da «Data too long» → 500 edi)


class SituationEvent(TimestampMixin, Base):
    """Vaziyat paneli: admin va manager ko'rishi kerak bo'lgan hodisalar (90 kun saqlanadi)."""
    __tablename__ = "situation_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    level: Mapped[SituationLevel] = mapped_column(enum_col(SituationLevel), index=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)  # frontend shu kalit bo'yicha tarjima qiladi
    message: Mapped[str] = mapped_column(String(500))          # o'zbekcha matn (log va zaxira uchun)
    params: Mapped[str | None] = mapped_column(Text)           # JSON: tarjima uchun qiymatlar
    district_id: Mapped[int | None] = mapped_column(ForeignKey("districts.id"), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    ref_type: Mapped[str | None] = mapped_column(String(20))   # request / customer / user / district / vehicle / import
    ref_id: Mapped[int | None] = mapped_column(Integer)


class SituationRead(Base):
    """Har bir xodim qaysi hodisagacha o'qigani."""
    __tablename__ = "situation_reads"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    last_read_id: Mapped[int] = mapped_column(Integer, default=0)


class RegistryBatch(Base):
    """Korxonalar reestri yuklanishi (S1c): bitta varaq → bitta tuman. mode: merge (STIR bo'yicha qo'shish) | replace (tuman reestri
    almashtiriladi). Tarix — shu jadval; korxona qatorlari (registry_entities) doim oxirgi holatda."""
    __tablename__ = "registry_batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), index=True)
    file_name: Mapped[str] = mapped_column(String(255))
    sheet: Mapped[str] = mapped_column(String(100))
    mode: Mapped[str] = mapped_column(String(10))
    rows: Mapped[int] = mapped_column(Integer, default=0)        # sarlavhadan keyingi bo'sh bo'lmagan qatorlar
    added: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    liquidated: Mapped[int] = mapped_column(Integer, default=0)  # tugatilgan — yozilmaydi
    errors: Mapped[int] = mapped_column(Integer, default=0)      # STIR yo'q / noto'g'ri
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    removed: Mapped[int] = mapped_column(Integer, default=0)     # replace: faylda yo'q bo'lib o'chirilganlar
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    # R4: yuklama o'chirilgan (shu yuklama yozgan qatorlar bazadan olib tashlangan; tarix qoladi)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    deleted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", name="fk_registry_batches_deleted_by"))
    deleted_rows: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class RegistryEntity(Base):
    """Reestrdagi tadbirkorlik subyekti (faol yoki faoliyatsiz; tugatilganlar yozilmaydi). Haqiqiy ma'lumot — faqat prod bazasida.
    sector — 9 iqtisodiy soha (1 qishloq xo'jaligi … 9 boshqa); oked — 5 xonali kod (bo'lmasligi mumkin);
    extra — fayldagi qolgan ustunlar (JSON, sarlavha → qiymat)."""
    __tablename__ = "registry_entities"
    __table_args__ = (UniqueConstraint("district_id", "stir", name="uq_registry_district_stir"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    stir: Mapped[str] = mapped_column(String(9), index=True)
    name: Mapped[str] = mapped_column(String(500))
    oked: Mapped[str | None] = mapped_column(String(5), index=True)
    sector: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(10), default="active")  # active | idle
    okpo: Mapped[str | None] = mapped_column(String(10))
    opf: Mapped[str | None] = mapped_column(String(10))
    soato: Mapped[str | None] = mapped_column(String(12))
    address: Mapped[str | None] = mapped_column(String(500))
    phone: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(150))
    director: Mapped[str | None] = mapped_column(String(200))
    employees: Mapped[int | None] = mapped_column(Integer)
    reg_date: Mapped[date | None] = mapped_column(Date)
    idle_date: Mapped[date | None] = mapped_column(Date)
    extra: Mapped[str | None] = mapped_column(Text)
    # R2 (2026-12-12): registry — reestr faylidan; contract — reestrda yo'q, shartnoma kontragentidan (app.services.registry_sync)
    origin: Mapped[str] = mapped_column(String(10), default="registry", server_default="registry")
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("registry_batches.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class BusinessType(TimestampMixin, Base):
    """Korxona turi (Statistika › Shartnomalar qamrovi, qaror 2026-12-12): tushunarli tur (bozor, dorixona, maktab…) ↔ OKED prefikslari.
    Admin tahrirlaydi; OKED eng uzun mos prefiks bo'yicha turga tushadi, hech biriga tushmasa yoki OKED bo'sh — `is_other` («Boshqalar»)."""
    __tablename__ = "business_types"
    id: Mapped[int] = mapped_column(primary_key=True)
    name_uz: Mapped[str] = mapped_column(String(100))
    name_ru: Mapped[str | None] = mapped_column(String(100))
    name_en: Mapped[str | None] = mapped_column(String(100))
    prefixes: Mapped[str] = mapped_column(String(1000), default="")  # faqat raqamlar, vergul bilan: "4773,4781"
    sort: Mapped[int] = mapped_column(Integer, default=0)
    visible: Mapped[bool] = mapped_column(Boolean, default=True, server_default=sa_true())
    is_other: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())


__all__ = [
    "Base", "BusinessType", "Region", "Provider", "District", "User", "Vehicle", "Shift", "Customer", "CustomerContact", "ImportBatch", "Contract",
    "ContractEvent", "ContractTemplate", "DidoxAccount", "ContractTemplateVersion", "Tariff", "Request", "NaryadCounter", "Act", "ActFile", "RequestEvent", "AppSetting", "SituationEvent", "SituationRead",
    "UserDistrict", "UserPermission", "UserBackupCode", "UserLogin", "Appeal", "RequestSeen", "WorkSchedule", "WorkScheduleMahalla", "WorkScheduleObject", "WorkScheduleUnmatched", "GpsObject", "MahallaGroup", "MahallaGroupItem", "CoverageDay", "CoverageVehicle", "GpsAlert", "GpsVisit", "GpsVisitDay", "VehicleDay", "VehicleIdle", "VehicleDayOff", "VehicleRepair", "ScheduleUnlock", "ScheduleMissed", "GpsRecalcJob", "Waybill", "ScheduleChange", "RoleJournal", "RoleClosure", "VehiclePosition", "VehicleTrack", "OrderForm", "Payment", "Invoice", "InvoiceLine",
    "RegistryBatch", "RegistryEntity",
]


# --- korxona maxsus raqami: yangi korxonaga flush paytida avtomatik ---
CODE_LETTERS = "ABCDEFGHJKLMNPRSTUVWXYZ"  # O, I, Q yo'q — 0 va 1 bilan adashtirilmasin
CODE_DIGITS = "0123456789"


def random_customer_code() -> str:
    import secrets
    return "".join(secrets.choice(CODE_LETTERS) for _ in range(3)) + "".join(secrets.choice(CODE_DIGITS) for _ in range(2))


def _assign_customer_codes(session, flush_context, instances) -> None:
    from sqlalchemy import select as _select
    new = [o for o in session.new if isinstance(o, Customer) and not o.code]
    if not new:
        return
    taken: set[str] = {o.code for o in session.new if isinstance(o, Customer) and o.code}
    for cust in new:
        for _ in range(50):
            c = random_customer_code()
            if c in taken:
                continue
            with session.no_autoflush:
                if session.execute(_select(Customer.id).where(Customer.code == c)).first() is None:
                    break
        else:  # 1,2 mln variantdan 50 tasi band — amalda bo'lmaydi
            raise RuntimeError("Korxona maxsus raqamini yaratib bo'lmadi")
        cust.code = c
        taken.add(c)


from sqlalchemy import event as _event  # noqa: E402
from sqlalchemy.orm import Session as _Session  # noqa: E402

_event.listen(_Session, "before_flush", _assign_customer_codes)

from app.services import registry_sync as _registry_sync  # noqa: E402  (R2: korxona → reestr)

_event.listen(_Session, "after_flush", _registry_sync._after_flush)


class DriverProfile(TimestampMixin, Base):
    """Haydovchi kartasi (qaror 2026-12-16, services/gps/drivers.py): GPS xodimi kiritadi. Bitta haydovchi ↔ bitta texnika (ikkala
    tomondan yagona). Kartasi yo'q haydovchi (avval «Xodimlar»da ochilgan) — «hujjat yetishmaydi» bilan ishlayveradi."""
    __tablename__ = "driver_profiles"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    last_name: Mapped[str] = mapped_column(String(60))
    first_name: Mapped[str] = mapped_column(String(60))
    middle_name: Mapped[str] = mapped_column(String(60))
    license_no: Mapped[str] = mapped_column(String(20), unique=True)  # bo'sh joysiz, katta harf
    license_categories: Mapped[str] = mapped_column(String(40))  # vergul bilan: "B,C"
    license_issued_on: Mapped[date] = mapped_column(Date)
    license_expires_on: Mapped[date] = mapped_column(Date)
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"), unique=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime)
    archive_reason: Mapped[str | None] = mapped_column(String(300))


class DriverMahalla(Base):
    """Haydovchiga biriktirilgan mahalla (bitta mahalla bir nechta haydovchida bo'lishi mumkin)."""
    __tablename__ = "driver_mahallas"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    mahalla_id: Mapped[int] = mapped_column(ForeignKey("mahallas.id", ondelete="CASCADE"), primary_key=True)


class DriverFile(Base):
    """Haydovchi hujjati (PDF): license | vehicle_doc | hire_order | application. Avval yuklanadi (user_id — null), karta
    saqlanganda biriktiriladi; yangisi kelsa eskisi `replaced_at` bilan qoladi. vehicle_doc qaysi texnikaga — vehicle_id."""
    __tablename__ = "driver_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    file_key: Mapped[str] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(150))
    size: Mapped[int] = mapped_column(Integer)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime)


class DriverEvent(Base):
    """Haydovchi kartasi tarixi: yaratildi, texnika / mahalla almashdi, arxiv — kim va qachon."""
    __tablename__ = "driver_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(Text)


class VehicleFirm(Base):
    """Texnika balansida turgan MChJ (qaror 2026-12-16): GPS rol rahbari / admin kiritadi va mashinalarni biriktiradi. Tuman dispetcheri
    va managerga ko'rsatilmaydi. Haqiqiy nomlar faqat bazada."""
    __tablename__ = "vehicle_firms"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    stir: Mapped[str] = mapped_column(String(9), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class VehiclePassport(Base):
    """Texnika pasporti — tuman dispetcheri to'ldiradi (services/gps/passport.py). Holati (soz / nosoz) va GPS bor-yo'qligi bu yerda
    saqlanmaydi — tizimdan. Narx — sotib olingan narxi va sanasi (manager ko'rmaydi)."""
    __tablename__ = "vehicle_passports"
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str | None] = mapped_column(String(80))
    fuel: Mapped[str | None] = mapped_column(String(10))
    year: Mapped[int | None] = mapped_column(Integer)
    engine_no: Mapped[str | None] = mapped_column(String(40))
    chassis_no: Mapped[str | None] = mapped_column(String(40), unique=True)
    tech_no: Mapped[str | None] = mapped_column(String(20), unique=True)  # texnik pasport seriya va raqami
    camera: Mapped[bool | None] = mapped_column(Boolean)
    price: Mapped[float | None] = mapped_column(Numeric(15, 2))
    price_on: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class VehicleFile(Base):
    """Texnika fayli: tech — texnik pasport skani (PDF / rasm), photo — mashina rasmi. Yangisi kelsa eskisi `replaced_at` bilan qoladi."""
    __tablename__ = "vehicle_files"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10))
    file_key: Mapped[str] = mapped_column(String(200))
    ctype: Mapped[str] = mapped_column(String(30))
    name: Mapped[str] = mapped_column(String(150))
    size: Mapped[int] = mapped_column(Integer)
    uploaded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    replaced_at: Mapped[datetime | None] = mapped_column(DateTime)


class VehicleEvent(Base):
    """Texnika o'zgarishlari jurnali. action: passport | price (narxni ko'radiganlarga) | firm (rahbar / admin) | file."""
    __tablename__ = "vehicle_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(10))
    summary: Mapped[str] = mapped_column(Text)


class VehicleMonth(Base):
    """Mashinaning bir oylik yig'indisi (data — stats_tex.raw_sums JSON), vehicle_days'dan; gps-worker har texnika hisobida yangilaydi
    (services/gps/yearly.py). Yillik jami — oylar yig'indisi. Tuman bo'yicha (0069): boshqa tumanga ko'chirilgan oyda mashina
    ikkala tumanda o'z kunlari bilan."""
    __tablename__ = "vehicle_months"
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True)
    month: Mapped[date] = mapped_column(Date, primary_key=True, index=True)  # oyning 1-kuni
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"), primary_key=True)
    data: Mapped[str] = mapped_column(Text)
    last_day: Mapped[date] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GpsArchiveDay(Base):
    """GPS arxivi (A bosqich): bitta SmartGPS obyekti × kun — S3'dagi xom xabarlar fayli (kaliti — app/gps/archive.raw_key).
    status: ok | empty (SmartGPS tarixida yo'q) | error (qayta uriniladi). settled — kechikkan xabarlar uchun 7 kundan keyin qayta tekshirilgan."""
    __tablename__ = "gps_archive_days"
    __table_args__ = (UniqueConstraint("source_id", "ext_unit_id", "day", name="uq_gps_archive_days_unit_day"),
                      Index("ix_gps_archive_days_district_day", "district_id", "day"))
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id"))
    ext_unit_id: Mapped[int] = mapped_column(Integer)
    day: Mapped[date] = mapped_column(Date)
    district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    vehicle_id: Mapped[int | None] = mapped_column(ForeignKey("vehicles.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(10))
    messages: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    bytes: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    sha256: Mapped[str | None] = mapped_column(String(64))
    has_report: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    settled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    tries: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    error: Mapped[str | None] = mapped_column(String(300))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GpsArchiveRef(Base):
    """Ma'lumotnomalar nusxasi (S3): geozonalar, guruhlar, obyektlar (datchik sozlamalari bilan), hisobot shablonlari. Faqat o'zgargan kuni yoziladi."""
    __tablename__ = "gps_archive_refs"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("gps_sources.id"), index=True)
    day: Mapped[date] = mapped_column(Date)
    key: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    bytes: Mapped[int] = mapped_column(Integer)
    stats: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class GeozoneVersion(Base):
    """Geozona versiyasi: shu shakl [valid_from, valid_to) oralig'ida amal qilgan (UTC; valid_to bo'sh — hozirgi).
    importer.upsert_zones yozadi — SmartGPS sinxroni ham, ZIP importi ham."""
    __tablename__ = "geozone_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    geozone_id: Mapped[int] = mapped_column(ForeignKey("geozones.id", ondelete="CASCADE"), index=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime, index=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime)
    reason: Mapped[str] = mapped_column(String(10))  # base (versiyalash yoqilganda bor edi) | new | changed
    hash: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(10))
    name: Mapped[str | None] = mapped_column(String(200))
    width_m: Mapped[float | None] = mapped_column(Float)
    radius_m: Mapped[float | None] = mapped_column(Float)
    coords: Mapped[str] = mapped_column(Text().with_variant(MEDIUMTEXT(), "mysql"))


class VehicleTransfer(Base):
    """Texnikani boshqa tumanga ko'chirish (0069). origin: crm — GPS rol rahbari / admin, gps — SmartGPS'da akkauntdan akkauntga
    ko'chirilgani sinxronda aniqlangan. Shu kungacha bo'lgan kunlik ma'lumot eski tumanda qoladi (kunlik jadvallarning o'z tumani)."""
    __tablename__ = "vehicle_transfers"
    id: Mapped[int] = mapped_column(primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), index=True)
    from_district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    to_district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    day: Mapped[date] = mapped_column(Date)
    origin: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str] = mapped_column(Text)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Hashar(Base):
    """Hashar — bir kunlik yordam (0070, qaror 2026-12-19): qabul qiluvchi tuman (to) boshqa tuman (from — mashina egasi) texnikasini
    bir kunga so'raydi, egasi beradi. Berilganda work_schedule qatori qabul qiluvchi tumanda (hashar_id bilan) — MFY qamrovi u yerda;
    texnika (km, motosoat, yillik hisob) va yo'l varaqasi — egasi tumanida. status: requested / approved / rejected / expired / cancelled."""
    __tablename__ = "hashar"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"), index=True)
    from_district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    to_district_id: Mapped[int] = mapped_column(ForeignKey("districts.id"))
    status: Mapped[str] = mapped_column(String(12), default="requested")
    service: Mapped[str] = mapped_column(String(12), default="individual")
    mahalla_ids: Mapped[str] = mapped_column(Text, default="[]")
    object_ids: Mapped[str] = mapped_column(Text, default="[]")
    note: Mapped[str | None] = mapped_column(String(500))
    requested_by_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime)
    decision_note: Mapped[str | None] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
