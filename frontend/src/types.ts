export type Role = "admin" | "manager" | "operator" | "gps" | "legal" | "driver" | "accountant";
export type ShiftStatus = "opened" | "active" | "closed";
export type RequestStatus = "new" | "printing" | "assigned" | "enroute" | "onsite" | "done" | "suspect" | "failed" | "cancelled";
export type FileKind = "before" | "after" | "face" | "sign";
export type FailReason = "no_waste" | "no_recipient" | "no_access";

export interface User {
  id: number;
  username: string;
  full_name: string;
  phone: string | null;
  role: Role;
  district_id: number | null;
  language: string;
  must_change_password: boolean;
  /** Ruxsat kodlari ("customers.edit" ...); admin — hammasi */
  permissions?: string[];
  /** Ishlash doirasi (tumanlar) */
  district_ids?: number[];
  /** R1: rol rahbari — doirasi respublika, 2FA majburiy */
  is_head?: boolean;
}

export interface AdminUser extends User {
  is_active: boolean;
  /** Admin 2FA (TOTP) ulangan */
  totp_enabled?: boolean;
  locked_until: string | null;
  created_at: string;
  district_ids: number[];
  permissions: string[];
  approval_status: "approved" | "pending" | "rejected";
  created_by_id: number | null;
}

export interface Access {
  user_id: number;
  role: Role;
  permissions: string[];
  district_ids: number[];
  multi_district: boolean;
  grantable: string[];
  assignable_district_ids: number[] | null;
}

export interface DistrictRadius {
  print_manual_confirm?: boolean; id: number; name: string; gps_radius_m: number | null; effective_m: number }

export interface Region { id: number; name: string }
export interface District { id: number; name: string; region_id: number; is_active: boolean; gps_radius_m?: number | null }
export interface AdminVehicle { id: number; plate: string; model: string | null; district_id: number; is_active: boolean }
/** «Mening mashinalarim» (GET /gps/vehicles): SmartGPS «Мониторинг» ro'yxatidan sinxron kelgan mashina */
export type FleetStatus = "online" | "nosignal" | "nogps" | "unlinked" | "inactive";
export interface FleetVehicle extends AdminVehicle {
  gps_name: string | null; origin: "manual" | "gps"; no_gps: boolean; district: string; region_id: number; region: string | null; server: string | null;
  last_at: string | null; speed: number | null; in_schedule: boolean; status: FleetStatus;
  passport: number; passport_of: number; firm_id?: number | null; firm?: string | null; account?: string | null;  // firma, SmartGPS akkaunti — faqat GPS rahbari va admin
}
/** GPS arxivi (admin): S3'ga yig'ilgan SmartGPS ma'lumoti holati */
export interface ArchiveRow { source_id: number; district_id: number; district: string | null; on: boolean; from: string | null; to: string | null;
  ok: number; empty: number; error: number; messages: number; bytes: number; updated_at: string | null; last_error: string | null; oldest: string | null; depth_known: boolean;
  ref_day: string | null; ref: { units: number; imei: number; sim: number; sensors: number; hw: Record<string, number>; zones: number; templates: number } | null }
export interface ArchiveStatus { settings: { enabled: boolean; districts: number[]; days_back: number; window: string }; max_back: number; rows: ArchiveRow[];
  halted_until: string | null; halt_error: string | null }
export interface ZoneChange { id: number; geozone_id: number; name: string | null; kind: string; district: string | null; at: string; action: "new" | "changed" | "gone" }
/** «Жами» ustunlari (lib/fleet JAMI_COLS) */
export type YearValues = Record<string, number | null>;
export interface YearVehicle { id: number; plate: string; model: string | null; gps_name: string | null; is_active: boolean; district_id: number; district: string | null;
  passport: number; passport_of: number; values: YearValues; firm_id?: number | null; key?: string; moved?: boolean }
export interface FleetYearData { year: number; years: number[]; from: string; to: string; started: boolean; updated_at: string | null; items: YearVehicle[];
  districts: { id: number; name: string; region: string | null }[]; firms?: { id: number; name: string }[] }
export interface VehicleFirm { id: number; name: string; stir: string; vehicles: number }
export interface FirmList { items: VehicleFirm[]; none: number }
export type VehicleFileKind = "tech" | "photo";
export interface PassportBody { kind: string | null; fuel: string | null; year: number | null; engine_no: string | null; chassis_no: string | null;
  tech_no: string | null; camera: boolean | null; price: string | null; price_on: string | null }
export interface VehiclePassport extends Omit<PassportBody, "price"> {
  id: number; plate: string; model: string | null; gps_name: string | null; district_id: number; district: string | null; is_active: boolean; has_gps: boolean;
  broken: { from_day: string; reason: string } | null; missing: string[]; price: number | null; sees_price: boolean; firm?: { id: number; name: string; stir: string } | null;
  driver: { name: string; phone: string | null } | null;
  total: { year: number; from: string; to: string; started: boolean; values: YearValues; km_months: (number | null)[] };
  files: Partial<Record<VehicleFileKind, { id: number; name: string; ctype: string; at: string }>>; events: { at: string; by: string | null; summary: string }[];
  fuels: string[]; kinds: string[]; max_mb: number; can_transfer?: boolean;
  transfers?: { day: string; from: string | null; to: string | null; origin: "crm" | "gps"; reason: string; by: string | null; at: string }[];
}
export interface FleetList {
  items: FleetVehicle[]; total: number; page: number; page_size: number; counts: Record<"all" | FleetStatus, number>;
  regions: { id: number; name: string | null }[]; districts: { id: number; name: string; region_id: number }[]; nogps_min: number;
  firm_counts?: Record<string, number>;
  accounts?: { name: string; n: number }[];  // faqat GPS rahbari / admin: SmartGPS akkauntlari ("-" — bog'lanmagan)
  ids?: number[];  // ids=true so'ralganda — filtrdagi barcha mashinalar  // faqat GPS rahbari / admin: firma id (0 — belgilanmagan) → filtrlangan mashinalar soni
}

export interface Vehicle {
  id: number;
  plate: string;
  model: string | null;
  district_id: number;
}

export interface Shift {
  id: number;
  status: ShiftStatus;
  driver_id: number;
  district_id: number;
  vehicle: Vehicle;
  started_at: string | null;
  ended_at: string | null;
  odometer_start: number | null;
  odometer_end: number | null;
  fuel_start: string | null;
  fuel_end: string | null;
  distance_km: number | null;
  fuel_used: string | null;
}

export interface GpsDriver {
  id: number;
  full_name: string;
  phone: string | null;
  shift: Shift | null;
}

export type LocationStatus = "none" | "pending" | "confirmed";

export type CustomerKind = "legal" | "self_employed";
/** D3b: umumiy nuqta (bozor) */
export interface Site { id: number; district_id: number; kind: string; name: string; lat: number | null; lng: number | null; geofence: Geofence | null;
  /** T1c: pending — GPS joylashuvini tarkibi bilan hali tasdiqlamagan; owner — bozor boshqaruvi va shartnomasi */
  status: "pending" | "confirmed"; customer_id: number | null; confirmed_at: string | null;
  owner: { id: number; name: string; contract: SiteContract | null } | null;
  created_at: string; customers: number; active_contracts: number; month_m3: number }
export interface SiteContract { id: number; number: string; status: ContractStatus; active: boolean }
/** Bozor kartasi: biriktirish uchun tumandagi korxona (site — hozir boshqa bozorda bo'lsa nomi) */
export interface SiteCandidate { id: number; name: string; code: string | null; stir: string | null; site: string | null }
export interface SiteDetail extends Site {
  customers_list: { id: number; name: string; brand: string | null; code: string | null; stir: string | null; lat: number | null; lng: number | null;
    location_status: LocationStatus; location_source: string | null; contract: SiteContract | null }[] }
/** D2c: bino rasmi (JPEG, serverda o'tkazilgan) */
export interface CustomerPhoto { id: number; width: number; height: number; size: number; created_at: string }
export interface Customer {
  id: number;
  fixed_no: string;
  /** Korxona maxsus raqami (3 harf + 2 raqam, masalan KTR47) — STIR o'rniga */
  code: string | null;
  stir: string | null;
  /** D2b: yuridik shaxs yoki o'zini o'zi band qilgan (JSHSHIR bilan) */
  kind?: CustomerKind;
  pinfl?: string | null;
  parent_id?: number | null;
  site_id?: number | null;
  name: string;
  brand?: string | null;
  director: string | null;
  phone: string | null;
  address: string | null;
  district_id: number;
  lat: number | null;
  lng: number | null;
  location_status: LocationStatus;
  /** "stir" | "contract" — bo'lsa haydovchi biriktirilmaydi */
  missing_fields: string[];
  /** oxirgi 30 kunda imzolangan shartnoma — GPS kartasida «Yangi shartnoma» */
  new_contract?: boolean;
}

export interface CustomerListItem extends Customer {
  activity_type: string | null;
  source: "excel" | "manual" | string;
  contacts_count: number;
}

export interface Contact { id: number; name: string | null; phone: string }

export type ContractType = "per_trip" | "by_volume" | "monthly" | "one_off";

export interface ContractFull {
  id: number;
  number: string;
  signed_on: string | null;
  type: ContractType;
  price: string | null;
  valid_from: string;
  valid_to: string;
  is_active: boolean;
  status?: ContractStatus;
  platform_id?: string | null;
  display_number?: string | null;
  annual_volume?: string | null;
}

export interface CustomerBranch { id: number; name: string; code: string | null; district_id: number; address: string | null;
  charged: number; paid: number; balance: number }
export interface CustomerDetail extends CustomerListItem {
  /** D3a: filial kartasida — bosh tashkilot; bosh tashkilot kartasida — filiallar */
  head?: { id: number; name: string; code: string | null; stir: string | null; pinfl: string | null; district_id: number } | null;
  branches?: CustomerBranch[];
  legal_address?: string | null; bank?: string | null; mfo?: string | null; account?: string | null; oked?: string | null; cadastre?: string | null;
  contacts: Contact[];
  contracts: ContractFull[];
  created_at: string;
}

export interface ImportResult {
  sheet: string;
  file_kind: string;
  rows_total: number;
  rows_ok: number;
  rows_skipped: number;
  septic_rows: number;
  customers_new: number;
  customers_existing: number;
  contacts_added: number;
  by_district: Record<string, number>;
  errors: { row: number; message: string }[];
  batch_id: number | null;
  dry_run: boolean;
}

export interface ImportBatch {
  id: number;
  file_name: string;
  uploaded_by_id: number;
  rows_total: number;
  customers_created: number;
  customers_merged: number;
  rows_skipped: number;
  created_at: string;
}

export interface Contract {
  id: number;
  number: string;
  signed_on: string | null;
  type: string;
}

export interface DriverTask {
  id: number;
  number: string | null;
  status: RequestStatus;
  waste_type: string;
  volume_estimate: string | null;
  preferred_time: string | null;
  note: string | null;
  naryad_no: string | null;
  district_id: number;
  driver_id: number | null;
  created_at: string;
  assigned_at: string | null;
  customer: Customer;
  contract: Contract | null;
  files: FileKind[];
  source?: RequestSource;
  due_at?: string | null;
  overdue?: boolean;
  is_repeat?: boolean;
  seen?: boolean | null;
  stage?: Stage;
  vehicle?: Vehicle | null;
  driver_name?: string | null;
  finished_at?: string | null;
  order_form?: OrderFormBrief | null;
}

/** Uch bosqich: qizil — mashina biriktirilmagan, sariq — chiqindi olinishi kutilmoqda, yashil — bajarilgan */
export type Stage = "red" | "black" | "yellow" | "green" | "cancelled";
export interface OrderFormBrief {
  id: number;
  number: string;
  print_confirmed?: boolean;
  print_confirm_via?: string | null;
  printed: boolean;
  print_count: number;
  printed_at: string | null;
  reprint_allowed: boolean;
  locked: boolean;
  attempts_left: number;
  has_scan: boolean;
  verified: boolean;
  closed_at: string | null;
  closed_via: "form" | "act" | null;
  volume_m3: number | null;
  waste_kind: "solid" | "liquid" | null;
}
/** Varaqaning qog'oz ko'rinishi (maxfiy kodsiz) */
export interface OrderPaper {
  form: OrderFormBrief;
  request_number: string | null;
  provider: string;
  customer: { name: string; code: string | null; address: string | null };
  vehicle: { plate: string; model: string | null } | null;
  driver_name: string | null;
  assigned_at: string | null;
  waste_type: string;
  /** printerdan chiqqani hali tasdiqlanmagan (karta qizil) */
  awaiting_print?: boolean;
  /** qayta biriktirilgan — yangi mashina bilan qayta chop etish kerak */
  needs_reprint?: boolean;
  /** tumanda agentsiz rejim: GPS «Varaqa chiqdi»ni o'zi bosadi */
  manual_confirm?: boolean;
}
export type Service = "legal" | "individual";
export interface ScheduleRow { id?: number; vehicle_id: number; plate?: string; model?: string | null; driver_id: number | null;
  driver_name?: string | null; service: Service;
  /** izoh: ro'yxatda topilmagan nomlar / erkin matn */ mahallas: string | null;
  mahalla_ids: number[]; mahalla_names?: string[];
  /** МСП / konteynerlar (PR-E1) */ object_ids: number[];
  /** ТЕХ СВОДКА: CRM'da topilmagan haydovchi ismi; maxsus topshiriq («Наряд») */ driver_text?: string | null; task?: string | null;
  /** hashar: boshqa tuman texnikasi (bir kunlik yordam) — shu qator hashar oynasida o'zgaradi */ hashar_id?: number | null }
/** ТЕХ СВОДКА qatori, mashinasi CRM'da topilmagan — saqlangan, bog'lanmagan */
export interface UnlinkedRow { id: number; raw_plate: string; not_found: true; service: Service; task: string | null; driver_id: number | null;
  driver_name: string | null; driver_text: string | null; mahalla_ids: number[]; mahalla_names: string[]; mahallas: string | null }
export type GpsObjectKind = "msp" | "kon";
export interface GpsObjectItem { id: number; kind: GpsObjectKind; name: string; group: string; mahalla_id: number | null }
export interface MahallaGroup { id: number; name: string; mahalla_ids: number[] }
export interface ScheduleDay { day: string; district_id: number; rows: ScheduleRow[]; unlinked?: UnlinkedRow[]; mahallas: { id: number; name: string }[];
  mahalla_groups: MahallaGroup[]; objects: GpsObjectItem[];
  vehicles: { id: number; plate: string; model: string | null }[]; drivers: { id: number; full_name: string; phone: string | null }[];
  /** W3a Grafik: tahrir — faqat GPS xodimi; «Chiqmaydi» (sabab bilan) */
  can_edit?: boolean; closed_reason?: string | null; off?: DayOff[];
  /** Haydovchilarning doimiy biriktirishi: mashina id → haydovchi va mahallalar (bo'sh kunga tayyor qo'yiladi) */
  defaults?: Record<string, { driver_id: number; mahalla_ids: number[] }>;
  /** G1: bugungi / o'tgan kun saqlangan — o'zgarish izoh bilan; shu kun o'zgarishlari tarixi */
  locked?: boolean; changes?: ScheduleChangeItem[];
  /** G2: «Nosoz» (davom etadi), 15 kundan eski kun — faqat ko'rish (admin ochadi) */
  repairs?: RepairItem[]; too_old?: boolean; window_days?: number; can_unlock?: boolean;
  /** Hashar: shu kuni boshqa tumanga berilgan o'z texnikasi; boshqa tuman texnikasi → egasi tumani nomi */
  lent?: { vehicle_id: number; hashar_id: number; to: string; to_district_id: number }[]; hashar_from?: Record<string, string> }
export type HasharStatus = "requested" | "approved" | "rejected" | "expired" | "cancelled";
export interface HasharItem { id: number; day: string; status: HasharStatus; vehicle_id: number; plate: string; from_district_id: number; from: string;
  to_district_id: number; to: string; service: Service; mahalla_ids: number[]; mahallas: string[]; object_ids: number[]; objects: string[];
  note: string | null; requested_by: string | null; decided_by: string | null; decided_at: string | null; decision_note: string | null; created_at: string }
export interface HasharList { incoming: HasharItem[]; outgoing: HasharItem[]; pending: number; can_head: boolean }
export interface HasharOptions { day: string; to_district_id: number; districts: { id: number; name: string }[];
  vehicles: { id: number; plate: string; model: string | null; gps_name: string | null; district_id: number; repair: boolean;
    hashar: HasharStatus | null; planned: boolean }[];
  mahallas: { id: number; name: string }[]; objects: { id: number; kind: GpsObjectKind; name: string }[] }
/** W: yo'l varaqasi (Путевой лист 4-c) */
export interface Waybill { id: number; number: number; day: string; vehicle_id: number; status: "active" | "annulled"; url: string; qr: string;
  provider: string; region: string; district: string; poligon: string[]; plate: string; model: string; driver: string;
  service: Service; task: string; note: string; mahallas: string[]; msp: string[]; kon: string[]; cargo: string }
export interface WaybillCheck { number: number; year: number; day: string; plate: string | null; district: string | null; region: string | null;
  status: "active" | "annulled"; annulled_at: string | null }
export interface RepairItem { vehicle_id: number; from_day: string; reason: string }
export interface RecalcState { candidates: string[]; window_days: number;
  job: { id: number; status: "queued" | "running" | "done" | "error"; days: string[]; created_at: string; finished_at: string | null;
    result: { days: number; errors: number } | null } | null }
export interface ScheduleChangeItem { at: string; by: string; reason: string; summary: string }
export interface DayOff { vehicle_id: number; reason: string }
export interface ScheduleWeekDay { day: string; rows: number; off: number; pct: number | null; today: boolean;
  repair?: number; old?: boolean; missed?: boolean }
export interface VehicleOption { vehicle_id: number; plate: string; model: string | null; service: Service | null; driver_id: number | null;
  driver_name: string | null; distance_m: number | null; position_at: string | null; position_source: string | null; available: boolean }

export type RequestSource = "phone" | "telegram" | "excel" | "walk_in";
export type WasteType = "household" | "construction" | "bulky" | "green" | "septic";

export interface RequestItem extends Omit<DriverTask, "files"> {
  caller_name: string | null;
  caller_phone: string | null;
  repeat_of_id: number | null;
  created_by_id: number | null;
  finished_at: string | null;
  cancel_reason: string | null;
}

export interface RequestDetail extends RequestItem {
  driver_name: string | null;
  created_by_name: string | null;
  events: { status: RequestStatus; note: string | null; actor_name: string | null; created_at: string }[];
}

/** STIR bo'yicha qidiruv natijasi (shartnoma ustasining birinchi qadami). */
export interface StirLookup {
  customer: { id: number; name: string; district_id: number; code: string; kind?: CustomerKind } | null;
  /** D3a: bosh tashkilot filiallari; in_scope=false — bosh tashkilot boshqa tumanda (faqat filial ochish mumkin) */
  branches?: { id: number; name: string; district_id: number; code: string; mine: boolean; has_contract?: boolean }[]; in_scope?: boolean;
  active_contract: { id: number; number: string; valid_from: string; valid_to: string } | null;
  last_contract: { id: number; number: string; valid_from: string; valid_to: string } | null;
}

export interface Appeal {
  id: number;
  number: string | null;
  status: "new" | "accepted" | "rejected";
  district_id: number;
  org_name: string;
  stir: string | null;
  address: string | null;
  activity_type: string | null;
  caller_name: string | null;
  caller_phone: string | null;
  source: RequestSource;
  waste_type: WasteType;
  volume_estimate: string | null;
  preferred_time: string | null;
  note: string | null;
  created_by_id: number | null;
  reviewed_at: string | null;
  reject_reason: string | null;
  customer_id: number | null;
  request_id: number | null;
  contract_id?: number | null;
  created_at: string;
}

export interface StatMetrics {
  received: number; repeat: number; pending: number; overdue: number; done: number; not_done: number;
  done_share: number; not_done_share: number;
}
export interface Stats { period: string; since: string; total: StatMetrics; districts: (StatMetrics & { district_id: number; name: string })[] }

export interface CompleteResult {
  request: DriverTask;
  act: { containers: number; volume_m3: string; distance_m: number | null; radius_m: number; in_radius: boolean | null; vehicle_plate: string; completed_at: string };
}

export interface ApiErrorBody {
  error?: { code: string; message: string; details?: Record<string, unknown> };
  detail?: unknown;
}

export interface Coords {
  lat: number;
  lng: number;
  accuracy?: number;
}

export type SituationLevel = "info" | "warning" | "error" | "activity";

export interface SituationEvent {
  id: number;
  level: SituationLevel;
  kind: string;
  message: string;
  params: Record<string, unknown>;
  district_id: number | null;
  actor_id: number | null;
  actor_name?: string | null;
  ref_type: string | null;
  ref_id: number | null;
  created_at: string;
  resolved?: boolean;
}


export interface CompanyRow { customer_id: number; name: string; code: string | null; district_id: number; debit: number; credit: number;
  balance: number; volume_m3: number; green_count: number }
export interface CompanyPeriod { from: string; to: string; opening: number; charged: number; paid: number; closing: number; debit: number; credit: number }
export interface CompanyCompare { customer: { id: number; name: string; code: string | null; stir: string | null }; periods: CompanyPeriod[];
  months: { month: string; charged: number; paid: number; closing: number }[]; now: CompanyRow }
export interface GreenItem { id: number; number: string | null; day: string; volume_m3: number; waste_type: string; plate: string | null;
  driver_name: string | null; closed_via: "form" | "act" | null; status: string; contract: string | null; amount: number }
export interface PaymentItem { id: number; customer_id: number; customer_name: string | null; code: string | null; paid_on: string; amount: number;
  doc_no: string | null; note: string | null; source: "manual" | "import"; created_at: string; cancelled: boolean; cancel_reason: string | null }

/** Buxgalteriya: oy ichida yashil bo'lgan buyurtma varaqasi (summa — amaldagi shartnoma bo'yicha) */
export interface MonthForm { request_id: number; number: string; day: string; customer_id: number; customer_name: string; code: string | null;
  district_id: number; form_number: string | null; volume_m3: number; waste_kind: string | null; plate: string | null; closed_via: string | null;
  contract: string | null; contract_type: ContractType | null; price: number | null; amount: number; pending?: boolean;
  price_source?: "tariff" | "contract" | null }
export interface MonthFormCustomer { customer_id: number; name: string; code: string | null; district_id: number; forms: number; total: number;
  pending?: number; usage?: { contract: string; annual: number; used: number; pct: number; level: "ok" | "warn" | "over" } | null }
/** Schyot-faktura: raqam (SF-BTE-2026-00001) faqat yuborishda beriladi — qoralamada null */
export interface InvoiceItem { id: number; number: string | null; customer_id: number; customer_name: string | null; code: string | null; district_id: number | null;
  period: string; status: "draft" | "sent"; total: number; vat: number; sent_at: string | null; sms_phone: string | null;
  sent_via: "sms" | "manual" | null; has_phone: boolean; lines_count: number; forms_count: number }
/** Bank ko'chirmasi qatori: dup — "duplicate" (aniq takror, yozilmaydi) / "possible" (hujjat №siz, belgilansa yoziladi) */
export interface PaymentImportRow { line: number; name: string; code: string; paid_on: string; amount: number; doc_no: string | null;
  dup: "duplicate" | "possible" | null; dup_of: number | null }
/** GPS eksport importi: bo'lim — eksportdagi tuman (mfy_xarita), CRM tumaniga qo'lda bog'lanadi */
export interface GpsImportSection { tuman: string; district_id: number | null; district: string | null; suggested_district_id: number | null;
  mahallas: number; sticks: number; boundaries: number; no_boundary: string[]; missing_zones: number; units: number;
  vehicles_matched: number; vehicles_missing: string[]; units_unmatched: string[] }
export interface GpsImportReport { server: string; account: string; source_id: number | null;
  zones: { total: number; line: number; polygon: number; circle: number; new: number; changed: number; deactivated: number };
  sections: GpsImportSection[]; applied?: boolean;
  stats?: { mahallas_created: number; mahallas_updated: number; mahallas_deactivated: number; links_changed: number; vehicles_linked: number } }
export interface GpsImportSummary {
  districts: { district_id: number; district: string | null; mahallas: number; sticks: number; boundaries: number; vehicles_linked: number }[];
  sources: { id: number; system: string; server: string; account: string; zones: number; updated_at: string | null }[] }
export type GpsTokenStatus = "none" | "pending" | "ok" | "invalid";
export interface GpsSyncStats { resources: number; zones: number; zones_new: number; zones_changed: number; zones_deactivated: number;
  groups: number; groups_new: number; groups_changed: number; groups_deactivated: number; units: number; vehicles_linked: number;
  vehicles_created?: number; vehicles_deactivated?: number; vehicles_renamed?: number; vehicles_moved?: number; mahallas?: number; mahallas_created?: number; mahallas_no_sticks?: number; mahallas_no_boundary?: number;
  unit_group_found: boolean; msp_total?: number; msp_groups?: number; kon_total?: number; kon_groups?: number;
  templates_missing?: string[]; zones_held?: number }
export interface GpsSourceRow { id: number; system: "smartgps" | "wialon"; server: string; account: string; district_id: number | null;
  district: string | null; unit_group: string | null; is_active: boolean; token_status: GpsTokenStatus; token_user: string | null;
  token_set_at: string | null; sync_requested: boolean; last_sync_at: string | null; last_error: string | null; zones: number; groups: number;
  vehicles_linked: number; last_stats: GpsSyncStats | null;
  /** PR-E1: tuman hisobot shablonlari va SmartGPS'dagi shablonlar ro'yxati; faol МСП / konteynerlar soni */
  templates: Partial<Record<"mahalla" | "msp" | "msp_tashrif" | "kon" | "kon_tashrif" | "texnika" | "tezlik", string>>; seen_templates: string[]; report_templates?: string[]; poligon?: number[]; objects: { msp: number; kon: number };
  backup_account: string | null; backup_token_status: GpsTokenStatus; backup_token_user: string | null; backup_token_set_at: string | null;
  active_slot: GpsSlot; token_checked_at: string | null; alert_state: string;
  /** 2026-12-21: yozish tokeni (faqat shartnoma geozonalari korxona turi bo'yicha mavjud guruhga) */
  write: GpsWriteInfo;
  /** G1a (2026-12-22): ommaviy o'chirish himoyasi — SmartGPS'da yo'qolgan, admin tasdig'igacha CRM'da faol geozonalar */
  zones_gone: { state: "pending" | "kept"; n: number; at: string | null; by: string | null } | null }
export type GpsSlot = "main" | "backup";
export interface GpsWriteInfo { status: GpsTokenStatus; user: string | null; set_at: string | null; resource_id: number | null; resource_name: string | null;
  resources: { id: number; name: string }[]; error: string | null; test: { at: string; ok: boolean; error: string | null } | null;
  test_requested: boolean; groups: { id: number; name: string; count: number }[]; groups_at: string | null; groups_requested: boolean;
  type_groups: Record<string, number>; default_group_id: number | null; zone_groups: Partial<Record<GzType, number>> }
/** Joylashuv → SmartGPS: shartnoma geozonasi holati */
export type CrmZoneState = "pending" | "ok" | "error" | "drift" | "deleted";
export interface CrmZoneItem { id: number; customer_id: number; customer: string; code: string | null; contract: string | null; district_id: number;
  district: string | null; name: string; state: CrmZoneState; op: "create" | "update" | "delete"; attempts: number; error: string | null;
  written_at: string | null; requested_at: string | null; requested_by: string | null; delete_note: string | null; need_delete: boolean;
  linked?: boolean }
export interface CrmZoneUnsent { customer_id: number; customer: string; code: string | null; contract: string | null; district_id: number;
  district: string | null; confirmed_at: string | null }
export interface CrmZones { items: CrmZoneItem[]; unsent: CrmZoneUnsent[]; ready: Record<string, boolean>; can_write: boolean; delete_note_min: number }
export interface GpsSourcesOverview { worker: { seen_at: string | null; alive: boolean; enabled: boolean }; encryption_ready: boolean;
  sources: GpsSourceRow[]; btypes?: { id: number; name: string; other: boolean }[] }
export interface GpsSyncLogRow { id: number; started_at: string; finished_at: string | null; ok: boolean; stats: GpsSyncStats | null; error: string | null }
export interface PaymentImportResult { dry_run: boolean; ok: number; total: number; errors: { line: number; error: string; value: string }[];
  rows: PaymentImportRow[]; duplicates: number; possible: PaymentImportRow[] }
export interface ProviderReq { id: number; name: string; code: string; region_id: number; full_name: string | null; inn: string | null; address: string | null;
  bank: string | null; mfo: string | null; account: string | null; director: string | null; chief_accountant: string | null;
  phone?: string | null; oked?: string | null }

/** «Yangi shartnoma» jarayoni */
export type ContractStatus = "draft" | "review" | "ready" | "sent" | "signed" | "returned" | "approved";
export interface Requisites { name: string; brand?: string | null; kind?: CustomerKind; site_id?: number | null; pinfl?: string | null; stir: string | null; director: string | null; phone: string | null; legal_address: string | null;
  address: string | null; bank: string | null; mfo: string | null; account: string | null; oked: string | null; cadastre: string | null;
  is_rented?: boolean; lat?: number | null; lng?: number | null; geofence?: Geofence | null }

/** Obyekt chegarasi: radius (markaz — korxona nuqtasi) yoki poligon. */
export type Geofence = { type: "circle"; radius: number } | { type: "polygon"; points: [number, number][] };

/** GPS joylashuvni tasdiqlash navbati. */
export interface LocationQueueItem {
  customer: { id: number; name: string; code: string | null; stir: string | null; district_id: number; lat: number | null; lng: number | null;
    geofence: Geofence | null; cadastre: string | null; legal_address: string | null; is_rented: boolean; location_status: string;
    location_source: string | null };
  contract: { id: number; number: string; status: string } | null;
  entered_by: string | null;
  since: string | null;
  state: "pending" | "missing";
}
export interface LocationQueue { items: LocationQueueItem[]; confirmed_today: number; markets_pending: number }
/** SmartGPS'dagi mavjud geozona (2026-12-22): tanlansa — shakl CRM'ga, shartnoma o'sha geozonaga bog'lanadi. */
export interface PickZone { id: number; name: string; kind: "polygon" | "circle"; groups: string[]; distance_m: number | null; match: "exact" | "part" | null;
  suggest: boolean; color: string | null; taken: { customer: string; contract: string | null } | null; mine: boolean;
  lat: number; lng: number; geofence: Geofence }
export interface PickZones { items: PickZone[]; total: number; has_sources: boolean }
export interface AutoMatchItem { customer: LocationQueueItem["customer"]; contract: LocationQueueItem["contract"]; state: LocationQueueItem["state"];
  zone: { id: number; name: string; kind: "polygon" | "circle"; groups: string[]; match: "exact" | "part"; distance_m: number | null; color: string | null } }
export interface AutoMatch { items: AutoMatchItem[]; queue: number }
/** L: joylashuv holati — kim/qachon tasdiqlagan, GPS legal nuqtasini ko'chirgan bo'lsa izohi */
export interface LocationInfo { status: string; source: string | null; lat: number | null; lng: number | null; has_geofence: boolean;
  confirmed_by: string | null; confirmed_at: string | null; change: { comment: string | null } | null }

/** Xodimning shaxsiy bildirishnomasi. */
export interface NotificationItem { id: number; kind: string; message: string; params: Record<string, unknown> | null; actor: string | null;
  ref_type: string | null; ref_id: number | null; read: boolean; created_at: string }
export interface ContractDraft { customer_id: number; requisites: Requisites; type: ContractType; price: number | null; annual_volume: number | null;
  annual_trips: number | null; valid_from: string; valid_to: string; place: string; sign_method: "electronic" | "paper";
  existing?: { number: string; signed_on: string | null; platform?: string | null; platform_id?: string | null } | null; price_reason?: string | null }
export interface ContractCheck { ok: boolean; errors: { field: string; code: string }[];
  totals: { qty: number; unit: string; net: number; vat: number; total: number; words: string; price?: number | null; tariff?: number | null } }
export interface ContractEventItem { action: string; comment: string | null; at: string; actor: string | null }
/** D1: shartnomalar ro'yxati filtrlari. */
export interface ContractListQuery { q?: string; district_id?: number; sign?: "electronic" | "paper"; source?: "flow" | "existing" }
export interface ContractItem { id: number; number: string | null; platform: string | null; platform_id: string | null; display_number: string;
  status: ContractStatus; type: ContractType; price: number | null; annual_volume: number | null; annual_trips: number | null;
  valid_from: string; valid_to: string; signed_on: string | null; place: string | null; sign_method: "electronic" | "paper" | null;
  has_scan: boolean; return_comment: string | null; signed_at: string | null; approved_at: string | null; created_at: string;
  total: number; vat: number; is_active: boolean; used_m3?: number; usage_pct?: number;
  /** Korxona qoldig'i (to'lov korxonaga yoziladi, shartnomaga emas) — faqat accounting.view */ debit?: number; credit?: number; usage_level?: "ok" | "warn" | "over";
  customer: Requisites & { id: number; code: string | null; district_id: number; location_status?: LocationStatus;
    /** D3a: filial — bosh tashkilot id va filial nomi (name — bosh tashkilot, ya'ni kontragent) */
    parent_id?: number | null; branch_name?: string | null } | null; events?: ContractEventItem[];
  draft?: Partial<ContractDraft> & { requisites?: Requisites } | null; source?: "flow" | "manual" | "import"; awaiting_scan?: boolean; submitted_by?: string | null; tariff_price?: number | null; price_reason?: string | null;
  reviewed_at?: string | null; sent_at?: string | null; didox_state?: string | null; didox_checked_at?: string | null;
  paper_reason?: PaperReason | null; paper_note?: string | null; didox_auto?: boolean | null }
export type PaperReason = "no_eri" | "no_didox" | "gov" | "other";
export interface DidoxAccountItem { id: number; provider_id: number; provider: string | null; inn: string; status: "pending" | "ok" | "invalid" | "down";
  is_active: boolean; has_password: boolean; checked_at: string | null; last_ok_at: string | null; last_error: string | null }
export interface DidoxList { mode: "live" | "mock" | "off"; key: boolean; items: DidoxAccountItem[] }
export interface ExistingContract { customer_id: number; number: string; platform?: string | null; platform_id?: string | null; type: ContractType;
  price?: number | null; annual_volume?: number | null; signed_on: string; valid_from: string; valid_to: string; sign_method: "electronic" | "paper" }
export interface ExistingImportResult { dry_run: boolean; ok: number; total: number; created: number;
  /** 2026-12-21: «Filial nomi» to'ldirilgan qatorlar — filiallar soni va qatorlar */ branches?: number; branch_rows?: number;
  errors: { line: number; error: string; value: string; field?: string; max?: number; other_line?: number }[];
  rows: { line: number; district: string; name: string; stir: string | null; number: string; type: ContractType; valid_from: string; valid_to: string;
    existing_customer: number | null; branch?: string | null }[];
  // I: tumanlar kesimi, manzildagi boshqa tuman, «hamma qator bitta tumanda» ogohlantirishi
  by_district?: { district_id: number; district: string; count: number }[];
  warnings?: { line: number; warning: string; district: string; other: string; value: string }[]; warnings_total?: number;
  one_district_warn?: boolean }
export interface HeadCleanup { dry_run: boolean; contracts: number; customers: number; kept_customers: number;
  kept: { approved: number; other_source: number; in_process: number; linked: number };
  by_district: { district_id: number; name: string; contracts: number }[] }
export interface FixDistrictsResult { dry_run: boolean; contracts: number; customers: number; errors_total: number;
  errors: { line: number; error: string; value: string }[]; moves: { from: string; to: string; count: number }[] }
export interface TariffHist { id: number; price: number; valid_from: string; order_no: string | null; order_date: string | null; note: string | null; created_at: string; by: string | null }
export interface TariffDistrict { district_id: number; name: string; locked: boolean; own_price: number | null; price: number | null;
  upcoming: { price: number; valid_from: string } | null; can_edit: boolean; history: TariffHist[] }
export interface TariffRegion { region_id: number; name: string; locked: boolean; price: number | null; upcoming: { price: number; valid_from: string } | null;
  can_edit: boolean; history: TariffHist[]; districts: TariffDistrict[] }
export interface TariffOverview { today: string; type: ContractType; unit: string; regions: TariffRegion[] }

// --- Jonli xarita (GPS PR-C) ---
export interface LivePosition { lat: number; lng: number; at: string; speed: number | null; course: number | null; source: string }
export interface LiveVehicle {
  id: number; plate: string; model: string | null; district_id: number; has_gps: boolean; position: LivePosition | null;
  driver_name: string | null; driver_phone: string | null; service: "legal" | "individual" | null; mahallas: string | null;
}
export interface LiveData { district_ids: number[]; stale_after_s: number; vehicles: LiveVehicle[] }
/** Dispatch oynasidagi tuman tanlovi: bitta tuman yoki «Barcha tumanlarim» (faqat biriktirilganlar) */
export type GpsScope = { district_id?: number; all_districts?: boolean };
/** Geometriya [lng, lat] (GeoJSON tartibi) */
export interface MapStick { id: number; name: string | null; kind: "line" | "polygon" | "circle"; coords: [number, number][];
  width_m: number | null; radius_m: number | null; mahalla_ids: number[] }
export interface MapMahalla { id: number; name: string; district_id: number; boundary: [number, number][][]; stick_ids: number[] }
export interface MapLayers { district_ids: number[]; mahallas: MapMahalla[]; sticks: MapStick[] }
export interface VehicleTrackDay { vehicle_id: number; plate: string; day: string; points: [number, number, number | null, string][] }
// --- Treklar (G2) ---
export interface TrailVehicle { id: number; plate: string; model: string | null; district_id: number; district: string; driver: string | null; full: boolean }
/** points: [lat, lng, km/soat, epoch]. status: full — barcha xabarlar, shift — faqat smena, live — daqiqada bitta nuqta */
export interface Trail { key: string; vehicle_id: number; plate: string; model: string | null; day: string; district_id: number;
  status: "full" | "shift" | "live" | "period" | "pending" | "none" | "other"; points: [number, number, number, number][];
  trips: { t0: number; t1: number; km: number; vmax: number; idle_s: number; gap: boolean }[]; stops: { t0: number; t1: number; lat: number; lng: number }[];
  gaps: { t0: number; t1: number; a: [number, number]; b: [number, number]; km: number }[]; over: { t: number; v: number; lat: number; lng: number }[];
  km: number; moving_s: number; stopped_s: number; vmax: number }
export interface TrailData { traces: Trail[]; limit: number; max: number }
export interface TrailStatus { days_back: number; halted_until: string | null; halt_error: string | null; rows: { district_id: number; district: string; on: boolean;
  from: string | null; to: string | null; ok: number; empty: number; error: number; bytes: number;
  load: { at: string; units: number; asked: number; errors: number; seconds: number; requests: number; messages: number; error: string | null } | null }[] }
// --- Hisobotlar (G3) ---
export type OwnKind = "geo" | "trips" | "stops" | "speed";
export interface OwnRow { vid: number; day: string; t0: number; t1?: number; km?: number; z?: number | null; vmax?: number; idle?: number; v?: number; band?: number; a?: [number, number]; b?: [number, number] }
export interface OwnReportData { kind: OwnKind; rows: OwnRow[]; truncated: boolean; total: { n: number; s: number; km: number }; limit: number; vehicles: Record<number, string>;
  zones: Record<number, { name: string; path: string }>; days: { all: number; full: number; shift: number }; zones_total?: number; missed?: { id: number; name: string; path: string }[];
  diff?: { own: number; smart: number; days: number; pct: number | null; rows: { plate: string; own: number; smart: number; days: number }[] } }
export interface ReportOptions { connected: boolean; templates: { name: string; group: boolean }[]; groups: { id: number; name: string; count: number }[];
  vehicles: { id: number; plate: string; model: string | null; gps: boolean }[]; max_days: number; max_open: number; trails: boolean }
export interface SmartReport { id: number; district_id: number; template: string; title: string; t_from: number; t_to: number; status: "queued" | "running" | "done" | "error"; done: number; total: number;
  rows: number; error: string | null; by: string | null; mine: boolean; can_delete: boolean; created_at: string; finished_at: string | null }
export interface SmartRow { v?: string | null; c: string[]; r?: SmartRow[] }
export interface SmartTable { label: string; header: string[]; rows: SmartRow[]; totals: { v: string | null; c: string[] }[] }
export interface SmartReportFull extends SmartReport { result: { tables: SmartTable[]; stats: { v: string | null; k: string; x: string }[]; errors: { v: string; e: string }[]; truncated: boolean } | null }
export interface PositionsEvent { district_id: number; items: (LivePosition & { vehicle_id: number })[] }

// --- ТЕХ СВОДКА importi (GPS PR-D) ---
export interface SvodkaRow { vehicle_id: number | null; plate: string | null; raw_plate?: string; texnika: string; driver_id: number | null;
  driver_name: string | null; driver_text: string | null; service: Service; task: string | null; mahalla_ids: number[]; mahalla_names: string[];
  mahallas: string | null }
export interface SvodkaDay { day: string; exists: boolean; rows: SvodkaRow[]; unlinked: SvodkaRow[]; unknown_vehicles: string[];
  unknown_drivers: string[]; unmatched_mahallas: string[]; letter_warnings: { texnika: string; vehicle_id: number; text: string }[] }
export interface SvodkaPreview { district_id: number; days: SvodkaDay[] }

// --- GPS PR-E: MFY qamrovi va МСП/konteyner holati ---
export interface CoverageCp { pct: number; same: boolean }
export interface CoverageVehicleRow { vehicle_id: number; plate: string; has_gps: boolean; first_in: string | null; inside_s: number | null;
  outside_s: number | null }
export interface CoverageGroup { mahalla_id: number; name: string; total: number; computed: boolean; has_gps: boolean;
  yesterday: number | null; checkpoints: (CoverageCp | null)[]; day: number | null; vehicles: CoverageVehicleRow[] }
export interface CoverageData { day: string; district_id: number; checkpoints: string[]; workday: string; vmax: number;
  computed_at: string | null; final: boolean; groups: CoverageGroup[];
  kpi: { assigned: number; mahallas: number; unassigned: number; pct: number | null; full: number; no_gps: string[]; checkpoints: (number | null)[] } }
export type StickStatus = "ok" | "prev" | "tez" | "yoq";
export interface CoverageStick { id: number; name: string | null; coords: [number, number][]; width_m: number | null; status: StickStatus;
  at: string | null; speed: number | null; near_m: number | null }
export interface CoverageMahalla { mahalla_id: number; name: string; day: string; total: number; counts: Record<StickStatus, number>;
  pct: number | null; boundary: [number, number][] | null; sticks: CoverageStick[]; history: { day: string; pct: number | null }[];
  vehicles: string[]; vehicle_refs?: { id: number; plate: string }[]; computed_at: string | null }
/** H3 — agentdagi 5 holat: Борилди / Бошқа техника борди / Борилмади / Режада йўқ, борилган / Режада йўқ. */
export type ObjectStatus = "bordi" | "boshqa" | "bormadi" | "qoshimcha" | "yoq";
export interface ObjectVisitRow { unit: string; in: string | null; out: string | null; dur_s: number }
export interface ObjectStatusItem { id: number | null; name: string; mahalla: string | null; groups: string[]; plan: string[];
  status: ObjectStatus; other: string[]; served: number; short: number; visits: ObjectVisitRow[] }
export interface ObjectKindData { kpi: { plan: number; done: number; other: number; missed: number; extra: number; pct: number | null };
  items: ObjectStatusItem[]; groups: { group: string; total: number; done: number }[] }
export interface ObjectsStatusData { day: string; district_id: number; final: boolean; error: string | null; computed_at: string | null;
  rule: { min_s: number; day_start: string }; kinds: Record<GpsObjectKind, ObjectKindData> }
export interface CoverageSettings { vmax: number; checkpoints: string[]; workday: string; gap_s: number; visit_min_s: number; visit_day: string;
  final_at: string; tex_min_km: number; tex_hours: string; alert_out_min: number; alert_nogps_min: number; alert_entry: string;
  alert_same: boolean; year_from: string; special_prefixes?: string[] }

// --- W4: «GPS nazorat — bugun» ---
export type TodayCellSt = "ok" | "same" | "no_entry" | "wait";
export interface GpsToday { day: string; district_id: number; checkpoints: string[]; current: number | null;
  next: { at: string; in_s: number } | null; computed_at: string | null; final: boolean;
  worker: { seen_at: string | null; stale: boolean };
  kpi: { pct: number | null; day_pct: number | null; vehicles: number; went: number; alerts: number; yesterday: number | null };
  rows: { mahalla_id: number; name: string; total: number; day: number | null;
    vehicles: { vehicle_id: number; plate: string; has_gps: boolean }[]; cells: { st: TodayCellSt; pct: number | null }[] }[];
  mahallas: Record<string, number | null> }

// --- Statistika — mavzular (wireframe v3, S1) ---
export type StatTopic = "cov" | "pay" | "ctr" | "tex" | "wrk" | "ident" | "req" | StatRoleView;
/** S5 «Xodimlar bo'yicha ko'rish» — rol ko'rinishlari (bir xil API: /stats/topics/{key}). */
export type StatRoleView = "r_all" | "r_gps" | "r_legal" | "r_operator" | "r_accountant" | "r_billing" | "r_hr";
export type StatPeriod3 = "today" | "week" | "month" | "year" | "range";
export type StatUnit = "cnt" | "pct" | "som" | "day" | "n1" | "km" | "l" | "dur" | "kmh";
// --- Qamrov KPI (joriy hafta) ---
export type WeekKpiKey = "mfy" | "time" | "kon" | "msp";
export interface WeekKpiVals { mfy_pct: number | null; mfy_sticks: number; mfy_passed: number; mfy_mahallas?: number; mfy_visited?: number; t_in: number; t_out: number;
  kon_missed: number; kon_plan: number; msp_missed: number; msp_plan: number }
export interface WeekKpi { from: string; to: string; total: WeekKpiVals; districts: (WeekKpiVals & { district_id: number; name: string })[] }
export interface StatKpi { key: string; value: number | null; prev: number | null; unit: StatUnit; good_up: boolean }
/** W1: GPS «kitob» — Respublika / viloyat matritsasi (GET /gps/book/matrix). */
export type BookVals = Record<string, number | null>;
export interface BookRow { name: string; values: BookVals; prev: BookVals; trend: number[]; district_id?: number; region_id?: number | null; districts?: number }
export interface BookMatrix {
  period: StatPeriod3; from: string; to: string; prev_from: string; prev_to: string;
  cols: { key: string; unit: StatUnit; good_up: boolean }[]; kpis: { key: string; value: number | null; prev: number | null; unit: StatUnit; good_up: boolean }[];
  pinned: string[]; series: StatSeries; charts: { obj?: { name: string; parts: number[] }[] }; districts: BookRow[]; regions: BookRow[];
}
/** W2: tuman kitobi › МСП / konteyner — obyekt × kun. */
export interface BookObjCell { s: ObjectStatus; v: ObjectVisitRow[]; plan: string[]; other: string[] }
export interface BookObjRow { id: number | null; name: string; mahalla: string | null; plan_units: string[]; cells: (BookObjCell | null)[];
  plan: number; done: number; other: number; missed: number; extra: number; pct: number | null }
export interface BookObjects { district_id: number; kind: "msp" | "kon"; from: string; to: string; days: { date: string; wd: string }[];
  rows: BookObjRow[]; day_total: { plan: number; done: number; pct: number | null; computed: boolean }[];
  total: { plan: number; done: number; other: number; missed: number; extra: number; pct: number | null } }
/** W2b: tuman kitobi › Texnika — mashina × kun. */
export type BookTexCell = { s: "go"; km: number } | { s: "idle"; days: number | null } | { s: "nogps" } | null;
/** T1: yurmagan mashina joyi (oxirgi GPS nuqtasi), signali va firmasi (firm — faqat GPS rahbari / admin javobida). */
export interface IdlePlace { lat: number | null; lng: number | null; at: string | null; no_signal: number | null; mahalla: string | null; no_gps?: boolean;
  district: string | null; away: boolean; note: string | null; firm?: string | null }
export interface IdleInfo { since: string | null; days: number | null; unknown: boolean; manual: boolean }
export interface IdleRow extends IdleInfo { vehicle_id: number; plate: string; model: string | null; district_id: number; district: string | null; no_gps: boolean; place: IdlePlace }
export interface IdleList { day: string; inactive_days: number; rows: IdleRow[]; options: { id: number; plate: string; district: string | null }[] }
export interface BookTex { district_id: number; from: string; to: string; fleet: number; days: { date: string; wd: string }[];
  rows: { vehicle_id: number; plate: string; model: string | null; values: Record<string, number | null>; cells: BookTexCell[];
    moved?: { to: string | null; day: string | null } | null; idle?: IdleInfo | null; place?: IdlePlace | null }[];
  kpi: Record<string, number | null>; day_total: { km: number; went: number; computed: boolean; final: boolean }[] }
export interface TexPerson { name: string | null; phone: string | null }
export interface TexKpiVeh { vehicle_id: number; plate: string; model: string | null }
export interface TexKpi { mode: "day" | "period"; from: string; to: string; fleet: number; final: boolean | null; went_avg: number | null;
  went: (TexKpiVeh & { driver: TexPerson | null; has_gps?: boolean; km: number | null; days?: number; mahallas: { name: string; pct: number | null }[];
    task?: string | null; service?: string | null })[];
  not_went: (TexKpiVeh & { has_gps: boolean; computed: boolean; since: string | null; days: number | null; unknown: boolean })[];
  km: (TexKpiVeh & { km: number })[]; km_total: number; poligon: (TexKpiVeh & { n: number })[]; poligon_total: number;
  speed: { bands: number[]; no_times: boolean; events: { vehicle_id: number; plate: string; day: string; t: string; v: number; band: number; driver: TexPerson | null }[] };
  long_idle: (TexKpiVeh & { since: string | null; days: number | null })[]; long_idle_on?: string; long_idle_days: number; nogps: number;
  dispatchers: TexPerson[] }
export interface TexDetailItem { vehicle_id: number; plate: string; day: string; driver: TexPerson | null;
  at?: number; t?: string; v?: number; band?: number; lat?: number | null; lng?: number | null;
  n?: number; from?: number; to?: number; start?: string; enter?: string; left?: string; travel_s?: number; inside_s?: number; km?: number }
export interface TexDetail { kind: "speed" | "poligon" | "km"; from: string; to: string; total: number; items: TexDetailItem[];
  /** izi to'ldirilayotgan mashina-kunlar; gone — SmartGPS tarixida yo'q */ pending: number; gone: number; poligon_set: boolean }
export interface TexTrack { vehicle_id: number; plate: string; day: string; exact: boolean; points: [number, number, number | null, number][];
  start: string | null; end: string | null }
export interface TexPoligon { vehicle_id: number; plate: string; day: string; report_n: number; trips: { n: number; from: string; to: string; points: [number, number][] }[] }
export interface BookTexDay { day: string; row: TexRow; segs: [number, number, "mv" | "st"][]; final: boolean }
export interface BookGroups { district_id: number; kind: "msp" | "kon"; gps_ok: boolean; from: string; to: string; days: { date: string; wd: string }[];
  rows: { group: string; source: string; total: number; members: string[]; cells: (number | null)[]; visited: number; missed: string[] }[] }
export interface StatSeries { grain: "hour" | "day" | "month"; labels: string[]; cur: number[]; prev: (number | null)[] }
export interface StatDistrictRow { district_id: number; region_id?: number | null; name: string; values: Record<string, number | null>;
  prev?: Record<string, number | null>; trend: number[] }
export interface StatRegionRow { region_id: number; name: string; districts: number; values: Record<string, number | null>;
  prev?: Record<string, number | null>; trend: number[] }
/** B4: Tuman × OKED — katak [reestrda, imzolangan, jarayonda]. */
export interface StatOkedTRow { kind: "district" | "region" | "total"; id?: number; region_id?: number; name: string; has_reg: boolean;
  cells: Record<string, [number, number, number]> }
export interface StatOkedTable { cols: string[]; districts: StatOkedTRow[]; regions: StatOkedTRow[]; total: StatOkedTRow }
export interface StatTopicData { topic: StatTopic; period: StatPeriod3; from: string; to: string; prev_from: string; prev_to: string;
  oked_table?: StatOkedTable | null;
  checkpoints?: string[]; roles?: string[]; cols?: string[]; kpis: StatKpi[]; series: StatSeries; districts: StatDistrictRow[]; regions: StatRegionRow[];
  charts: { status?: { name: string; parts: number[] }[]; source?: { key: string; value: number; count?: number }[];
    close?: { key: string; value: number }[]; fail?: { key: string; value: number }[]; aging?: { name: string; parts: number[] }[];
    top_debtors?: { customer_id: number; name: string; value: number }[];
    type?: { key: string; value: number }[]; fleet?: { name: string; parts: number[] }[]; top?: { key: string; value: number; km: number }[]; balance?: { name: string; parts: number[] }[]; plan?: { name: string; parts: number[] }[];
    mfy?: { name: string; parts: number[] }[]; obj?: { name: string; parts: number[] }[];
    funnel?: { name: string; parts: number[] }[]; durations?: { key: string; value: number }[]; sign?: { key: string; value: number }[];
    roles?: { name: string; parts: number[] }[]; parts?: { name: string; parts: number[] }[]; loc?: { name: string; parts: number[] }[]; pid?: { name: string; parts: number[] }[];
    oked?: StatOked | null } }
export interface StatOkedRow { key: number | string; total: number; contracted: number; in_process?: number }
export interface StatOked { total: number; contracted: number; in_process?: number; idle: number; pct: number | null; sectors: StatOkedRow[]; sections: StatOkedRow[] }
export interface StatUncovered { total: number; limit: number; rows: { id: number; district: string; stir: string; name: string; oked: string | null;
  sector: number | null; address: string | null; phone: string | null; director: string | null; employees: number | null; in_process?: boolean }[] }
export interface StatStaffRow { user_id: number; name: string; role: string | null; model?: string | null; values: Record<string, number | null>;
  prev?: Record<string, number | null>;
  week?: string | null; left_ids?: string; fast_ids?: string; last?: string | null }
export type StatRecord = Record<string, string | number | boolean | null | { since: string | null; days: number | null } | unknown[]>;
export type StatCovSub = "mfy" | "msp" | "kon";
/** Statistika: ochiq mavzular, rol ko'rinishlari va Qamrov KPI tanlovi (users.prefs) */
export interface StatOverview { topics: { key: StatTopic; ready: boolean }[]; roles: { key: StatTopic; ready: boolean }[];
  cov_kpis?: Partial<Record<StatCovSub, string[]>> }
/** S6a: MFY qamrovi — agent Excel varaqlari brauzerda (ulushlar 0..1) */
export type AgCell = { v: number } | { same: true } | null;
export interface AgHourlyRow { first_in: string | null; inside_s: number | null;
  vehicle: { n: number; plate: string; linked: boolean; outside_s: number | null; span: number } | null;
  mahalla: { id: number; name: string; yesterday: number | null; cps: AgCell[]; day: number | null; span: number } | null }
export interface AgHourlyBlock { day: string; wd: string; computed_at: string | null; final: boolean; workday: string; mahallas: number;
  rows: AgHourlyRow[]; total: { cps: (number | null)[]; day: number | null; yesterday: number | null; outside_s: number | null; inside_s: number | null } }
export interface AgWeek { key: string; label: string; from: string; to: string; days: { date: string; wd: string }[];
  rows: { n: number; id: number; name: string; jami: number; cov: number; unc: number; fast: number; pct: number | null; days: AgCell[];
    fast_ids: string | null; unc_ids: string | null }[];
  total: { jami: number; cov: number; unc: number; fast: number; pct: number | null; days: (number | null)[] } }
export interface AgMfy { district_id: number; month: string; day: string; sheets: { key: string; label: string }[]; sheet: string;
  vmax: number; checkpoints: string[]; workday: string; hourly?: AgHourlyBlock[]; week?: AgWeek;
  /** K1: sheet=month — oyning barcha haftalik varaqlari (eng yangisi birinchi) */ weeks_all?: AgWeek[] }
export interface StatDrill { level: "staff" | "records"; sub?: StatCovSub; rows: (StatStaffRow | StatRecord)[]; limit?: number }

// --- Korxonalar reestri (S1c) ---
export type RegField = "stir" | "name" | "oked" | "sector" | "okpo" | "opf" | "soato" | "address" | "street" | "phone" | "email" | "director"
  | "employees" | "reg_date" | "idle_date" | "liq_date";
export interface RegSheet { index: number; title: string; recognized: boolean; header_row: number | null;
  columns: { index: number; header: string; field: RegField | null }[]; rows: number; valid: number; errors: number; error_rows: number[];
  duplicates: number; liquidated: number; idle: number; with_oked: number; with_sector: number; sectors: Record<string, number>;
  suggested_district_id: number | null; head: string[][];
  soato?: { by_district: { district_id: number; count: number }[]; no_soato: number; unknown: number } }
export interface RegPreview { file_name: string; sheets: RegSheet[]; fields: RegField[]; district_soato?: Record<string, string> }
export interface RegMapping { header_row: number; cols: Partial<Record<RegField, number>> }
export interface RegBatch { id: number; district_id: number; file_name: string; sheet: string; mode: "merge" | "replace"; rows: number; added: number;
  updated: number; removed: number; liquidated: number; errors: number; duplicates: number; by: string | null; at: string;
  live?: number; deleted_at?: string | null; deleted_rows?: number | null }
export interface RegDistrict { district_id: number; name: string; soato?: string | null; foreign?: number; active: number; idle: number; with_oked: number; from_contracts: number;
  last: { at: string; by: string | null; file_name: string; mode: string } | null }

// --- GPS PR-G3: tumanlar solishtiruvi ---
export interface GpsCompareRow { district_id: number; name: string; pct: number | null; yesterday: number | null;
  week: { day: string; pct: number | null }[]; vehicles: number; went: number; alerts: number; no_gps: number; unassigned: number;
  idle: number; computed_at: string | null; stale: boolean; assigned: number }
export interface GpsCompare { day: string; districts: GpsCompareRow[] }

// --- GPS PR-G1: ogohlantirishlar ---
export type GpsAlertKind = "no_entry" | "cov_same" | "out_long" | "no_gps" | "gps_missing" | "sv_missing" | "sv_letters" | "zone_error" | "zone_drift";
export interface GpsAlertItem { id: number; kind: GpsAlertKind; district_id: number; day: string; vehicle_id: number | null;
  plate: string | null; note?: string | null; mahalla_id: number | null; mahalla: string | null; started: string; ended: string | null; active: boolean;
  minutes: number | null; pct: number | null; ack: { by: string; at: string; note: string | null } | null;
  /** Ogohlantirishga sabab bo'lgan texnika raqamlari va obyektlar (mahalla / МСП / konteyner) */
  vehicles: string[]; places: string[] }
export type DriverFileKind = "license" | "vehicle_doc" | "hire_order" | "application";
export interface Driver { id: number; full_name: string; last_name: string; first_name: string; middle_name: string; phone: string | null; district_id: number;
  district: string | null; is_active: boolean; username: string; has_login: boolean; has_card: boolean; license_no: string | null; license_categories: string[];
  license_issued_on: string | null; license_expires_on: string | null; license_state: "ok" | "soon" | "expired" | null;
  vehicle: { id: number; plate: string; model: string | null } | null; mahallas: { id: number; name: string }[];
  files: Partial<Record<DriverFileKind, { id: number; name: string; size: number; at: string; vehicle_id: number | null }>>; missing: DriverFileKind[];
  archived_at: string | null; archive_reason: string | null }
export interface DriverDetail extends Driver { events: { at: string; by: string | null; action: string; summary: string }[] }
export interface DriverOptions { vehicles: { id: number; plate: string; model: string | null; driver_id: number | null; driver: string | null }[];
  mahallas: { id: number; name: string; drivers: number }[]; categories: string[]; max_mb: number }
export interface DriverBody { last_name: string; first_name: string; middle_name: string; phone: string; license_no: string; license_categories: string[];
  license_issued_on: string; license_expires_on: string; vehicle_id: number | null; mahalla_ids: number[]; files: Record<string, number> }
export interface AlertStat { total: number; seen: number; unseen: number; avg_min: number | null; kinds: Record<GpsAlertKind, number> }
export interface AlertReport { month: string; total: AlertStat;
  districts: (AlertStat & { district_id: number; name: string; region: string | null; managers: string[] })[];
  managers: { user_id: number; name: string; manager: boolean; districts: string[]; total: number | null; unseen: number | null; seen: number; avg_min: number | null }[] }
export interface AlertReportItem extends GpsAlertItem { district: string; minutes_to_ack: number | null; acked_at: string | null }
export interface GpsAlertList { day: string; district_id: number; items: GpsAlertItem[]; open: number }

// --- GPS PR-F: texnika kunlik hisoboti ---
export interface TexValues { boshi?: number | null; oxiri?: number | null; umumiy?: number | null; turish?: number | null; motor?: number | null;
  harakat?: number | null; xolostoy?: number | null; gaz?: number | null; poligon?: number | null; probeg?: number | null; yoqilgi?: number | null;
  toxtash_soni?: number | null; toxtash_vaqt?: number | null; tezlik_soni?: number | null; maxv?: number | null; tezlik_oraliq?: number[] | null }
export interface TexRow { vehicle_id: number; plate: string; model: string | null; computed: boolean; went: boolean; has_gps: boolean | null;
  error: string | null; driver: string | null; mahallas: string[]; service: Service | null; task?: string | null;
  shift: { start: string | null; end: string | null; open: boolean } | null; v: TexValues; trip: { time: number; km: number; fuel: number } | null;
  idle: IdleInfo | null; place?: IdlePlace | null;
  /** G2: grafikda holati yo'q, lekin yurgan (unplanned — qizil «!»); nosoz / «Chiqmaydi» bo'lib yurgan — to'q sariq */
  repair?: boolean; flag?: "unplanned" | "repair_went" | "off_went" | null; /** hashar: shu kuni qaysi tumanga berilgan */ hashar?: string | null }
export interface TexReport { day: string; district_id: number; rows: TexRow[]; final: boolean; computed_at: string | null;
  timeline: { vehicle_id: number; plate: string; segs: [number, number, "mv" | "st"][] }[];
  kpi: { out: number; all: number; idle: number; idle_max: number; km: number; fuel: number; poligon: number; stop10: number; stop10_s: number; speed: number } }

// --- Shartnoma shablonlari (B1) ---
export type TplBlock = [string, ...unknown[]];
export interface TplVersionMeta { id: number; version: number; active: boolean; note: string | null; by: string | null; at: string; contracts: number }
export interface TplItem { id: number; name: string; kind: "main" | "amendment"; provider_id: number | null; provider: string | null; archived?: boolean; versions: TplVersionMeta[] }
export interface TplList { templates: TplItem[]; placeholders: string[]; sample: Record<string, string> }
export interface TplVersion { id: number; template_id: number; version: number; active: boolean; note: string | null; blocks: TplBlock[] }

/** R2a: rol rahbari — o'zgarishlar jurnali */
export interface HeadJournal { total: number; items: { id: number; at: string; who: string; kind: string; text: string }[] }

/** R2b: yopilgan funksiyalar — {fn: {all, districts, reason}} */
export type ClosedMap = Record<string, { all: boolean; districts: number[]; reason: string }>;
/** R2b: rahbar «Funksiyalar» ekrani */
export interface HeadFunction { key: string; kind: "section" | "action"; group: string; parent: string | null; all: boolean; district_ids: number[];
  reason: string | null; by: string | null; at: string | null }

/** Korxona turlari (2026-12-12): tur ↔ OKED prefikslari — admin › Sozlamalar. */
export interface BusinessType { id: number; name_uz: string; name_ru: string | null; name_en: string | null; prefixes: string[]; prefixes_text: string;
  sort: number; visible: boolean; is_other: boolean; count?: number }
export interface BusinessTypesData { items: BusinessType[]; no_oked: number }
export interface BusinessTypeIn { name_uz: string; name_ru?: string | null; name_en?: string | null; prefixes?: string; visible: boolean }

/** Statistika › Shartnomalar v4 (2026-12-12, services/stats_ctr). */
export type CtrKind = "day" | "week" | "month" | "year";
export interface CtrCard { kind: CtrKind; from: string; to: string; prev_from: string; prev_to: string; current: boolean; total: number; prev: number;
  bins: number[]; labels: string[]; now_idx: number | null }
export interface CtrAgg { n: number; sum: number; draft: number; review: number; sent: number; signed: number; approved: number; returned: number;
  /** Reestr bilan solishtirish: mos / farq bor / reestrda yo'q; registry — reestrdagi faol korxonalar (xodim pog'onasida yo'q) */
  reg_match: number; reg_diff: number; reg_none: number; registry?: number }
export type RegState = "match" | "diff" | "none";
export interface CtrRegistry { contract_id: number; number: string; customer_id: number; state: RegState;
  fields: { key: string; contract: string | null; registry: string | null; diff: boolean; main: boolean }[] }
export interface CtrEnteredRow extends CtrAgg { region_id?: number; district_id?: number; user_id?: number | null; name: string; role?: string | null }
export interface CtrEnteredRec { id: number; number: string; customer_id: number; customer: string; created_at: string; type: ContractType; status: string;
  source: string; sum: number; registry: RegState; stir: string | null }
export type CtrEnteredDrill = { level: "regions" | "districts" | "staff"; from: string; to: string; rows: CtrEnteredRow[]; total: CtrAgg }
  | { level: "records"; total: number; offset: number; page: number; rows: CtrEnteredRec[] };
export interface CtrCov { total: number; signed: number; process: number }
export interface CtrTypeRow extends CtrCov { type_id: number; name_uz: string; name_ru: string | null; name_en: string | null; is_other: boolean }
export interface CtrUnitRow extends CtrCov { region_id?: number; district_id?: number; name: string; districts: number; loaded: number }
export type CtrTypes = (CtrCov & { level: "regions" | "districts"; rows: CtrUnitRow[]; districts: number; loaded: number })
  | (CtrCov & { level: "types"; district_id: number; name: string; region_id: number | null; loaded: boolean; rows: CtrTypeRow[] });
export interface CtrTypeList { status: "none" | "process" | "signed"; total: number; offset: number; page: number;
  counts: { none: number; process: number; signed: number };
  rows: { id: number; stir: string; name: string; oked: string | null; address: string | null; phone: string | null; director: string | null }[] }
/** Qidiruv taklifi: korxona turi ↔ OKED kodlari (contracts — joriy filtrlardagi shartnomalar, registry — reestrdagi korxonalar) */
export interface OkedSuggest { by: "name" | "code"; types: { id: number; name_uz: string; name_ru: string | null; name_en: string | null;
  codes: { oked: string; label: string; contracts: number; registry: number; match: boolean }[] }[] }
export interface CtrSum { mode: "signed" | "process"; from: string; to: string; sum: number; prev: number; count: number; avg: number | null; series: StatSeries;
  month: string; top: { district_id: number; name: string; sum: number; count: number }[] }
export interface CtrStage { key: string; avg: number | null; max: number | null; waiting: number; late: number | null; limit: number | null }
export interface CtrFunnel { from: string; to: string; funnel: { key: string; value: number }[]; returned: number; stages: CtrStage[];
  total: { avg: number | null; max: number | null; waiting: number; late: number } }

/** G1a (2026-12-22): dispatch «Geozonalar» — guruh daraxti (cheksiz, faqat CRM'da), xarita va karta */
export type GzLevel = "republic" | "region" | "district" | "group";
export type GzLayer = "boundary" | "stick" | "msp" | "kon" | "contract" | "poligon" | "other";
/** kind: sgroup — SmartGPS guruhi (tarkibi sinxrondan), mahalla — mahalla avto papkasi (chegara — chizma, tayoqchalar — avto) */
export interface GzNode { id: number; parent_id: number | null; name: string; level: GzLevel; auto: boolean; district_id: number | null;
  kind: GzLevel | "sgroup" | "mahalla"; own: number; total: number; gone: number; can_add: boolean; can_edit: boolean; can_delete: boolean; can_move: boolean; rules: number;
  can_items: boolean; can_shape: boolean; geozone_id: number | null; shape_kind: "polygon" | "line" | "circle" | null; ungrouped?: number }
export interface GzTree { nodes: GzNode[]; note_min: number; zones: number; can_rules: boolean }
export type GzAction = "view" | "create" | "edit" | "delete" | "auto";
export type GzRuleScope = "both" | "self" | "inside";
export interface GzRules { once: { id: number; user_id: number | null; user: string | null; at: string }[] | null; kind: "folder" | "zone"; id: number; name: string; staff: { id: number; name: string }[];
  rules: { user_id: number | null; user: string | null; action: GzAction; allow: boolean; scope: GzRuleScope }[];
  effective: Record<GzAction, { allow: boolean; source: "own" | "folder" | null; from: string | null; personal: boolean }> }
/** coords — [lng, lat]: poligon / chiziq — nuqtalar ro'yxati, doira — markaz */
export interface GzShape { id: number; name: string | null; kind: "polygon" | "line" | "circle"; coords: number[][] | number[];
  radius: number | null; width: number | null; color: string | null; layer: GzLayer; gone: boolean; district_id: number | null;
  /** shu geozona — qaysi tugunning o'z chizmasi */
  node?: number | null }
/** Chizilayotgan / so'ralgan shakl (G1b-3); coords — [lng, lat] */
export interface GzDraft { kind: "polygon" | "line" | "circle"; coords: number[][] | number[]; radius: number | null; width: number | null }
/** Yangi geozona turi (G1b-4) — SmartGPS guruhi shundan */
export type GzType = "msp" | "kon" | "poligon" | "other";
export type GzChangeShape = GzDraft & { name: string | null; ztype?: GzType | null };
export interface GzWrite { id: number; op: "create" | "update" | "delete"; state: "pending" | "ok" | "error" | "drift"; error: string | null; attempts: number;
  connected: boolean; written_at: string | null }
export interface GzWriteItem extends GzWrite { geozone_id: number; name: string | null; district_id: number; district: string; at: string; crm: GzChangeShape | null;
  remote: GzChangeShape | null }
export interface GzWrites { counts: Record<"pending" | "error" | "drift", number>; items: GzWriteItem[] }
export interface GzChange { id: number; write: GzWrite | null; can_restore: boolean; kind: "create" | "update" | "delete" | "restore"; state: "pending" | "applied" | "rejected" | "cancelled"; via: "approval" | "once" | "auto" | "head";
  name: string | null; district_id: number; district: string | null; geozone_id: number | null; layer: GzLayer; folder: string[] | null; old: GzChangeShape | null;
  new: GzChangeShape | null; final: GzChangeShape | null; note: string | null; mine: boolean; by: string | null; at: string; decided_by: string | null;
  decided_at: string | null; decision_note: string | null; stale: boolean; inactive: boolean }
export interface GzChanges { counts: Record<"create" | "update" | "delete", number>; items: GzChange[]; can_decide: boolean; note_min: number; reject_min: number }
export interface GzFolderPath { id: number; path: string[]; auto: boolean; locked?: boolean }
export interface GzZoneCard { id: number; name: string | null; kind: GzShape["kind"]; kind_uz: string; color: string | null; is_active: boolean;
  gone_at: string | null; ext_id: number; district_id: number; district: string | null; layer: GzLayer; area_m2: number | null;
  perimeter_m: number | null; radius_m: number | null; width_m: number | null; folders: GzFolderPath[]; mahallas: { name: string; role: string }[];
  customer: { id: number; name: string; linked: boolean; zone_id: number; lat: number | null; lng: number | null } | null; versions: { from: string; to: string | null; reason: string; name: string | null }[];
  rules: number; rights: Record<GzAction, boolean>; once: boolean; crm_state: "new" | "edited" | "deleted" | "synced" | null; crm_only: boolean; write: GzWrite | null;
  pending: { id: number; kind: GzChange["kind"]; mine: boolean } | null;
  updated_at: string | null; coords: number[][] | number[]; node: { id: number; name: string; path: string[] } | null }
export interface GzHit { id: number; name: string | null; kind: GzShape["kind"]; district_id: number; folders: GzFolderPath[] }
export interface GzPlaceItem { zone_id: number; name: string | null; kind: GzShape["kind"]; layer: GzLayer; folder_id: number; path: string[] }
export interface GzPlacement { items: GzPlaceItem[]; unplaced: number; candidates: number }
