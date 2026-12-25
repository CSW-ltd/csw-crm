import { api } from "./client";
import { clearTokens, saveTokens, type Tokens } from "@/lib/session";
import { closeSocket } from "@/lib/socket";
import type { GzAction, GzRules, GzRuleScope, GzChange, GzChanges, GzDraft, OwnKind, OwnReportData, ReportOptions, SmartReport, SmartReportFull, TrailData, TrailStatus, TrailVehicle, GzType, GzWrites, GzHit, GzPlacement, GzShape, GzTree, GzZoneCard, AutoMatch, PickZones, CrmZones, HasharItem, HasharList, HasharOptions, ArchiveStatus, ZoneChange, FleetYearData, FirmList, PassportBody, VehicleFileKind, VehiclePassport, TexDetail, TexTrack, Driver, DriverBody, DriverDetail, DriverFileKind, DriverOptions, AlertReport, AlertReportItem, CtrRegistry, OkedSuggest, CtrCard, CtrEnteredDrill, CtrFunnel, CtrKind, CtrSum, CtrTypeList, CtrTypes, BusinessTypeIn, BusinessTypesData, AgMfy, TexKpi, TexPoligon, BookGroups, BookMatrix, BookObjects, BookTex, BookTexDay, ContractStatus, CustomerKind, CustomerPhoto, Site, SiteCandidate, SiteDetail,  ContractListQuery,  DidoxAccountItem, DidoxList, TplBlock, TplList, TplVersion, StatUncovered, RegBatch, RegDistrict, RegMapping, RegPreview, GpsToday, HeadJournal, ClosedMap, HeadFunction, GpsAlertItem, GpsCompare, StatCovSub, StatDrill, StatOverview, StatPeriod3, StatTopic, StatTopicData, GpsAlertList, GpsScope, LiveData, MahallaGroup, TexReport, CoverageData, CoverageMahalla, CoverageSettings, ObjectsStatusData, SvodkaPreview, MapLayers, VehicleTrackDay, ContractCheck, ContractDraft, ContractItem, StirLookup, Geofence, LocationQueue, LocationInfo, NotificationItem, ExistingImportResult, FixDistrictsResult, HeadCleanup, TariffOverview, InvoiceItem, PaymentImportResult, GpsImportReport, GpsImportSummary, GpsSlot, GpsSourcesOverview, GpsSyncLogRow, MonthForm, MonthFormCustomer, ProviderReq, CompanyCompare, CompanyRow, GreenItem, PaymentItem, Access, AdminUser, Appeal, OrderFormBrief, OrderPaper, ScheduleDay, ScheduleRow, Service, VehicleOption, RequestDetail, RequestItem, RequestSource, Stats, WasteType, AdminVehicle, DistrictRadius, CompleteResult, Coords, ContractType, CustomerDetail, CustomerListItem, District, DriverTask, FailReason, FileKind,
  ImportBatch, ImportResult, LocationStatus, Region, Role, SituationEvent, SituationLevel, User, DayOff, ScheduleWeekDay, WeekKpi, WeekKpiKey, FleetList, FleetStatus, IdleList, RecalcState, Waybill, WaybillCheck} from "@/types";

/** Server sahifalaydigan ro'yxat: ustun bo'yicha tartib */
export type SortQuery = { sort?: string; desc?: boolean };
export type SiteBody = { district_id: number; name: string; lat: number; lng: number; geofence: Geofence };
/** D3b: bozor nuqtalari — ko'rish (legal tanlaydi), yaratish / ko'chirish — GPS */
export const sitesApi = {
  list: (district_id?: number) => api.get<Site[]>("/sites", { params: { district_id } }).then((r) => r.data),
  get: (id: number) => api.get<SiteDetail>(`/sites/${id}`).then((r) => r.data),
  create: (body: SiteBody) => api.post<Site>("/sites", body).then((r) => r.data),
  /** T1c: tasdiqlash / ko'chirish — ko'rilgan tarkib va ikkinchi tasdiq bilan */
  update: (id: number, body: SiteBody & { member_ids?: number[]; members_ok?: boolean; exclude?: number[]; comment?: string | null; smartgps?: boolean }) => api.put<Site>(`/sites/${id}`, body).then((r) => r.data),
};
export const geozonesApi = {
  tree: (district_id?: number) => api.get<GzTree>("/gps/geozones/tree", { params: { district_id } }).then((r) => r.data),
  shapes: (folders: number[], ungrouped: number[]) => api.get<{ zones: GzShape[]; truncated: boolean }>("/gps/geozones/shapes",
    { params: { folders: folders.join(",") || undefined, ungrouped: ungrouped.join(",") || undefined } }).then((r) => r.data),
  search: (q: string, district_id?: number) => api.get<GzHit[]>("/gps/geozones/search", { params: { q, district_id } }).then((r) => r.data),
  zone: (id: number) => api.get<GzZoneCard>(`/gps/geozones/${id}`).then((r) => r.data),
  createFolder: (parent_id: number, name: string) => api.post<{ id: number }>("/gps/geozones/folders", { parent_id, name }).then((r) => r.data),
  updateFolder: (id: number, body: { name?: string; parent_id?: number }) => api.patch(`/gps/geozones/folders/${id}`, body).then((r) => r.data),
  deleteFolder: (id: number, note: string) => api.post<{ moved_folders: number; moved_zones: number }>(`/gps/geozones/folders/${id}/delete`, { note }).then((r) => r.data),
  setItems: (id: number, add: number[], remove: number[]) => api.put(`/gps/geozones/folders/${id}/items`, { add, remove }).then((r) => r.data),
  makeNode: (geozone_id: number, parent_id: number) => api.post<{ id: number }>("/gps/geozones/nodes", { geozone_id, parent_id }).then((r) => r.data),
  setShape: (id: number, geozone_id: number | null) => api.put(`/gps/geozones/folders/${id}/shape`, { geozone_id }).then((r) => r.data),
  placement: (district_id: number) => api.get<GzPlacement>("/gps/geozones/placement", { params: { district_id } }).then((r) => r.data),
  rules: (target: { folder_id?: number; geozone_id?: number }, user_id: number | null) =>
    api.get<GzRules>("/gps/geozones/rules", { params: { ...target, user_id: user_id ?? undefined } }).then((r) => r.data),
  saveRules: (target: { folder_id?: number; geozone_id?: number }, user_id: number | null, items: { action: GzAction; allow: boolean | null; scope: GzRuleScope }[]) =>
    api.put<{ changed: number }>("/gps/geozones/rules", { ...target, user_id, items }).then((r) => r.data),
  changes: (state: "pending" | "done", district_id?: number) => api.get<GzChanges>("/gps/geozones/changes", { params: { state, district_id } }).then((r) => r.data),
  saveChange: (body: { kind: GzChange["kind"]; geozone_id?: number; folder_id?: number; name?: string; shape?: GzDraft; note?: string; ztype?: GzType }) =>
    api.post<{ id: number; state: "pending" | "applied"; geozone_id: number | null }>("/gps/geozones/changes", body).then((r) => r.data),
  approveChange: (id: number, body: { name?: string; shape?: GzDraft; force?: boolean; ztype?: GzType }) => api.post(`/gps/geozones/changes/${id}/approve`, body).then((r) => r.data),
  rejectChange: (id: number, note: string) => api.post(`/gps/geozones/changes/${id}/reject`, { note }).then((r) => r.data),
  cancelChange: (id: number) => api.post(`/gps/geozones/changes/${id}/cancel`).then((r) => r.data),
  restoreChange: (id: number, note: string) => api.post(`/gps/geozones/changes/${id}/restore`, { note }).then((r) => r.data),
  writes: (district_id?: number) => api.get<GzWrites>("/gps/geozones/writes", { params: { district_id } }).then((r) => r.data),
  retryWrite: (id: number) => api.post(`/gps/geozones/writes/${id}/retry`).then((r) => r.data),
  pushWrite: (id: number) => api.post(`/gps/geozones/writes/${id}/push`).then((r) => r.data),
  takeWrite: (id: number) => api.post(`/gps/geozones/writes/${id}/take`).then((r) => r.data),
  giveOnce: (folder_id: number, user_id: number | null) => api.post("/gps/geozones/grants", { folder_id, user_id }).then((r) => r.data),
  revokeOnce: (id: number) => api.delete(`/gps/geozones/grants/${id}`).then((r) => r.data),
  place: (items: { zone_id: number; folder_id: number }[]) => api.post<{ placed: number; folders: number }>("/gps/geozones/placement", { items }).then((r) => r.data),
};
export const locationsApi = {
  queue: (district_id?: number) => api.get<LocationQueue>("/gps/locations", { params: { district_id } }).then((r) => r.data),
  info: (customerId: number) => api.get<LocationInfo>(`/customers/${customerId}/location`).then((r) => r.data),
  confirm: (customerId: number, body: { lat: number; lng: number; geofence: Geofence; cadastre?: string | null; comment?: string | null; smartgps?: boolean;
    geozone_id?: number | null }) =>
    api.post<{ smartgps: string | null }>(`/gps/locations/${customerId}/confirm`, body).then((r) => r.data),
  /** SmartGPS'dagi mavjud geozonalar (2026-12-22) */
  pickZones: (customerId: number, q?: string) => api.get<PickZones>(`/gps/locations/${customerId}/zones`, { params: { q: q || undefined } }).then((r) => r.data),
  autoMatch: (district_id?: number) => api.get<AutoMatch>("/gps/locations/auto-match", { params: { district_id } }).then((r) => r.data),
  autoApply: (items: { customer_id: number; geozone_id: number }[]) =>
    api.post<{ confirmed: number; skipped: { customer_id: number; code: string }[] }>("/gps/locations/auto-match", { items }).then((r) => r.data),
  /** Joylashuv → SmartGPS (2026-12-21): shartnoma geozonalari; yozadi gps-worker */
  zones: (district_id?: number) => api.get<CrmZones>("/gps/zones", { params: { district_id } }).then((r) => r.data),
  zonesSend: (customer_ids: number[]) => api.post<{ queued: number }>("/gps/zones/send", { customer_ids }).then((r) => r.data),
  zoneRetry: (id: number) => api.post(`/gps/zones/${id}/retry`).then((r) => r.data),
  zoneDelete: (id: number, note: string) => api.post(`/gps/zones/${id}/delete`, { note }).then((r) => r.data),
};

export const notificationsApi = {
  mine: () => api.get<{ unread: number; items: NotificationItem[] }>("/notifications").then((r) => r.data),
  read: (ids?: number[]) => api.post("/notifications/read", { ids: ids ?? null }),
};

export const passportApi = {
  get: (id: number, year?: number) => api.get<VehiclePassport>(`/gps/vehicles/${id}/passport`, { params: { year } }).then((r) => r.data),
  save: (id: number, body: PassportBody) => api.put<VehiclePassport>(`/gps/vehicles/${id}/passport`, body).then((r) => r.data),
  transfer: (id: number, district_id: number, reason: string) => api.post(`/gps/vehicles/${id}/transfer`, { district_id, reason }).then((r) => r.data),
  upload: (id: number, kind: VehicleFileKind, file: File) => {
    const fd = new FormData();
    fd.append("kind", kind); fd.append("file", file);
    return api.post<VehiclePassport>(`/gps/vehicles/${id}/files`, fd, { timeout: 120_000 }).then((r) => r.data);
  },
  file: (id: number, file_id: number) => api.get<Blob>(`/gps/vehicles/${id}/files/${file_id}`, { responseType: "blob" }).then((r) => r.data),
};

export const hasharApi = {
  list: (district_id?: number) => api.get<HasharList>("/gps/hashar", { params: { district_id } }).then((r) => r.data),
  options: (day: string, district_id: number) => api.get<HasharOptions>("/gps/hashar/options", { params: { day, district_id } }).then((r) => r.data),
  request: (body: { day: string; to_district_id: number; vehicle_id: number; mahalla_ids: number[]; object_ids: number[]; note?: string; reason?: string }) =>
    api.post<HasharItem>("/gps/hashar", body).then((r) => r.data),
  decide: (id: number, act: "approve" | "reject" | "cancel", note?: string) => api.post<HasharItem>(`/gps/hashar/${id}/${act}`, { note }).then((r) => r.data),
};

export const firmsApi = {
  list: () => api.get<FirmList>("/gps/firms").then((r) => r.data),
  save: (body: { name: string; stir: string }, id?: number) => (id ? api.put<FirmList>(`/gps/firms/${id}`, body) : api.post<FirmList>("/gps/firms", body)).then((r) => r.data),
  remove: (id: number) => api.delete<FirmList>(`/gps/firms/${id}`).then((r) => r.data),
  assign: (vehicle_ids: number[], firm_id: number | null) => api.post<{ changed: number }>("/gps/firms/assign", { vehicle_ids, firm_id }).then((r) => r.data),
};

export const driversApi = {
  list: (params: GpsScope) => api.get<Driver[]>("/gps/drivers", { params }).then((r) => r.data),
  options: (district_id: number) => api.get<DriverOptions>("/gps/drivers/options", { params: { district_id } }).then((r) => r.data),
  detail: (id: number) => api.get<DriverDetail>(`/gps/drivers/${id}`).then((r) => r.data),
  create: (body: DriverBody, district_id: number) => api.post<DriverDetail>("/gps/drivers", body, { params: { district_id } }).then((r) => r.data),
  update: (id: number, body: DriverBody) => api.put<DriverDetail>(`/gps/drivers/${id}`, body).then((r) => r.data),
  archive: (id: number, reason: string) => api.post<DriverDetail>(`/gps/drivers/${id}/archive`, { reason }).then((r) => r.data),
  restore: (id: number) => api.post<DriverDetail>(`/gps/drivers/${id}/restore`).then((r) => r.data),
  upload: (kind: DriverFileKind, file: File, district_id: number) => {
    const fd = new FormData();
    fd.append("kind", kind); fd.append("file", file);
    return api.post<{ id: number; name: string }>("/gps/drivers/files", fd, { params: { district_id }, timeout: 120_000 }).then((r) => r.data);
  },
  file: (id: number) => api.get<Blob>(`/gps/drivers/files/${id}`, { responseType: "blob" }).then((r) => r.data),
};

/** «Treklar» (G2) */
export const trailsApi = {
  vehicles: (district_id?: number) => api.get<{ max: number; items: TrailVehicle[] }>("/gps/trails/vehicles", { params: { district_id } }).then((r) => r.data),
  list: (params: { vehicles: string; t_from: string; t_to: string }) => api.get<TrailData>("/gps/trails", { params, timeout: 60_000 }).then((r) => r.data),
  export: async (params: { vehicles: string; t_from: string; t_to: string }) => {
    const r = await api.get<Blob>("/gps/trails/export", { params, responseType: "blob", timeout: 120_000 });
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? "treklar.xlsx";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};

async function saveXlsx(url: string, params: object | undefined, fallback: string) {
  const r = await api.get<Blob>(url, { params, responseType: "blob", timeout: 180_000 });
  const u = URL.createObjectURL(r.data), a = document.createElement("a");
  a.href = u; a.download = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? fallback;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 10_000);
}
export interface OwnQuery { district_id: number; vehicles: string; t_from: string; t_to: string; folder?: number; min_s: number }
/** «Hisobotlar» (G3) */
export const reportsApi = {
  options: (district_id: number) => api.get<ReportOptions>("/gps/reports/options", { params: { district_id } }).then((r) => r.data),
  own: (kind: OwnKind, params: OwnQuery) => api.get<OwnReportData>(`/gps/reports/own/${kind}`, { params, timeout: 180_000 }).then((r) => r.data),
  ownExport: (kind: OwnKind, params: OwnQuery) => saveXlsx(`/gps/reports/own/${kind}/export`, params, "hisobot.xlsx"),
  recent: (district_id: number) => api.get<{ items: SmartReport[] }>("/gps/reports", { params: { district_id } }).then((r) => r.data),
  create: (body: { district_id: number; template: string; vehicle_ids: number[]; group_id: number | null; t_from: number; t_to: number }) => api.post<SmartReport>("/gps/reports", body).then((r) => r.data),
  get: (id: number) => api.get<SmartReportFull>(`/gps/reports/${id}`, { timeout: 60_000 }).then((r) => r.data),
  export: (id: number) => saveXlsx(`/gps/reports/${id}/export`, undefined, "hisobot.xlsx"),
  remove: (id: number) => api.delete(`/gps/reports/${id}`).then(() => undefined),
};

export const gpsApi = {
  newRequests: (scope: GpsScope = {}) => api.get<DriverTask[]>("/gps/requests", { params: scope }).then((r) => r.data),
  vehicleOptions: (requestId: number) =>
    api.get<{ customer_has_location: boolean; items: VehicleOption[] }>(`/gps/requests/${requestId}/vehicles`).then((r) => r.data),
  assign: (requestId: number, vehicle_id: number) => api.post<DriverTask>(`/gps/requests/${requestId}/assign`, { vehicle_id }).then((r) => r.data),
  schedule: (day?: string, district_id?: number) => api.get<ScheduleDay>("/gps/schedule", { params: { day, district_id } }).then((r) => r.data),
  scheduleWeek: (from: string, district_id?: number) =>
    api.get<ScheduleWeekDay[]>("/gps/schedule/week", { params: { from, district_id } }).then((r) => r.data),
  saveSchedule: (rows: ScheduleRow[], day?: string, district_id?: number, off?: DayOff[], reason?: string,
    repairs?: DayOff[], repair_close?: DayOff[]) => api.put<ScheduleRow[]>("/gps/schedule", {
    rows: rows.map(({ vehicle_id, driver_id, service, mahallas, mahalla_ids, object_ids }) => ({ vehicle_id, driver_id, service, mahallas,
      mahalla_ids: service === "individual" ? mahalla_ids : [], object_ids })), off, reason, repairs, repair_close }, { params: { day, district_id } })
    .then((r) => r.data),
  // W: yo'l varaqalari; QR — ochiq tekshiruv
  waybills: (day: string, district_id?: number) => api.get<Waybill[]>("/gps/waybills", { params: { day, district_id } }).then((r) => r.data),
  verifyWaybill: (token: string) => api.get<WaybillCheck>(`/gps/waybills/verify/${encodeURIComponent(token)}`).then((r) => r.data),
  // G2: 15 kundan eski kunni ochish (admin), «15 kunni qayta hisoblash»
  scheduleUnlock: (day: string, district_id?: number) => api.post("/gps/schedule/unlock", null, { params: { day, district_id } }).then((r) => r.data),
  recalcState: (district_id?: number) => api.get<RecalcState>("/gps/schedule/recalc", { params: { district_id } }).then((r) => r.data),
  recalc: (district_id?: number) => api.post<RecalcState>("/gps/schedule/recalc", null, { params: { district_id } }).then((r) => r.data),
  // W1: qamrov matritsasi (admin Statistika va dispatch — bir xil)
  bookMatrix: (q: Record<string, string | number | undefined>) => api.get<BookMatrix>("/gps/book/matrix", { params: q }).then((r) => r.data),
  bookWeekKpi: (q: { district_id?: number; region_id?: number }) =>
    api.get<WeekKpi>("/gps/book/week-kpi", { params: q, timeout: 120_000 }).then((r) => r.data),
  bookWeekKpiDetail: (kpi: WeekKpiKey, district_id: number) =>
    api.get<{ kpi: string; from: string; to: string; rows: Record<string, string | number | null>[] }>(`/gps/book/week-kpi/${kpi}`,
      { params: { district_id } }).then((r) => r.data),
  bookAgentMfy: (district: number, q: { month?: string; sheet?: string }) =>
    api.get<AgMfy>(`/gps/book/${district}/agent-mfy`, { params: q, timeout: 120_000 }).then((r) => r.data),
  bookMahalla: (district: number, mahalla: number, day: string) =>
    api.get<CoverageMahalla>(`/gps/book/${district}/mahallas/${mahalla}`, { params: { day } }).then((r) => r.data),
  bookObjects: (district: number, kind: "msp" | "kon", q: Record<string, string | number | undefined>) =>
    api.get<BookObjects>(`/gps/book/${district}/objects`, { params: { ...q, kind } }).then((r) => r.data),
  bookTex: (district: number, q: Record<string, string | number | undefined>) =>
    api.get<BookTex>(`/gps/book/${district}/tex`, { params: q }).then((r) => r.data),
  bookTexLastDay: (district?: number) =>
    api.get<{ day: string | null }>("/gps/book/tex/last-day", { params: { district_id: district } }).then((r) => r.data),
  bookTexKpi: (district: number, q: Record<string, string | number | undefined>) =>
    api.get<TexKpi>(`/gps/book/${district}/tex/kpi`, { params: q }).then((r) => r.data),
  bookTexDetail: (district: number, q: Record<string, string | number | undefined>) =>
    api.get<TexDetail>(`/gps/book/${district}/tex/detail`, { params: q }).then((r) => r.data),
  bookTexTrack: (district: number, vehicle: number, day: string, t0?: number, t1?: number) =>
    api.get<TexTrack>(`/gps/book/${district}/tex/${vehicle}/track`, { params: { day, t0, t1 } }).then((r) => r.data),
  bookTexPoligon: (district: number, vehicle: number, day: string) =>
    api.get<TexPoligon>(`/gps/book/${district}/tex/${vehicle}/poligon`, { params: { day } }).then((r) => r.data),
  bookTexDay: (district: number, vehicle: number, day: string) =>
    api.get<BookTexDay>(`/gps/book/${district}/tex/${vehicle}`, { params: { day } }).then((r) => r.data),
  bookGroups: (district: number, kind: "msp" | "kon", q: Record<string, string | number | undefined>) =>
    api.get<BookGroups>(`/gps/book/${district}/groups`, { params: { ...q, kind } }).then((r) => r.data),
  bookKpis: (keys: string[]) => api.put<{ pinned: string[] }>("/gps/book/kpis", { keys }).then((r) => r.data),
  bookAgentZip: async (q: Record<string, string | number | undefined>) => {
    const r = await api.get<Blob>("/gps/book/agent-export", { params: q, responseType: "blob", timeout: 300_000 });
    const name = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? "qamrov.zip";
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    URL.revokeObjectURL(url);
  },
  // MFY qamrovi va МСП/konteynerlar (PR-E)
  coverage: (day: string, district_id: number) => api.get<CoverageData>("/gps/coverage", { params: { day, district_id } }).then((r) => r.data),
  compare: (day: string) => api.get<GpsCompare>("/gps/compare", { params: { day } }).then((r) => r.data),
  today: (district_id: number) => api.get<GpsToday>("/gps/today", { params: { district_id } }).then((r) => r.data),
  coverageMahalla: (id: number, day: string, district_id: number) =>
    api.get<CoverageMahalla>(`/gps/coverage/mahallas/${id}`, { params: { day, district_id } }).then((r) => r.data),
  coverageExport: async (day: string, district_id: number) => {
    const r = await api.get<Blob>("/gps/coverage/export", { params: { day, district_id }, responseType: "blob", timeout: 120_000 });
    const name = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? "qamrov.xlsx";
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
  texnika: (day: string, district_id: number) => api.get<TexReport>("/gps/texnika", { params: { day, district_id } }).then((r) => r.data),
  texnikaExport: async (day: string, district_id: number) => {
    const r = await api.get<Blob>("/gps/texnika/export", { params: { day, district_id }, responseType: "blob", timeout: 120_000 });
    const name = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? "texnika.xlsx";
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
  setIdle: (vehicle_id: number, stopped: string | null, district_id: number) =>
    api.put(`/gps/texnika/idle/${vehicle_id}`, { stopped }, { params: { district_id } }).then((r) => r.data),
  // T1: to'xtab qolgan texnika — GPS rol rahbari
  idleList: (district_id?: number) => api.get<IdleList>("/gps/idle", { params: { district_id } }).then((r) => r.data),
  idleCreate: (body: { plate: string; district_id: number; model: string | null; firm_id: number | null; stopped: string | null; place: string }) =>
    api.post<{ id: number; plate: string; restored: boolean }>("/gps/idle", body).then((r) => r.data),
  idleRemove: (vehicle_id: number, note: string) => api.post(`/gps/idle/${vehicle_id}/remove`, { note }).then((r) => r.data),
  idleSave: (vehicle_id: number, stopped: string | null, place: string | null) => api.put(`/gps/idle/${vehicle_id}`, { stopped, place }).then((r) => r.data),
  // ogohlantirishlar (PR-G1)
  alerts: (day: string, district_id: number) => api.get<GpsAlertList>("/gps/alerts", { params: { day, district_id } }).then((r) => r.data),
  ackAlert: (id: number, note: string) => api.post<GpsAlertItem>(`/gps/alerts/${id}/ack`, { note }).then((r) => r.data),
  alertReport: (month: string) => api.get<AlertReport>("/gps/alerts/report", { params: { month } }).then((r) => r.data),
  alertReportItems: (params: { month: string; district_id?: number; manager_id?: number; state?: string; q?: string; page: number; page_size: number } & SortQuery) =>
    api.get<{ total: number; items: AlertReportItem[] }>("/gps/alerts/report/items", { params }).then((r) => r.data),
  alertReportExport: (month: string) => api.get<Blob>("/gps/alerts/report/export", { params: { month }, responseType: "blob", timeout: 120_000 }).then((r) => r.data),
  objectsStatus: (day: string, district_id: number) =>
    api.get<ObjectsStatusData>("/gps/objects/status", { params: { day, district_id } }).then((r) => r.data),
  objectsExport: async (kind: "msp" | "kon", day: string, district_id: number) => {
    const r = await api.get<Blob>("/gps/objects/export", { params: { kind, day, district_id }, responseType: "blob", timeout: 120_000 });
    const name = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? `${kind}.xlsx`;
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
  // mahalla guruhlari (PR-E1)
  createMahallaGroup: (body: { name: string; mahalla_ids: number[] }, district_id: number) =>
    api.post<MahallaGroup>("/gps/mahalla-groups", body, { params: { district_id } }).then((r) => r.data),
  updateMahallaGroup: (id: number, body: { name: string; mahalla_ids: number[] }, district_id: number) =>
    api.put<MahallaGroup>(`/gps/mahalla-groups/${id}`, body, { params: { district_id } }).then((r) => r.data),
  deleteMahallaGroup: (id: number, district_id: number) =>
    api.delete(`/gps/mahalla-groups/${id}`, { params: { district_id } }).then((r) => r.data),
  copySchedule: (from_day: string, district_id?: number) =>
    api.post<ScheduleRow[]>("/gps/schedule/copy", null, { params: { from_day, district_id } }).then((r) => r.data),
  // ТЕХ СВОДКА importi (PR-D): avval tekshirish, keyin tanlangan kunlar
  svodkaPreview: (file: File, district_id: number) => {
    const fd = new FormData(); fd.append("file", file);
    return api.post<SvodkaPreview>("/gps/schedule/import/preview", fd, { params: { district_id }, timeout: 120_000 }).then((r) => r.data);
  },
  /** ТЕХ СВОДКА'da topilmagan raqam → GPS'siz mashina; tumandagi bog'lanmagan qatorlar (o'tgan kunlar ham) bog'lanadi */
  unmatchedAddVehicle: (district_id: number, raw_plate: string) =>
    api.post<{ vehicle_id: number; plate: string; created: boolean; linked: number }>("/gps/schedule/unmatched/add-vehicle",
      { raw_plate }, { params: { district_id } }).then((r) => r.data),
  svodkaApply: (file: File, days: string[], replace: boolean, district_id: number, reason?: string) => {
    const fd = new FormData(); fd.append("file", file); fd.append("days", days.join(",")); fd.append("replace", String(replace));
    if (reason) fd.append("reason", reason);
    return api.post<{ written: { day: string; rows: number }[]; skipped_existing: string[] }>("/gps/schedule/import/apply", fd,
      { params: { district_id }, timeout: 120_000 }).then((r) => r.data);
  },
  // Jonli xarita (PR-C)
  districts: () => api.get<{ id: number; name: string }[]>("/gps/districts").then((r) => r.data),
  live: (scope: GpsScope) => api.get<LiveData>("/gps/live", { params: scope }).then((r) => r.data),
  /** Hajmi katta — server ETag beradi, brauzer keshi o'zgarmagan bo'lsa qayta yuklamaydi */
  map: (scope: GpsScope) => api.get<MapLayers>("/gps/map", { params: scope }).then((r) => r.data),
  track: (vehicle_id: number, day?: string) => api.get<VehicleTrackDay>(`/gps/vehicles/${vehicle_id}/track`, { params: { day } }).then((r) => r.data),
  /** «Mening mashinalarim» — doira bo'yicha, sahifa 1 dan */
  vehicles: (params: { region_id?: number; district_id?: number; q?: string; status?: FleetStatus; firm?: number; passport?: "missing"; active?: boolean; account?: string; ids?: boolean; page?: number; page_size?: number } & SortQuery) =>
    api.get<FleetList>("/gps/vehicles", { params }).then((r) => r.data),
  /** «Mening mashinalarim» — yil boshidan jami */
  vehiclesYear: (params: { year?: number; district_id?: number }) => api.get<FleetYearData>("/gps/vehicles/year", { params }).then((r) => r.data),
  vehiclesYearExport: async (params: { year?: number; district_id?: number }) => {
    const r = await api.get<Blob>("/gps/vehicles/year/export", { params, responseType: "blob", timeout: 120_000 });
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? "texnika.xlsx";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
  /** GPS o'rnatilmagan mashina (GPS xodimi — o'z tumani, admin) */
  addNoGps: (body: { plate: string; district_id: number; model?: string | null }) =>
    api.post<{ id: number; plate: string }>("/gps/vehicles", body).then((r) => r.data),
  vehicleFlags: (id: number, body: { no_gps?: boolean; is_active?: boolean }) =>
    api.patch<{ id: number; no_gps: boolean; is_active: boolean }>(`/gps/vehicles/${id}`, body).then((r) => r.data),
};

export const authApi = {
  closed: () => api.get<ClosedMap>("/auth/closed").then((r) => r.data),
  login: (username: string, password: string) => api.post<User & Partial<Tokens>>("/auth/login", { username, password }).then((r) => {
    saveTokens(r.data);
    const { access_token: _a, refresh_token: _r, ...user } = r.data;
    return user as User;
  }),
  /** Admin 2FA: login `mfa_required` xatosi (details.mode, details.mfa_token) dan keyin */
  mfaSetup: (mfa_token: string) =>
    api.post<{ secret: string; uri: string; qr_svg: string }>("/auth/2fa/setup", { mfa_token }).then((r) => r.data),
  mfaEnable: (mfa_token: string, code: string) =>
    api.post<User & Partial<Tokens> & { backup_codes: string[] }>("/auth/2fa/enable", { mfa_token, code }).then((r) => {
      saveTokens(r.data);
      const { access_token: _a, refresh_token: _r, backup_codes, ...user } = r.data;
      return { user: user as User, backup_codes };
    }),
  mfaVerify: (mfa_token: string, code: string) => api.post<User & Partial<Tokens>>("/auth/2fa/verify", { mfa_token, code }).then((r) => {
    saveTokens(r.data);
    const { access_token: _a, refresh_token: _r, ...user } = r.data;
    return user as User;
  }),
  me: () => api.get<User>("/auth/me").then((r) => r.data),
  logout: () => api.post("/auth/logout").finally(() => { clearTokens(); closeSocket(); }),
  changePassword: (current_password: string, new_password: string) =>
    api.post<User>("/auth/change-password", { current_password, new_password }).then((r) => r.data),
};

export type UserCreate = { username: string; full_name: string; phone?: string | null; role: Role; district_id?: number | null;
  district_ids?: number[]; language?: string; password: string ; is_head?: boolean };
export type UserPatch = Partial<Pick<AdminUser, "full_name" | "phone" | "role" | "district_id" | "district_ids" | "language" | "is_active" | "is_head">>;
type Settings = { gps_radius_m: number; districts: DistrictRadius[] };

/** R2a: rol rahbari «Boshqaruv» — o'z roli xodimlari va jurnal */
type HeadStaffBody = { username?: string; full_name?: string; phone?: string | null; password?: string; district_id?: number | null;
  district_ids?: number[]; is_active?: boolean };
export const headApi = {
  staff: () => api.get<AdminUser[]>("/head/staff").then((r) => r.data),
  create: (body: HeadStaffBody) => api.post<AdminUser>("/head/staff", body).then((r) => r.data),
  update: (id: number, body: HeadStaffBody) => api.patch<AdminUser>(`/head/staff/${id}`, body).then((r) => r.data),
  resetPassword: (id: number, password: string) => api.post<AdminUser>(`/head/staff/${id}/reset-password`, { password }).then((r) => r.data),
  access: (id: number) => api.get<{ user_id: number; permissions: string[]; template: string[] }>(`/head/staff/${id}/access`).then((r) => r.data),
  setAccess: (id: number, permissions: string[]) => api.put(`/head/staff/${id}/access`, { permissions }).then((r) => r.data),
  journal: (params: { page: number; limit: number; q?: string } & SortQuery) => api.get<HeadJournal>("/head/journal", { params }).then((r) => r.data),
  districts: () => api.get<{ id: number; name: string }[]>("/head/districts").then((r) => r.data),
  functions: () => api.get<HeadFunction[]>("/head/functions").then((r) => r.data),
  closeFn: (key: string, district_ids: number[], reason: string) => api.put<HeadFunction[]>(`/head/functions/${key}`, { district_ids, reason }).then((r) => r.data),
  openFn: (key: string, reason: string) => api.post<HeadFunction[]>(`/head/functions/${key}/open`, { reason }).then((r) => r.data),
  // T: yuridik bo'lim rahbari — tumanni tozalash (noto'g'ri import)
  cleanup: (body: { district_ids: number[]; dry_run: boolean; reason?: string; confirm?: string }) =>
    api.post<HeadCleanup>("/head/cleanup", body, { timeout: 180_000 }).then((r) => r.data),
};

export const adminApi = {
  users: () => api.get<AdminUser[]>("/admin/users").then((r) => r.data),
  createUser: (body: UserCreate) => api.post<AdminUser>("/admin/users", body).then((r) => r.data),
  updateUser: (id: number, body: UserPatch) => api.patch<AdminUser>(`/admin/users/${id}`, body).then((r) => r.data),
  resetPassword: (id: number, password: string) => api.post<AdminUser>(`/admin/users/${id}/reset-password`, { password }).then((r) => r.data),
  reset2fa: (id: number, reason: string) => api.post<AdminUser>(`/admin/users/${id}/reset-2fa`, { reason }).then((r) => r.data),
  regions: () => api.get<Region[]>("/admin/regions").then((r) => r.data),
  districts: () => api.get<District[]>("/admin/districts").then((r) => r.data),
  createDistrict: (name: string, region_id: number) => api.post<District>("/admin/districts", { name, region_id }).then((r) => r.data),
  updateDistrict: (id: number, body: Partial<Pick<District, "name" | "is_active">>) => api.patch<District>(`/admin/districts/${id}`, body).then((r) => r.data),
  vehicles: () => api.get<AdminVehicle[]>("/admin/vehicles").then((r) => r.data),
  createVehicle: (body: { plate: string; model?: string | null; district_id: number }) => api.post<AdminVehicle>("/admin/vehicles", body).then((r) => r.data),
  updateVehicle: (id: number, body: Partial<Omit<AdminVehicle, "id">>) => api.patch<AdminVehicle>(`/admin/vehicles/${id}`, body).then((r) => r.data),
  settings: () => api.get<Settings>("/admin/settings").then((r) => r.data),
  saveSettings: (gps_radius_m: number) => api.put<Settings>("/admin/settings", { gps_radius_m }).then((r) => r.data),
  saveDistrictRadius: (id: number, gps_radius_m: number | null) => api.put<Settings>(`/admin/districts/${id}/radius`, { gps_radius_m }).then((r) => r.data),
  setPrintMode: (id: number, manual: boolean) => api.put<Settings>(`/admin/districts/${id}/print-mode`, { manual }).then((r) => r.data),
  approveUser: (id: number) => api.post<AdminUser>(`/admin/users/${id}/approve`).then((r) => r.data),
  rejectUser: (id: number) => api.post<AdminUser>(`/admin/users/${id}/reject`).then((r) => r.data),
  permissionCatalog: () => api.get<{ modules: Record<string, string[]> }>("/admin/permissions/catalog").then((r) => r.data),
  access: (id: number) => api.get<Access>(`/admin/users/${id}/access`).then((r) => r.data),
  saveAccess: (id: number, body: { permissions: string[]; district_ids?: number[] }) =>
    api.put<Access>(`/admin/users/${id}/access`, body).then((r) => r.data),
};

export const driverApi = {
  today: () => api.get<{ day: string; vehicle: { id: number; plate: string; model: string | null } | null; service: Service | null }>(
    "/driver/today").then((r) => r.data),
  done: () => api.get<DriverTask[]>("/driver/done").then((r) => r.data),
  tasks: () => api.get<DriverTask[]>("/driver/tasks").then((r) => r.data),
  enroute: (id: number) => api.post<DriverTask>(`/driver/requests/${id}/enroute`).then((r) => r.data),
  upload: (id: number, kind: FileKind, file: Blob, coords?: Coords | null) => {
    const fd = new FormData();
    fd.append("kind", kind);
    fd.append("file", file, `${kind}.${file.type === "image/png" ? "png" : "jpg"}`);
    if (coords) {
      fd.append("lat", String(coords.lat));
      fd.append("lng", String(coords.lng));
      if (coords.accuracy != null) fd.append("accuracy", String(coords.accuracy));
    }
    return api.post(`/driver/requests/${id}/files`, fd).then((r) => r.data);
  },
  location: (c: Coords) => api.post("/driver/location", { lat: c.lat, lng: c.lng, accuracy_m: c.accuracy }),
  complete: (id: number, body: { containers: number; volume_m3: number; note: string; lat: number; lng: number }) =>
    api.post<CompleteResult>(`/driver/requests/${id}/complete`, body).then((r) => r.data),
  fail: (id: number, reason: FailReason, note?: string) =>
    api.post<DriverTask>(`/driver/requests/${id}/fail`, { reason, note }).then((r) => r.data),
};

export type CustomerQuery = { district_id?: number; q?: string; incomplete?: boolean; location?: LocationStatus; kind?: CustomerKind; limit?: number; offset?: number };
export type CustomerFields = { name: string; district_id: number; stir?: string | null; director?: string | null; phone?: string | null; address?: string | null; activity_type?: string | null };
export type ContractCreate = { number: string; type: ContractType; signed_on?: string | null; price?: number | null; valid_from: string; valid_to: string };

export const customersApi = {
  search: (params: CustomerQuery & SortQuery) => api.get<{ items: CustomerListItem[]; total: number }>("/customers", { params }).then((r) => r.data),
  get: (id: number) => api.get<CustomerDetail>(`/customers/${id}`).then((r) => r.data),
  create: (body: CustomerFields) => api.post<CustomerDetail>("/customers", body).then((r) => r.data),
  update: (id: number, body: Partial<Omit<CustomerFields, "district_id">>) => api.patch<CustomerDetail>(`/customers/${id}`, body).then((r) => r.data),
  photos: (id: number) => api.get<CustomerPhoto[]>(`/customers/${id}/photos`).then((r) => r.data),
  photoBlob: (id: number, photoId: number) => api.get<Blob>(`/customers/${id}/photos/${photoId}`, { responseType: "blob" }).then((r) => r.data),
  photoAdd: (id: number, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return api.post<CustomerPhoto>(`/customers/${id}/photos`, fd, { timeout: 120_000 }).then((r) => r.data);
  },
  photoRemove: (id: number, photoId: number) => api.delete(`/customers/${id}/photos/${photoId}`),
  addContact: (id: number, body: { name?: string | null; phone: string }) => api.post<CustomerDetail>(`/customers/${id}/contacts`, body).then((r) => r.data),
  addContract: (id: number, body: ContractCreate) => api.post<CustomerDetail>(`/customers/${id}/contracts`, body).then((r) => r.data),
  confirmLocation: (id: number, coords?: { lat: number; lng: number }) =>
    api.post<CustomerDetail>(`/customers/${id}/location/confirm`, coords ?? {}).then((r) => r.data),
  importFile: (file: File, dryRun: boolean) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    return api.post<ImportResult>("/admin/import/customers", fd, { params: { dry_run: dryRun }, timeout: 180_000 }).then((r) => r.data);
  },
  batches: () => api.get<ImportBatch[]>("/admin/import/batches").then((r) => r.data),
};

export type SituationQuery = { level?: SituationLevel; kind?: string; district_id?: number; date_from?: string; date_to?: string;
  unread?: boolean; limit?: number; offset?: number };

export const situationApi = {
  list: (params: SituationQuery & SortQuery & { q?: string }) =>
    api.get<{ items: SituationEvent[]; total: number; unread: number; last_read_id: number }>("/situation", { params }).then((r) => r.data),
  unread: () => api.get<{ unread: number }>("/situation/unread").then((r) => r.data),
  markRead: (up_to_id?: number) => api.post<{ unread: number; last_read_id: number }>("/situation/read", { up_to_id }).then((r) => r.data),
  exportFile: (params: { kind?: string; level?: string; district_id?: number; date_from?: string; date_to?: string }) =>
    api.get<Blob>("/situation/export", { params, responseType: "blob", timeout: 120_000 }).then((r) => r.data),
};

export type OrderFields = { waste_type: WasteType; volume_estimate?: number | null; preferred_time?: string | null; note?: string | null;
  caller_name?: string | null; caller_phone?: string | null; source: RequestSource };
export type AppealCreate = OrderFields & { district_id: number; org_name: string; stir?: string | null; address?: string | null; activity_type?: string | null };

export const requestsApi = {
  detail: (id: number) => api.get<RequestDetail>(`/requests/${id}`).then((r) => r.data),
  markSeen: (request_ids: number[]) => api.post("/requests/seen", { request_ids }),
  summary: (hours: number, district_id?: number) => api.get<{ hours: number; red: number; black: number; yellow: number; green: number }>(
    "/requests-summary", { params: { hours, district_id } }).then((r) => r.data),
  list: (params: { hours?: number; stage?: "red" | "black" | "yellow" | "green"; mine?: boolean; overdue?: boolean; repeat?: boolean; status?: string; district_id?: number; waste_type?: string;
    date_from?: string; date_to?: string; q?: string; limit?: number; offset?: number } & SortQuery) =>
    api.get<{ items: RequestItem[]; total: number }>("/requests", { params }).then((r) => r.data),
  openFor: (customer_id: number) => api.get<RequestItem[]>("/requests/open", { params: { customer_id } }).then((r) => r.data),
  create: (body: OrderFields & { customer_id: number; confirm_repeat?: boolean }) => api.post<RequestItem>("/requests", body).then((r) => r.data),
  cancel: (id: number, reason: string) => api.post<RequestItem>(`/requests/${id}/cancel`, { reason }).then((r) => r.data),
};

export const appealsApi = {
  list: (params: { status?: string; mine?: boolean }) => api.get<Appeal[]>("/appeals", { params }).then((r) => r.data),
  create: (body: AppealCreate) => api.post<Appeal>("/appeals", body).then((r) => r.data),
  newCompany: (body: { phone: string; stir: string; contact_name: string; district_id: number | null }) =>
    api.post<Appeal>("/appeals/new-company", body).then((r) => r.data),
  accept: (id: number, body: { customer: CustomerFields; contract?: ContractCreate | null }) =>
    api.post<Appeal>(`/appeals/${id}/accept`, body).then((r) => r.data),
  reject: (id: number, reason: string) => api.post<Appeal>(`/appeals/${id}/reject`, { reason }).then((r) => r.data),
};

export type StatPeriod = "today" | "month" | "last10" | "last5";
export type StatMetric = "received" | "repeat" | "pending" | "overdue" | "done" | "not_done";
export interface StatDetail {
  period: StatPeriod; metric: StatMetric; since: string; value: number; granularity: "hour" | "day";
  series: { label: string; date?: string; value: number }[];
  composition: { key: string; value: number }[];
  histogram: { bucket: string; value: number }[];
  districts: { district_id: number; name: string; value: number }[];
}

/** Korxona turlari (2026-12-12) — faqat admin. */
export const businessTypesApi = {
  list: () => api.get<BusinessTypesData>("/settings/business-types").then((r) => r.data),
  create: (b: BusinessTypeIn) => api.post<BusinessTypesData>("/settings/business-types", b).then((r) => r.data),
  update: (id: number, b: BusinessTypeIn) => api.put<BusinessTypesData>(`/settings/business-types/${id}`, b).then((r) => r.data),
  remove: (id: number) => api.delete<BusinessTypesData>(`/settings/business-types/${id}`).then((r) => r.data),
  order: (ids: number[]) => api.put<BusinessTypesData>("/settings/business-types/order", { ids }).then((r) => r.data),
  reset: () => api.post<BusinessTypesData>("/settings/business-types/reset").then((r) => r.data),
};

/** Statistika — mavzular (wireframe v3). */
export interface StatQuery { period: StatPeriod3; from?: string; to?: string; district_id?: number }
// Korxonalar reestri (S1c) — faqat admin; katta fayl, uzoq kutish
const REG_TIMEOUT = 300_000;
export const registryApi = {
  overview: () => api.get<{ districts: RegDistrict[] }>("/registry").then((r) => r.data.districts),
  batches: (district_id?: number) => api.get<RegBatch[]>("/registry/batches", { params: district_id ? { district_id } : {} }).then((r) => r.data),
  preview: (file: File, mapping?: Record<string, RegMapping>) => {
    const fd = new FormData(); fd.append("file", file);
    if (mapping && Object.keys(mapping).length) fd.append("mapping", JSON.stringify(mapping));
    return api.post<RegPreview>("/registry/preview", fd, { timeout: REG_TIMEOUT }).then((r) => r.data);
  },
  import: (file: File, assign: { sheet: number; district_id: number; mode: "merge" | "replace" }[], mapping?: Record<string, RegMapping>) => {
    const fd = new FormData(); fd.append("file", file); fd.append("assign", JSON.stringify(assign));
    if (mapping && Object.keys(mapping).length) fd.append("mapping", JSON.stringify(mapping));
    return api.post<{ batches: RegBatch[]; skipped_other: number }>("/registry/import", fd, { timeout: REG_TIMEOUT }).then((r) => r.data);
  },
  // R4: yuklamani o'chirish, boshqa tuman qatorlarini o'z tumaniga, tuman SOATO kodi
  deleteBatch: (id: number) => api.delete<{ id: number; deleted_rows: number }>(`/registry/batches/${id}`, { timeout: REG_TIMEOUT }).then((r) => r.data),
  moveForeign: (district_id: number) => api.post<{ moved: number; dropped: number }>(`/registry/districts/${district_id}/move-foreign`, null, { timeout: REG_TIMEOUT }).then((r) => r.data),
  setSoato: (district_id: number, soato: string | null) => api.put(`/registry/districts/${district_id}/soato`, { soato }).then((r) => r.data),
};

export const topicsApi = {
  list: () => api.get<StatOverview>("/stats/topics").then((r) => r.data),
  /** Shartnomalar v4 (services/stats_ctr) */
  ctrEntered: (q: { day?: string; week?: string; month?: string; year?: string; district_id?: number }) =>
    api.get<{ day: CtrCard; week: CtrCard; month: CtrCard; year: CtrCard }>("/stats/topics/ctr/entered", { params: q }).then((r) => r.data),
  ctrEnteredDrill: (q: { kind: CtrKind; value?: string; district_id?: number; region_id?: number; staff_id?: number; limit?: number; offset?: number; q?: string; sort?: string; desc?: boolean }) =>
    api.get<CtrEnteredDrill>("/stats/topics/ctr/entered/drill", { params: q }).then((r) => r.data),
  ctrRegistry: (id: number) => api.get<CtrRegistry>(`/stats/topics/ctr/registry/${id}`).then((r) => r.data),
  ctrTypes: (q: { district_id?: number; region_id?: number }) => api.get<CtrTypes>("/stats/topics/ctr/types", { params: q }).then((r) => r.data),
  ctrTypeList: (q: { district_id: number; type_id: number; status: "none" | "process" | "signed"; limit?: number; offset?: number; q?: string; sort?: string; desc?: boolean }) =>
    api.get<CtrTypeList>("/stats/topics/ctr/types/list", { params: q }).then((r) => r.data),
  ctrSum: (q: StatQuery & { mode: "signed" | "process"; month?: string }) => api.get<CtrSum>("/stats/topics/ctr/sum", { params: q }).then((r) => r.data),
  ctrFunnel: (q: StatQuery) => api.get<CtrFunnel>("/stats/topics/ctr/funnel", { params: q }).then((r) => r.data),
  /** Qamrov: tepadagi KPI kartalari (har foydalanuvchiga, har tabga) */
  covKpis: (sub: StatCovSub, keys: string[]) => api.put<StatOverview>("/stats/topics/kpis", { sub, keys }).then((r) => r.data),
  order: (kind: "topics" | "roles", keys: StatTopic[]) =>
    api.put<{ topics: { key: StatTopic; ready: boolean }[]; roles: { key: StatTopic; ready: boolean }[] }>("/stats/topics/order", { kind, keys }).then((r) => r.data),
  get: (key: StatTopic, q: StatQuery) => api.get<StatTopicData>(`/stats/topics/${key}`, { params: q }).then((r) => r.data),
  uncovered: (q: { district_id?: number; region_id?: number; sector?: number; section?: string }) =>
    api.get<StatUncovered>("/stats/topics/ctr/uncovered", { params: q }).then((r) => r.data),
  drill: (key: StatTopic, q: StatQuery & { district_id: number; staff_id?: number; sub?: string }) =>
    api.get<StatDrill>(`/stats/topics/${key}/drill`, { params: q }).then((r) => r.data),
  /** S6a: MFY qamrovi — agent varaqlari (sheet: hourly | hafta dushanbasi) */
  agentMfy: (q: { district_id: number; month?: string; sheet?: string }) =>
    api.get<AgMfy>("/stats/topics/cov/agent/mfy", { params: q, timeout: 120_000 }).then((r) => r.data),
  /** Windows agenti formatidagi oylik fayl: Texnika — bitta xlsx, Qamrov — zip (doiradagi barcha tumanlar). */
  agentExport: (q: StatQuery, key: "tex" | "cov" = "tex") => topicsApi.export(key, q, `/stats/topics/${key}/agent-export`),
  export: async (key: StatTopic, q: StatQuery, path?: string) => {
    const r = await api.get<Blob>(path ?? `/stats/topics/${key}/export`, { params: q, responseType: "blob", timeout: 300_000 });
    const name = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? `statistika-${key}.xlsx`;
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};

export const statsApi = {
  summary: (period: StatPeriod) => api.get<Stats>("/stats/summary", { params: { period } }).then((r) => r.data),
  detail: (period: StatPeriod, metric: StatMetric) => api.get<StatDetail>("/stats/detail", { params: { period, metric } }).then((r) => r.data),
  /** Fayl sifatida yuklab olish (tab sessiyasida ham token bilan) */
  export: async (period: StatPeriod, metric: StatMetric, format: "xlsx" | "pdf") => {
    const r = await api.get<Blob>("/stats/export", { params: { period, metric, format }, responseType: "blob", timeout: 120_000 });
    const name = /filename="([^"]+)"/.exec(r.headers["content-disposition"] ?? "")?.[1] ?? `statistika.${format}`;
    const url = URL.createObjectURL(r.data);
    const a = document.createElement("a");
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};

export const ordersApi = {
  paper: (id: number) => api.get<OrderPaper>(`/order-forms/${id}`).then((r) => r.data),
  /** PDF faqat chop etish uchun (maxfiy kod shu faylda) — ekranda ko'rsatilmaydi */
  print: (id: number) => api.post<Blob>(`/order-forms/${id}/print`, null, { responseType: "blob", timeout: 60_000 }).then((r) => r.data),
  allowReprint: (id: number) => api.post<OrderFormBrief>(`/order-forms/${id}/allow-reprint`).then((r) => r.data),
  confirmPrint: (id: number) => api.post<{ request_id: number; status: string; form: OrderFormBrief }>(`/order-forms/${id}/confirm-print`).then((r) => r.data),
  unlock: (id: number) => api.post<OrderFormBrief>(`/order-forms/${id}/unlock`).then((r) => r.data),
  uploadScan: (id: number, file: File) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    return api.post<OrderFormBrief>(`/order-forms/${id}/scan`, fd, { timeout: 60_000 }).then((r) => r.data);
  },
  scan: (id: number) => api.get<Blob>(`/order-forms/${id}/scan`, { responseType: "blob" }).then((r) => r.data),
  verify: (id: number, code: string) => api.post<OrderPaper>(`/order-forms/${id}/verify`, { code }).then((r) => r.data),
  close: (id: number, volume_m3: number, waste_kind: "solid" | "liquid") =>
    api.post<RequestItem>(`/order-forms/${id}/close`, { volume_m3, waste_kind }).then((r) => r.data),
};

export type NewPeriod = "d7" | "d15" | "m1" | "m6" | "y1";
export const accountingApi = {
  companies: (q?: string, district_id?: number) => api.get<{ total_contracted: number; total: number; items: CompanyRow[];
    sum: { debit: number; credit: number; volume_m3: number } }>("/accounting/companies", { params: { q, district_id } }).then((r) => r.data),
  newContracts: (district_id?: number) => api.get<{ today: string; periods: { key: NewPeriod; days: number; since: string; count: number }[];
    districts: ({ district_id: number; name: string } & Record<NewPeriod, number>)[] }>("/accounting/new-contracts", { params: { district_id } })
    .then((r) => r.data),
  compare: (id: number, a: [string, string], b: [string, string]) => api.get<CompanyCompare>(`/accounting/companies/${id}/compare`,
    { params: { a_from: a[0], a_to: a[1], b_from: b[0], b_to: b[1] } }).then((r) => r.data),
  green: (id: number) => api.get<{ customer: CompanyCompare["customer"]; items: GreenItem[]; total_m3: number; count: number }>(
    `/accounting/companies/${id}/green`).then((r) => r.data),
  payments: (params: { q?: string; date_from?: string; date_to?: string; customer_id?: number; limit?: number; offset?: number } & SortQuery) =>
    api.get<{ items: PaymentItem[]; total: number; sum: number }>("/accounting/payments", { params }).then((r) => r.data),
  /** force — takror ogohlantirishidan keyin «Baribir saqlash» */
  addPayment: (body: { customer_id: number; paid_on: string; amount: number; doc_no?: string | null; note?: string | null; force?: boolean }) =>
    api.post<PaymentItem>("/accounting/payments", body).then((r) => r.data),
  cancelPayment: (id: number, reason: string) => api.post<PaymentItem>(`/accounting/payments/${id}/cancel`, { reason }).then((r) => r.data),
  /** include — yozilishi kerak bo'lgan ehtimoliy takror qatorlari */
  importPayments: (file: File, dry_run: boolean, include: number[] = []) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    return api.post<PaymentImportResult>("/accounting/payments/import", fd,
      { params: { dry_run, include: include.join(",") || undefined }, timeout: 120_000 }).then((r) => r.data);
  },
  orderForms: (month: string, district_id?: number, customer_id?: number) => api.get<{ month: string; items: MonthForm[];
    customers: MonthFormCustomer[]; total: number; count: number; pending: number }>("/accounting/order-forms", { params: { month, district_id, customer_id } })
    .then((r) => r.data),
  invoices: (month: string, district_id?: number) => api.get<{ month: string; items: InvoiceItem[]; total: number; drafts: number; sent: number }>(
    "/accounting/invoices", { params: { month, district_id } }).then((r) => r.data),
  generateInvoices: (month: string) => api.post<{ created: number; updated: number; skipped_sent: number; pending_forms: number }>("/accounting/invoices/generate", null,
    { params: { month }, timeout: 120_000 }).then((r) => r.data),
  sendInvoices: (month: string) => api.post<{ sent: number; no_phone: number; no_provider: number; total: number }>("/accounting/invoices/send", null,
    { params: { month }, timeout: 120_000 }).then((r) => r.data),
  /** Telefoni yo'q korxona: PDF qo'lda topshirildi — raqam beriladi, faktura qulflanadi */
  markInvoiceSent: (id: number) => api.post<InvoiceItem>(`/accounting/invoices/${id}/mark-sent`).then((r) => r.data),
  invoicePdf: (id: number) => api.get<Blob>(`/accounting/invoices/${id}/pdf`, { responseType: "blob", timeout: 60_000 }).then((r) => r.data),
};

export const tplApi = {
  list: () => api.get<TplList>("/admin/contract-templates").then((r) => r.data),
  version: (id: number) => api.get<TplVersion>(`/admin/contract-templates/versions/${id}`).then((r) => r.data),
  create: (body: { provider_id: number | null; kind: string; name: string }) => api.post<{ id: number }>("/admin/contract-templates", body).then((r) => r.data),
  save: (id: number, blocks: TplBlock[], note: string) =>
    api.post<{ id: number; version: number }>(`/admin/contract-templates/${id}/versions`, { blocks, note }).then((r) => r.data),
  activate: (id: number, vid: number) => api.post(`/admin/contract-templates/${id}/versions/${vid}/activate`),
  /** Ko'rib chiqish — namuna ma'lumot bilan PDF (yangi oynada). */
  preview: async (blocks: TplBlock[]) => {
    const r = await api.post<Blob>("/admin/contract-templates/preview", { blocks }, { responseType: "blob", timeout: 60_000 });
    const url = URL.createObjectURL(r.data);
    window.open(url, "_blank");
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  },
};

export const providersApi = {
  list: () => api.get<ProviderReq[]>("/admin/providers").then((r) => r.data),
  save: (id: number, body: Partial<ProviderReq>) => api.put<ProviderReq>(`/admin/providers/${id}`, body).then((r) => r.data),
};

/** J2: Excel import shabloni — yuridik shaxslar yoki o'zini o'zi band qilganlar. */
export type ImportKind = "legal" | "self_employed";

export const contractsApi = {
  check: (body: ContractDraft, id?: number) => api.post<ContractCheck>(id ? `/contracts/${id}/check` : "/contracts/check", body).then((r) => r.data),
  create: (body: ContractDraft) => api.post<ContractItem>("/contracts", body).then((r) => r.data),
  start: (customer_id: number, appeal_id?: number) => api.post<ContractItem>("/contracts/start", { customer_id, appeal_id: appeal_id ?? null }).then((r) => r.data),
  /** STIR bo'yicha korxona va amaldagi shartnoma (bo'lsa — qo'shimcha shartnoma taklifi). */
  lookup: (stir: string) => api.get<StirLookup>("/contracts/lookup", { params: { stir } }).then((r) => r.data),
  /** Mavjud kontragent: qo'shimcha shartnoma (buxgalterga), yangi filial yoki manzil (GPS'ga) so'rovi. */
  branch: (body: { stir: string; district_id: number; name: string; address?: string | null; phone?: string | null }) =>
    api.post<{ id: number; name: string; district_id: number; code: string; parent_id: number }>("/contracts/branch", body).then((r) => r.data),
  request: (body: { stir: string; kind: "amendment" | "address"; note?: string | null }) =>
    api.post<{ id: number }>("/contracts/requests", body).then((r) => r.data),
  /** Kontragent → korxona: STIR bazada bo'lsa o'sha, aks holda yangi korxona. */
  counterparty: (body: { stir?: string | null; pinfl?: string | null; name: string; district_id: number; phone?: string | null }) =>
    api.post<{ id: number; name: string; district_id: number; code: string }>("/contracts/counterparty", body).then((r) => r.data),
  /** Mavjud shartnoma kiritishda tanlangan korxona rekvizitlari (filialda — bosh tashkilotniki + filial manzili) */
  requisites: (customerId: number) => api.get<Record<string, unknown>>(`/contracts/requisites/${customerId}`).then((r) => r.data),
  /** Mavjud shartnomalar uchun filial va bozor (2026-12-21): shartnoma o'zgarmaydi, izoh ≥10 */
  linkSite: (customerId: number, site_id: number | null, note: string) =>
    api.post<{ id: number; site_id: number | null; location_status: string }>(`/contracts/customers/${customerId}/site`, { site_id, note }).then((r) => r.data),
  /** T1c: bozor shartnomasi — belgilash / bekor qilish, CRM'da yo'q tashkilotni qo'shish */
  openMarket: (customerId: number, site_id: number | null) => api.post<{ id: number; status: string }>(`/contracts/customers/${customerId}/market`, { site_id }).then((r) => r.data),
  closeMarket: (customerId: number, note: string) => api.post(`/contracts/customers/${customerId}/market/undo`, { note }).then((r) => r.data),
  addMarketMember: (body: { site_id: number; name: string; stir: string | null; phone: string | null; note: string }) =>
    api.post<{ id: number }>("/contracts/customers/market-member", body).then((r) => r.data),
  linkParent: (customerId: number, stir: string | null, note: string) =>
    api.post<{ id: number; parent_id: number | null }>(`/contracts/customers/${customerId}/parent`, { stir, note }).then((r) => r.data),
  head: (stir: string) => api.get<{ id: number; name: string; district_id: number; is_branch: boolean }>("/contracts/head", { params: { stir } }).then((r) => r.data),
  siteCandidates: (siteId: number, q?: string) => api.get<SiteCandidate[]>(`/contracts/sites/${siteId}/candidates`, { params: { q: q || undefined } }).then((r) => r.data),
  saveDraft: (id: number, body: ContractDraft) => api.put<ContractItem>(`/contracts/${id}/draft`, body).then((r) => r.data),
  createExisting: (body: ContractDraft) => api.post<ContractItem>("/contracts/existing", body).then((r) => r.data),
  existingTemplate: (kind: ImportKind = "legal") => api.get<Blob>("/contracts/existing/template", { params: { kind }, responseType: "blob" }).then((r) => r.data),
  /** I: noto'g'ri tumanga tushgan import shartnomalari — to'g'rilangan Excel bo'yicha ko'chirish. */
  fixDistricts: (file: File, dry_run: boolean, reason?: string) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    if (reason) fd.append("reason", reason);
    return api.post<FixDistrictsResult>("/contracts/existing/fix-districts", fd, { params: { dry_run }, timeout: 180_000 }).then((r) => r.data);
  },
  importExisting: (file: File, dry_run: boolean, kind: ImportKind = "legal") => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    return api.post<ExistingImportResult>("/contracts/existing/import", fd, { params: { dry_run, kind }, timeout: 180_000 }).then((r) => r.data);
  },
  uploadScan: (id: number, file: File) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    return api.post<ContractItem>(`/contracts/${id}/scan-upload`, fd, { timeout: 60_000 }).then((r) => r.data);
  },
  update: (id: number, body: ContractDraft) => api.put<ContractItem>(`/contracts/${id}`, body).then((r) => r.data),
  remove: (id: number, reason: string) => api.post(`/contracts/${id}/delete`, { reason }),
  get: (id: number) => api.get<ContractItem>(`/contracts/${id}`).then((r) => r.data),
  list: (params: ContractListQuery & { status?: string; cat?: string; period?: string; from?: string; to?: string; limit?: number; offset?: number;
    sort?: string; desc?: boolean; oked?: string }) =>
    api.get<{ items: ContractItem[]; total: number }>("/contracts", { params }).then((r) => r.data),
  oked: (params: ContractListQuery & { q: string }) => api.get<OkedSuggest>("/contracts/oked", { params }).then((r) => r.data),
  /** S8: panel — toifalar soni (davrda kiritilganlar) va joriy hafta / oy / yil. */
  kpis: (params: ContractListQuery & { period: string; from?: string; to?: string; oked?: string }) =>
    api.get<{ from: string; to: string; cats: Record<string, number>; entered: { week: number; month: number; year: number } }>("/contracts/kpis", { params })
      .then((r) => r.data),
  counts: (params: ContractListQuery) => api.get<Partial<Record<ContractStatus | "all", number>>>("/contracts/counts", { params }).then((r) => r.data),
  document: (id: number, format: "pdf" | "docx") =>
    api.get<Blob>(`/contracts/${id}/document`, { params: { format }, responseType: "blob", timeout: 60_000 }).then((r) => r.data),
  scan: (id: number) => api.get<Blob>(`/contracts/${id}/scan`, { responseType: "blob" }).then((r) => r.data),
  /** Legal: buxgalter tasdig'iga yuborish (qog'oz — sana va skan majburiy). */
  sign: (id: number, body: { signed_on?: string; sign_method: string; file?: File | null; paper_reason?: string; paper_note?: string }) => {
    const fd = new FormData();
    if (body.signed_on) fd.append("signed_on", body.signed_on);
    fd.append("sign_method", body.sign_method);
    if (body.paper_reason) fd.append("paper_reason", body.paper_reason);
    if (body.paper_note) fd.append("paper_note", body.paper_note);
    if (body.file) fd.append("file", body.file, body.file.name);
    return api.post<ContractItem>(`/contracts/${id}/sign`, fd, { timeout: 60_000 }).then((r) => r.data);
  },
  /** Buxgalter: imzolanganini tasdiqlash (elektron — platforma, ID, kontragent imzolagan sana). */
  approve: (id: number, body?: { platform?: string; platform_id?: string; signed_on?: string }) =>
    api.post<ContractItem>(`/contracts/${id}/approve`, body ?? {}).then((r) => r.data),
  returnBack: (id: number, comment: string) => api.post<ContractItem>(`/contracts/${id}/return`, { comment }).then((r) => r.data),
  /** B2: legal — buxgalter oldindan tekshiruviga; buxgalter — ruxsat; legal — Didox ID; Didox ulanmagan viloyatda — imzoni qo'lda belgilash. */
  review: (id: number) => api.post<ContractItem>(`/contracts/${id}/review`).then((r) => r.data),
  reviewOk: (id: number) => api.post<ContractItem>(`/contracts/${id}/review-ok`).then((r) => r.data),
  send: (id: number, didox_id: string) => api.post<ContractItem>(`/contracts/${id}/send`, { didox_id }).then((r) => r.data),
  markSigned: (id: number, signed_on: string) => api.post<ContractItem>(`/contracts/${id}/mark-signed`, { signed_on }).then((r) => r.data),
};

/** Didox ulanishlari (B2, admin): parol faqat yuboriladi, hech qachon qaytmaydi. */
export const didoxApi = {
  list: () => api.get<DidoxList>("/admin/didox").then((r) => r.data),
  save: (body: { provider_id: number; inn: string; password?: string; is_active?: boolean }) =>
    api.post<DidoxAccountItem>("/admin/didox", body, { timeout: 60_000 }).then((r) => r.data),
  remove: (id: number) => api.delete(`/admin/didox/${id}`),
  poll: () => api.post<{ changed: number }>("/admin/didox/poll", {}, { timeout: 120_000 }).then((r) => r.data),
};

/** GPS dispatch (PR-A): gps_eksport zip importi — avval tekshirish, keyin import; mapping — bo'lim (tuman) → CRM tumani */
export const dispatchApi = {
  preview: (file: File, mapping: Record<string, number> = {}) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    fd.append("mapping", JSON.stringify(mapping));
    return api.post<GpsImportReport>("/dispatch/import/preview", fd, { timeout: 120_000 }).then((r) => r.data);
  },
  apply: (file: File, mapping: Record<string, number>) => {
    const fd = new FormData();
    fd.append("file", file, file.name);
    fd.append("mapping", JSON.stringify(mapping));
    return api.post<GpsImportReport>("/dispatch/import/apply", fd, { timeout: 300_000 }).then((r) => r.data);
  },
  summary: () => api.get<GpsImportSummary>("/dispatch/summary").then((r) => r.data),
  /** PR-B: SmartGPS/Wialon ulanishlari — token faqat o'qish, shifrlangan; tekshiruv va sinxron gps-worker'da */
  sources: () => api.get<GpsSourcesOverview>("/dispatch/sources").then((r) => r.data),
  createSource: (body: { system: string; server: string; account: string; district_id: number | null; unit_group: string | null }) =>
    api.post<{ id: number }>("/dispatch/sources", body).then((r) => r.data),
  updateSource: (id: number, body: { district_id?: number | null; unit_group?: string | null; account?: string; backup_account?: string | null;
    is_active?: boolean; templates?: Record<string, string | null>; poligon?: number[]; report_templates?: string[]; write_resource_id?: number;
    default_group_id?: number | null; type_groups?: Record<string, number>; zone_groups?: Partial<Record<GzType, number>>; write_groups_refresh?: boolean }) =>
    api.patch(`/dispatch/sources/${id}`, body).then((r) => r.data),
  sourceZones: (id: number) => api.get<{ id: number; name: string | null; kind: string }[]>(`/dispatch/sources/${id}/zones`).then((r) => r.data),
  coverageSettings: () => api.get<CoverageSettings>("/dispatch/coverage-settings").then((r) => r.data),
  saveCoverageSettings: (body: Partial<CoverageSettings>) => api.put<CoverageSettings>("/dispatch/coverage-settings", body).then((r) => r.data),
  /** GPS arxivi (A bosqich): sozlama va holat; yig'ishni gps-worker bajaradi */
  archive: () => api.get<ArchiveStatus>("/dispatch/archive").then((r) => r.data),
  trails: () => api.get<TrailStatus>("/dispatch/trails").then((r) => r.data),
  saveTrails: (districts: number[]) => api.put<TrailStatus>("/dispatch/trails", { districts }).then((r) => r.data),
  saveArchive: (body: Partial<ArchiveStatus["settings"]>) => api.put<ArchiveStatus>("/dispatch/archive", body).then((r) => r.data),
  retryArchive: () => api.post<{ n: number }>("/dispatch/archive/retry").then((r) => r.data),
  archiveZoneChanges: () => api.get<ZoneChange[]>("/dispatch/archive/zone-changes").then((r) => r.data),
  connectUrl: (id: number, redirect: string) =>
    api.get<{ url: string }>(`/dispatch/sources/${id}/connect-url`, { params: { redirect } }).then((r) => r.data.url),
  setToken: (id: number, token: string, slot: GpsSlot | "write" = "main") =>
    api.put<{ token_status: string }>(`/dispatch/sources/${id}/token`, { token }, { params: { slot } }).then((r) => r.data),
  clearToken: (id: number, slot: GpsSlot | "write" = "main") => api.delete(`/dispatch/sources/${id}/token`, { params: { slot } }).then((r) => r.data),
  removeSource: (id: number) => api.delete(`/dispatch/sources/${id}`).then((r) => r.data),
  sync: (id: number) => api.post(`/dispatch/sources/${id}/sync`).then((r) => r.data),
  /** «Sinov yozuvi»: worker sinov geozonasini yaratib darhol o'chiradi */
  writeTest: (id: number) => api.post(`/dispatch/sources/${id}/write-test`).then((r) => r.data),
  zonesGone: (id: number, action: "confirm" | "keep") => api.post(`/dispatch/sources/${id}/zones-gone`, { action }).then((r) => r.data),
  log: (id: number) => api.get<GpsSyncLogRow[]>(`/dispatch/sources/${id}/log`).then((r) => r.data),
};

export const tariffsApi = {
  overview: (type: ContractType = "by_volume") => api.get<TariffOverview>("/tariffs", { params: { type } }).then((r) => r.data),
  price: (district_id: number, day?: string, type: ContractType = "by_volume") =>
    api.get<{ price: number | null }>("/tariffs/price", { params: { district_id, day, type } }).then((r) => r.data),
  set: (body: { region_id?: number; district_id?: number; type: ContractType; price: number; valid_from: string; order_no: string; order_date: string; note?: string | null }) =>
    api.post("/tariffs", body).then((r) => r.data),
  remove: (id: number) => api.delete(`/tariffs/${id}`),
  lock: (body: { region_id?: number; district_id?: number; locked: boolean }) => api.put("/tariffs/lock", body),
};
