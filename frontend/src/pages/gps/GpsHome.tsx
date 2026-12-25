import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Divider, ListItemText, Menu, MenuItem, Paper, Stack, TextField, Typography } from "@mui/material";
import { SideNav, type SideNavItem } from "@/components/SideNav";
import AlertsIcon from "@mui/icons-material/NotificationsActive";
import TodayIcon from "@mui/icons-material/Speed";
import GeozonesIcon from "@mui/icons-material/Layers";
import HeadStaffIcon from "@mui/icons-material/ManageAccounts";
import JournalIcon from "@mui/icons-material/History";
import FunctionsIcon from "@mui/icons-material/ToggleOff";
import { useClosed } from "@/hooks/useClosed";
import CoverageIcon from "@mui/icons-material/Insights";
import TruckIcon from "@mui/icons-material/LocalShipping";
import FleetIcon from "@mui/icons-material/DirectionsCar";
import FirmsIcon from "@mui/icons-material/Business";
import DriversIcon from "@mui/icons-material/Badge";
import { Drivers } from "@/components/gps/Drivers";
import { Firms } from "@/components/gps/Firms";
import { IdleVehicles } from "@/components/gps/IdleVehicles";
import IdleIcon from "@mui/icons-material/CarCrash";
import { MyFleet } from "@/components/gps/MyFleet";
import LocationIcon from "@mui/icons-material/EditLocationAlt";
import MapIcon from "@mui/icons-material/Map";
import RedIcon from "@mui/icons-material/AssignmentLate";
import ScheduleIcon from "@mui/icons-material/CalendarMonth";
import YellowIcon from "@mui/icons-material/AssignmentTurnedIn";
import SiteIcon from "@mui/icons-material/Storefront";
import ArrowDownIcon from "@mui/icons-material/ArrowDownward";
import ArrowUpIcon from "@mui/icons-material/ArrowUpward";
import ExpandIcon from "@mui/icons-material/ExpandMore";
import PrintIcon from "@mui/icons-material/Print";
import { locationsApi, gpsApi, requestsApi, geozonesApi } from "@/api/endpoints";
import { AlertReport } from "@/components/gps/AlertReport";
import { useOpenAlerts } from "@/components/gps/AlertsBoard";
import { LiveTab } from "./LiveTab";
import { ScheduleSection } from "./ScheduleSection";
import { Hashar } from "@/components/gps/Hashar";
import HasharIcon from "@mui/icons-material/Handshake";
import { CovBook } from "@/components/gps/CovBook";
import { DistrictBook } from "@/components/gps/DistrictBook";
import { TexBook, TexDistricts } from "@/components/gps/TexBook";
import { TodayWatch } from "@/components/gps/TodayWatch";
import { HeadFunctions, HeadJournalView, HeadStaff } from "@/components/head/HeadBoard";
import { LocationsTab } from "./LocationsTab";
import { GeozonesTab } from "./GeozonesTab";
import TrailsIcon from "@mui/icons-material/Timeline";
import ReportsIcon from "@mui/icons-material/Assessment";
import { ReportsTab } from "./ReportsTab";
import { TrailsTab } from "./TrailsTab";
import { GeozoneRequests } from "./GeozoneRequests";
import { SitesTab } from "./SitesTab";
import { errorCode, errorMessage } from "@/api/client";
import { OrderPaperDialog } from "@/components/OrderPaper";
import { SoundToggle, useAlertSound, useNewItemsSignal, useNow } from "@/components/Stage";
import { RedCard, YellowCard } from "@/components/StageCards";
import { useOnline } from "@/hooks/useOnline";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { getSocket } from "@/lib/socket";
import { useAppSelector } from "@/store";
import type { DriverTask, GpsScope, RequestItem, VehicleOption } from "@/types";
import { usePersisted } from "@/hooks/usePersisted";
import type { MessageKey } from "@/i18n/messages";

type GpsFilter = "new" | "today" | "repeat" | "overdue" | "all";
const FILTERS: GpsFilter[] = ["new", "today", "repeat", "overdue", "all"];
const isToday = (iso: string) => new Date(iso + "Z").toDateString() === new Date().toDateString();
const MATCH: Record<GpsFilter, (r: DriverTask) => boolean> = {
  new: (r) => r.seen === false, today: (r) => isToday(r.created_at), repeat: (r) => !!r.is_repeat, overdue: (r) => !!r.overdue,
  all: () => true,
};
type GpsSection = "today" | "book" | "vehicles" | "headstaff" | "headfunctions" | "headjournal" | "headalerts" | "headfirms" | "headidle" | "headzones" | "drivers" | "tex" | "reports" | "red" | "yellow" | "schedule" | "hashar" | "live" | "trails" | "locations" | "geozones" | "sites";
/** Chap menyu tartibi (wireframe v3): qamrov va ogohlantirishlar → murojaatlar → jadval va hisoblar → xarita, joylashuvlar. */
const NAV: { id: GpsSection; label: MessageKey; icon: JSX.Element; group: MessageKey }[] = [
  // W4: «Bugun» — GPS nazorat (KPI, ogohlantirishlar, «Соатлик» lentasi, jonli xarita); ogohlantirishlarga hudud manageri javob beradi
  { id: "today", label: "tw_nav", icon: <TodayIcon fontSize="small" />, group: "nav_g_control" },
  // W2b: «Qamrov» — bitta kitob (MFY, МСП, konteyner, texnika, guruhlar); 2+ tumanli xodimda avval matritsa
  { id: "book", label: "bk_nav", icon: <CoverageIcon fontSize="small" />, group: "nav_g_control" },
  { id: "red", label: "gps_tab_red", icon: <RedIcon fontSize="small" />, group: "nav_g_appeals" },
  { id: "yellow", label: "gps_tab_yellow", icon: <YellowIcon fontSize="small" />, group: "nav_g_appeals" },
  { id: "schedule", label: "gps_tab_schedule", icon: <ScheduleIcon fontSize="small" />, group: "nav_g_plans" },
  { id: "hashar", label: "hz_nav", icon: <HasharIcon fontSize="small" />, group: "nav_g_plans" },  // bir kunlik yordam (2026-12-19)
  { id: "tex", label: "tex_title", icon: <TruckIcon fontSize="small" />, group: "nav_g_plans" },  // Qamrovdan alohida panel
  { id: "reports", label: "rp_title", icon: <ReportsIcon fontSize="small" />, group: "nav_g_plans" },  // G3: SmartGPS «Reports» o'rnida
  // SmartGPS «Мониторинг» ro'yxatidan avtomatik kelgan mashinalar (doira bo'yicha)
  { id: "vehicles", label: "mv_nav", icon: <FleetIcon fontSize="small" />, group: "nav_g_plans" },
  { id: "drivers", label: "drv_nav", icon: <DriversIcon fontSize="small" />, group: "nav_g_plans" },
  { id: "live", label: "gps_tab_live", icon: <MapIcon fontSize="small" />, group: "nav_g_map" },
  { id: "trails", label: "trl_title", icon: <TrailsIcon fontSize="small" />, group: "nav_g_map" },  // G2: yurgan yo'li
  { id: "locations", label: "gps_tab_locations", icon: <LocationIcon fontSize="small" />, group: "nav_g_map" },
  // G1a (2026-12-22): SmartGPS «Geofences» o'rnida — cheksiz guruh daraxti, xarita, karta
  { id: "geozones", label: "gz_nav", icon: <GeozonesIcon fontSize="small" />, group: "nav_g_map" },
  { id: "sites", label: "site_title", icon: <SiteIcon fontSize="small" />, group: "nav_g_map" },
  // R2a: faqat rol rahbarida — «Boshqaruv»
  { id: "headfirms", label: "fm_title", icon: <FirmsIcon fontSize="small" />, group: "nav_g_head" },
  { id: "headidle", label: "iv_title", icon: <IdleIcon fontSize="small" />, group: "nav_g_head" },  // T1: to'xtab qolgan texnika
  { id: "headzones", label: "gzq_title", icon: <GeozonesIcon fontSize="small" />, group: "nav_g_head" },  // G1b-3: tasdiq
  { id: "headstaff", label: "hd_nav_staff", icon: <HeadStaffIcon fontSize="small" />, group: "nav_g_head" },
  { id: "headfunctions", label: "hd_nav_functions", icon: <FunctionsIcon fontSize="small" />, group: "nav_g_head" },
  { id: "headjournal", label: "hd_nav_journal", icon: <JournalIcon fontSize="small" />, group: "nav_g_head" },
  { id: "headalerts", label: "alr_nav", icon: <AlertsIcon fontSize="small" />, group: "nav_g_head" },
];
const HEAD_ONLY = new Set<GpsSection>(["headstaff", "headfunctions", "headjournal", "headalerts", "headfirms", "headidle", "headzones"]);
// R2b: menyu bo'limi → rahbar yopa oladigan funksiya
const SECTION_FN: Partial<Record<GpsSection, string>> = { today: "gps_today", book: "gps_book", red: "gps_requests",
  yellow: "gps_requests", schedule: "gps_schedule", hashar: "gps_schedule", tex: "gps_tex", vehicles: "gps_vehicles", drivers: "gps_drivers", live: "gps_live", trails: "gps_trails", reports: "gps_reports", locations: "gps_locations", geozones: "gps_geozones", sites: "gps_sites" };
const km = (m: number | null) => (m == null ? "—" : m < 1000 ? `${m} m` : `${(m / 1000).toFixed(1)} km`);

/**
 * GPS xodimi: qizil kartalar (mashina biriktirilmagan, 72 soat timer, ovozli alert) → mashina tanlash (bugungi ish jadvalidan,
 * yuridik bo'lim mashinalari yuqorida, masofa bo'yicha) → buyurtma varaqasi chop etiladi va karta sariq bo'ladi.
 */
export function GpsHome() {
  const { t, tErr } = useI18n();
  const now = useNow();
  const sound = useAlertSound();
  // Chap menyu (PR-G2b, v3): kirganda «MFY qamrovi» ochiladi (qaror №25)
  const [tab, setTabRaw] = useState<GpsSection>("book");
  const [locCount, setLocCount] = useState(0);
  const [red, setRed] = useState<DriverTask[]>([]);
  const [yellow, setYellow] = useState<RequestItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [filter, setFilter] = usePersisted<GpsFilter>("gps.filter", "new");
  const [seenNow, setSeenNow] = useState<Set<number>>(new Set());
  const [paper, setPaper] = useState<number | null>(null);
  const user = useAppSelector((s) => s.auth.user);
  // Tuman tanlovi butun oynaga amal qiladi (murojaatlar, xarita, joylashuvlar, jadval). Bir nechta tumanli xodim — dropdown,
  // sukut «Barcha tumanlarim» (faqat biriktirilgan tumanlar); bitta tumanli — dropdown yo'q, faqat o'z tumani.
  const [districts, setDistricts] = useState<{ id: number; name: string }[] | null>(null);
  const [picked, setPicked] = usePersisted<number | "all">("gps.district.v2", "all");
  useEffect(() => { gpsApi.districts().then(setDistricts).catch(() => setDistricts([])); }, []);
  const many = (districts?.length ?? 0) > 1;
  const sel: number | "all" | null = districts == null ? null
    : many ? (picked === "all" || districts.some((d) => d.id === picked) ? picked : "all")
    : districts[0]?.id ?? user?.district_id ?? null;
  const scope: GpsScope | null = sel == null ? null : sel === "all" ? { all_districts: true } : { district_id: sel };
  const one = typeof sel === "number" ? sel : undefined;  // bitta tuman tanlangan bo'lsa — uning id'si
  // W1: 2+ tumanli xodim — kirganda «Qamrov (umumiy)» matritsasi; bitta tumanli — matritsa yo'q, darhol o'z tumani
  const dName = useCallback((id: number) => districts?.find((d) => d.id === id)?.name ?? "", [districts]);

  const [liveVehicle, setLiveVehicle] = useState<number | null>(null);  // «MFY qamrovi» vaqt chizig'idan → jonli xaritada shu mashina
  const setTab = (v: GpsSection) => { setTabRaw(v); };
  const canAck = user?.role === "gps" || user?.role === "admin";
  const closed = useClosed();
  // Bugungi ochiq ogohlantirishlar soni — «Bugun» belgisi; rahbarda (respublika) tuman tanlanmaguncha so'ralmaydi
  const alertIds = useMemo(() => (sel == null || !districts ? [] : sel !== "all" ? [sel] : user?.is_head ? [] : districts.map((d) => d.id)), [sel, districts, user?.is_head]);
  const alertOpen = useOpenAlerts(alertIds);

  const load = useCallback(async () => {
    if (!scope) return;
    const [r, y] = await Promise.all([gpsApi.newRequests(scope),
      requestsApi.list({ stage: "yellow", district_id: one, limit: 200 })]);  // tumansiz — xodim doirasidagi hammasi
    setRed(r); setYellow(y.items); setLoaded(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel]);
  const [zoneReqs, setZoneReqs] = useState(0);
  const loadZoneReqs = useCallback(() => { if (user?.is_head && sel != null) Promise.all([geozonesApi.changes("pending", one), geozonesApi.writes(one)])
    .then(([r, w]) => setZoneReqs(r.counts.create + r.counts.update + r.counts.delete + w.counts.drift + w.counts.error)).catch(() => undefined); }, [user?.is_head, sel, one]);
  useEffect(() => { loadZoneReqs(); }, [loadZoneReqs, tab]);
  useEffect(() => { if (one !== undefined || sel === "all") locationsApi.queue(one).then((r) => setLocCount(r.items.length)).catch(() => undefined); }, [sel, one]);

  useEffect(() => {
    load().catch(() => undefined);
    const s = getSocket();
    const onUpdate = () => { load().catch(() => undefined); };
    s.on("request:updated", onUpdate);
    const poll = window.setInterval(onUpdate, 30_000);
    return () => { s.off("request:updated", onUpdate); window.clearInterval(poll); };
  }, [load]);
  useNewItemsSignal(red.map((r) => r.id), loaded, () => sound.play("red"));

  const isNew = (r: DriverTask) => r.seen === false && !seenNow.has(r.id);
  const counts = Object.fromEntries(FILTERS.map((f) => [f, f === "new" ? red.filter(isNew).length : red.filter(MATCH[f]).length]));
  const shown = red.filter((r) => MATCH[filter](r) || (filter === "new" && seenNow.has(r.id)));
  const markSeen = (ids: number[]) => {
    const fresh = ids.filter((id) => red.find((r) => r.id === id)?.seen === false && !seenNow.has(id));
    if (!fresh.length) return;
    setSeenNow((s) => new Set([...s, ...fresh]));
    requestsApi.markSeen(fresh).catch(() => undefined);
  };
  const pickFilter = (f: GpsFilter) => {
    setFilter(f);
    if (seenNow.size) { setRed((rs) => rs.map((r) => (seenNow.has(r.id) ? { ...r, seen: true } : r))); setSeenNow(new Set()); }
  };
  const onAssigned = async (res: DriverTask) => {
    toast(t("gps_assigned_ok", { plate: res.vehicle?.plate ?? "", n: res.order_form?.number ?? "" }));
    await load();
    if (res.order_form) setPaper(res.order_form.id);
  };

  const badge: Partial<Record<GpsSection, [number, "error" | "warning"]>> = { today: [alertOpen, "error"], red: [red.length, "error"],
    yellow: [yellow.length, "warning"], locations: [locCount, "warning"], headzones: [zoneReqs, "warning"] };
  // R2b: rahbar yopgan bo'lim — butun rolda / barcha tumanlarida yopiq bo'lsa menyuda yo'q; tanlangan tumanda yopiq bo'lsa — izoh
  const shownNav = NAV.filter((n) => (user?.is_head || !HEAD_ONLY.has(n.id)) && !(SECTION_FN[n.id] && closed(SECTION_FN[n.id]!)));
  const hereClosed = SECTION_FN[tab] ? closed(SECTION_FN[tab]!, one ?? null) : null;
  const items: SideNavItem<GpsSection>[] = shownNav.map((n) => ({ id: n.id, label: t(n.label), icon: n.icon, group: t(n.group), badge: badge[n.id],
    testId: `gps-tab-${n.id}` }));

  return (
    <SideNav items={items} value={shownNav.some((n) => n.id === tab) ? tab : shownNav[0]?.id ?? tab} onPick={(v) => { setTab(v); setLiveVehicle(null); }} navId="gps-nav">
    <Stack spacing={2} sx={{ minWidth: 0 }}>
      <Stack direction="row" alignItems="center" justifyContent="space-between" spacing={2} flexWrap="wrap" useFlexGap>
        <Stack direction="row" spacing={1} alignItems="center">
          <Typography variant="h5">{t(NAV.find((n) => n.id === tab)!.label)}<Box component="span" sx={{ color: "text.secondary", fontSize: 14, ml: 1.5 }}>
            {t("gps_title")}</Box></Typography>
        </Stack>
        <Stack direction="row" spacing={1} alignItems="center">
          {many && sel != null && <TextField select size="small" id="gps-district" label={t("gps_district")} value={String(sel)}
            onChange={(e) => setPicked(e.target.value === "all" ? "all" : Number(e.target.value))} sx={{ minWidth: 220 }}>
            <MenuItem value="all">{t("gps_all_districts", { n: districts!.length })}</MenuItem>
            {districts!.map((d) => <MenuItem key={d.id} value={String(d.id)}>{d.name}</MenuItem>)}
          </TextField>}
          <SoundToggle on={sound.on} toggle={sound.toggle} />
        </Stack>
      </Stack>

      {hereClosed && <Alert severity="warning" id="fn-closed-here">{t("fn_closed_here", { reason: hereClosed })}</Alert>}
      {!hereClosed && <>
      {tab === "red" && <Stack spacing={1.5} sx={{ maxWidth: 900 }}>
        <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" id="gps-filters" role="tablist">
          {FILTERS.map((f) => <Chip key={f} data-filter={f} role="tab" aria-selected={filter === f} clickable onClick={() => pickFilter(f)}
            color={filter === f ? "primary" : "default"} variant={filter === f ? "filled" : "outlined"}
            label={<Box component="span" sx={{ fontVariantNumeric: "tabular-nums" }}>{t(`gf_${f}`)} · {counts[f]}</Box>} />)}
          <Button size="small" sx={{ ml: "auto" }} disabled={!counts.new} onClick={() => markSeen(red.filter(isNew).map((r) => r.id))}>{t("gf_mark_all")}</Button>
        </Stack>
        {loaded && red.length === 0 && <Alert severity="success">{t("no_new_requests")}</Alert>}
        {red.length > 0 && shown.length === 0 && <Typography color="text.secondary">{t("gf_empty")}</Typography>}
        <Stack spacing={1.5} id="gps-list">
          {shown.map((r) => (
            <Box key={r.id} onClick={() => markSeen([r.id])}>
              {sel === "all" && <DistrictTag name={dName(r.district_id)} />}
              <RedCard r={r} now={now} isNew={isNew(r)}>
                {r.status === "printing" && r.order_form && <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }}
                  data-awaiting-print sx={{ mb: 1 }}>
                  <Chip icon={<PrintIcon sx={{ color: "#fff !important" }} />} label={t("of_awaiting_print", { n: r.order_form.number, plate: r.vehicle?.plate ?? "" })}
                    sx={{ bgcolor: "rgba(0,0,0,.3)", color: "#fff", fontWeight: 600 }} />
                  <Button variant="contained" disableElevation startIcon={<PrintIcon />} onClick={(e) => { e.stopPropagation(); setPaper(r.order_form!.id); }}
                    sx={{ bgcolor: "#fff", color: "#8b0f0f", fontWeight: 700, "&:hover": { bgcolor: "#ffe3e3" } }}>{t("of_open_print")}</Button>
                </Stack>}
                {/* Varaqa printerdan chiqqani tasdiqlanmaguncha boshqa mashinaga qayta biriktirish mumkin (raqam o'zgarmaydi) */}
                {closed("gps_assign", r.district_id) ? <Alert severity="info" sx={{ py: 0 }}>{t("fn_action_closed", { reason: closed("gps_assign", r.district_id)! })}</Alert>
                : <AssignBar r={r} onDone={onAssigned} onError={(e) => toast(tErr(errorCode(e), errorMessage(e)), "error")} />}
              </RedCard>
            </Box>
          ))}
        </Stack>
      </Stack>}

      {tab === "yellow" && <Stack spacing={1.5} id="gps-yellow" sx={{ maxWidth: 900 }}>
        {loaded && yellow.length === 0 && <Typography color="text.secondary">{t("gps_no_yellow")}</Typography>}
        {yellow.map((r) => (<Box key={r.id}>
          {sel === "all" && <DistrictTag name={dName(r.district_id)} />}
          <YellowCard r={r} now={now}>
            <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
              {r.order_form && <Button size="small" variant={r.order_form.printed ? "outlined" : "contained"} color="inherit" disableElevation
                startIcon={<PrintIcon />} onClick={() => setPaper(r.order_form!.id)}>{t(r.order_form.printed ? "of_open" : "of_print")}</Button>}
            </Stack>
          </YellowCard></Box>
        ))}
      </Stack>}

      {/* Texnika — alohida panel: barcha tumanlar — tumanlar ro'yxati, tuman — mashina × kun (turib qolgan sana — faqat GPS xodimi) */}
      {tab === "tex" && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}>
        {sel === "all" ? <TexDistricts onDistrict={(id) => setPicked(id)} />
          : <TexBook key={sel} district={sel} name={dName(sel)} canEdit={user?.role === "gps"}
            crumbs={many ? [{ label: t("tex_title"), onClick: () => setPicked("all") }] : []}
            onOpenVehicle={(id) => { setLiveVehicle(id); setTab("live"); }} />}
      </Box>}
      {/* W2b: kitob — 2+ tumanli xodim: «Barcha tumanlarim» → matritsa, tuman tanlansa (yuqorida yoki matritsada) — kitob; bitta tumanli — darhol kitob */}
      {tab === "book" && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}>
        {sel === "all" ? <CovBook onDistrict={(id) => setPicked(id)} />
          : <DistrictBook key={sel} district={sel} name={dName(sel)}
            crumbs={many ? [{ label: t("bk_title"), onClick: () => setPicked("all") }] : []}
            onOpenVehicle={(id) => { setLiveVehicle(id); setTab("live"); }} />}
      </Box>}
      {/* W4: bitta tuman — nazorat sahifasi; «Barcha tumanlarim» — avval tuman tanlanadi */}
      {tab === "today" && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}>
        {sel === "all"
          ? <Paper variant="outlined" sx={{ p: 2 }} id="today-pick"><Typography sx={{ mb: 1 }}>{t("gr_pick_district")}</Typography>
            <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">{districts!.map((d) =>
              <Chip key={d.id} label={d.name} clickable onClick={() => setPicked(d.id)} />)}</Stack></Paper>
          : <TodayWatch key={sel} district={sel} title={many ? dName(sel) : undefined} canAck={false}
            onStats={() => setTab("book")} onFullMap={() => setTab("live")} />}
      </Box>}
      {tab === "headstaff" && user?.is_head && <Box sx={{ maxWidth: 1200 }}><HeadStaff /></Box>}
      {tab === "headfunctions" && user?.is_head && <Box sx={{ maxWidth: 1200 }}><HeadFunctions /></Box>}
      {tab === "headjournal" && user?.is_head && <Box sx={{ maxWidth: 1200 }}><HeadJournalView /></Box>}
      {tab === "headidle" && user?.is_head && <Box sx={{ maxWidth: 1400 }}><IdleVehicles key={String(sel)} district={one} /></Box>}
      {tab === "headfirms" && user?.is_head && <Box sx={{ maxWidth: 1400 }}><Firms key={String(sel)} district={one} /></Box>}
      {tab === "headzones" && user?.is_head && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}><GeozoneRequests key={String(sel)} districtId={one} onChanged={loadZoneReqs} /></Box>}
      {tab === "headalerts" && user?.is_head && <AlertReport />}
      {tab === "schedule" && sel != null && <Box data-schedule-wide sx={{ maxWidth: 1680 }}>
        {sel === "all" && districts!.length > 5  // rol rahbari (respublika): avval tuman tanlanadi
          ? <Paper variant="outlined" sx={{ p: 2 }} id="schedule-pick"><Typography sx={{ mb: 1 }}>{t("gr_pick_district")}</Typography>
            <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">{districts!.map((d) =>
              <Chip key={d.id} label={d.name} clickable onClick={() => setPicked(d.id)} />)}</Stack></Paper>
          : sel === "all"
          ? <Stack spacing={2}>{districts!.map((d) => <ScheduleSection key={d.id} district={d.id} title={d.name} />)}</Stack>
          : <ScheduleSection key={sel} district={sel} />}
      </Box>}
      {tab === "hashar" && sel != null && <Hashar key={String(sel)} district={one}
        canEdit={user?.role === "gps" && !closed("gps_schedule_edit", one) && !closed("gps_hashar", one)} />}
      {tab === "vehicles" && sel != null && <Box sx={{ maxWidth: 1400 }}>
        <MyFleet key={String(sel)} district={typeof sel === "number" ? sel : undefined} onMap={(id) => { setLiveVehicle(id); setTab("live"); }}
          canNoGps={user?.role === "gps" && !closed("gps_vehicles_edit")} canPassport={(d) => user?.role === "gps" && !closed("gps_passport_edit", d)} />
      </Box>}
      {tab === "drivers" && sel != null && districts && <Box sx={{ maxWidth: 1400 }}>
        {sel === "all" && districts.length > 5  // rol rahbari (respublika): avval tuman tanlanadi
          ? <Paper variant="outlined" sx={{ p: 2 }} id="drivers-pick"><Typography sx={{ mb: 1 }}>{t("gr_pick_district")}</Typography>
            <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">{districts.map((d) =>
              <Chip key={d.id} label={d.name} clickable onClick={() => setPicked(d.id)} />)}</Stack></Paper>
          : <Drivers key={String(sel)} districts={districts} sel={sel} canEdit={(d) => user?.role === "gps" && !closed("gps_drivers_edit", d)} />}
      </Box>}
      {tab === "live" && scope && <LiveTab key={`${sel}-${liveVehicle ?? ""}`} scope={scope} districtName={many ? dName : undefined}
        initialSelected={liveVehicle} />}
      {tab === "trails" && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}><TrailsTab key={String(sel)} districtId={one} canZones={!closed("gps_geozones", one)} /></Box>}
      {tab === "reports" && sel != null && districts && <Box data-wide sx={{ maxWidth: 1680 }}><ReportsTab key={String(sel)} districtId={one} districts={districts} canZones={!closed("gps_geozones", one)} /></Box>}
      {tab === "locations" && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}><LocationsTab key={String(sel)} districtId={one} onCount={setLocCount} /></Box>}
      {tab === "geozones" && sel != null && <Box data-wide sx={{ maxWidth: 1680 }}><GeozonesTab key={String(sel)} districtId={one}
        canGroups={(user?.role === "gps" || user?.role === "admin") && !closed("gps_geozones_groups", one)}
        canEdit={(user?.role === "gps" || user?.role === "admin") && !closed("gps_geozones_edit", one)} canLive={!closed("gps_live", one)} onVehicle={(id) => { setLiveVehicle(id); setTab("live"); }} /></Box>}
      {tab === "sites" && sel != null && districts && <Box sx={{ maxWidth: 1100 }}><SitesTab key={String(sel)} districtId={one} districts={districts}
        canEdit={canAck} /></Box>}
      </>}
      {paper && <OrderPaperDialog formId={paper} onClose={() => setPaper(null)} onChanged={() => load().catch(() => undefined)} />}
    </Stack>
    </SideNav>
  );
}

/** Qizil kartadagi mashina tanlash: bugungi jadval, yuridik bo'lim mashinalari yuqorida, masofa bo'yicha o'sish/kamayish. */
function AssignBar({ r, onDone, onError }: { r: DriverTask; onDone: (res: DriverTask) => void; onError: (e: unknown) => void }) {
  const { t } = useI18n();
  const online = useOnline();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [opts, setOpts] = useState<VehicleOption[] | null>(null);
  const [hasLoc, setHasLoc] = useState(true);
  const [asc, setAsc] = useState(true);
  const [pick, setPick] = useState<VehicleOption | null>(null);
  const [busy, setBusy] = useState(false);
  const blocked = r.customer.missing_fields.length > 0;

  const open = async (el: HTMLElement) => {
    setAnchor(el);
    try { const x = await gpsApi.vehicleOptions(r.id); setOpts(x.items); setHasLoc(x.customer_has_location); } catch (e) { onError(e); setAnchor(null); }
  };
  const sorted = useMemo(() => {
    if (!opts) return [];
    const rank = (o: VehicleOption) => (o.service === "legal" ? 0 : o.service === "individual" ? 1 : 2);
    return [...opts].sort((a, b) => rank(a) - rank(b)
      || (a.distance_m == null ? 1 : 0) - (b.distance_m == null ? 1 : 0)
      || (asc ? 1 : -1) * ((a.distance_m ?? 0) - (b.distance_m ?? 0)) || a.plate.localeCompare(b.plate));
  }, [opts, asc]);
  const assign = async () => {
    if (!pick) return;
    setBusy(true);
    try { onDone(await gpsApi.assign(r.id, pick.vehicle_id)); } catch (e) { onError(e); } finally { setBusy(false); }
  };

  if (blocked) return <Alert severity="warning" variant="filled" sx={{ bgcolor: "rgba(0,0,0,.35)" }}>{t("cannot_assign_contract")}</Alert>;
  return (
    <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }} onClick={(e) => e.stopPropagation()}>
      <Button data-vehicle-picker variant="contained" disableElevation endIcon={<ExpandIcon />} onClick={(e) => open(e.currentTarget)}
        sx={{ bgcolor: "transparent", color: "#fff", border: "2px solid rgba(255,255,255,.85)", "&:hover": { bgcolor: "rgba(255,255,255,.12)" },
          justifyContent: "space-between", minWidth: 260 }}>
        {pick ? `${pick.plate} · ${pick.driver_name ?? ""} · ${km(pick.distance_m)}` : t("gps_pick_vehicle")}
      </Button>
      <Button data-assign variant="contained" disableElevation disabled={!pick || busy || !online} onClick={assign}
        sx={{ bgcolor: "#fff", color: "#8b0f0f", fontWeight: 700, border: "2px solid #fff", "&:hover": { bgcolor: "#ffe3e3" },
          "&.Mui-disabled": { bgcolor: "rgba(0,0,0,.22)", color: "rgba(255,255,255,.75)", borderColor: "rgba(255,255,255,.35)" } }}>
        {busy ? <CircularProgress size={18} color="inherit" /> : t(r.status === "printing" ? "gps_reassign" : "gps_assign_vehicle")}
      </Button>
      <Box sx={{ ml: { sm: "auto" }, "& .MuiButton-root": { color: "#fff", borderColor: "rgba(255,255,255,.6)" } }}>
      </Box>
      <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)} PaperProps={{ sx: { width: 380, maxHeight: 440 } }}>
        <Stack direction="row" alignItems="center" sx={{ px: 2, py: 1 }}>
          <Typography variant="subtitle2" sx={{ flex: 1 }}>{t("gps_vehicles_today")}</Typography>
          <Button size="small" id="vehicle-sort" onClick={() => setAsc((v) => !v)} endIcon={asc ? <ArrowUpIcon /> : <ArrowDownIcon />}>
            {t("gps_distance")}</Button>
        </Stack>
        <Typography variant="caption" color="text.secondary" sx={{ px: 2, display: "block", mt: -0.5, mb: 0.5 }}>{t("gps_sort_distance")}</Typography>
        {!hasLoc && <Typography variant="caption" color="text.secondary" sx={{ px: 2, display: "block" }}>{t("gps_no_customer_location")}</Typography>}
        <Divider />
        {!opts && <Stack alignItems="center" sx={{ py: 3 }}><CircularProgress size={22} /></Stack>}
        {opts && !opts.length && <Typography sx={{ p: 2 }} color="text.secondary">{t("no_free_vehicles")}</Typography>}
        {sorted.map((o) => (
          <MenuItem key={o.vehicle_id} data-vehicle={o.plate} disabled={!o.available} selected={pick?.vehicle_id === o.vehicle_id}
            onClick={() => { setPick(o); setAnchor(null); }} sx={{ alignItems: "flex-start", gap: 1 }}>
            <ListItemText primary={<Stack direction="row" spacing={1} alignItems="center">
              <span style={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{o.plate}</span>
              <Chip size="small" label={t(o.service ? `svc_${o.service}` : "svc_none")} color={o.service === "legal" ? "primary" : "default"}
                variant={o.service === "legal" ? "filled" : "outlined"} sx={{ height: 20 }} /></Stack>}
              secondary={o.available ? `${o.driver_name} · ${o.model ?? ""}` : t("gps_not_in_schedule")} />
            <Typography sx={{ fontVariantNumeric: "tabular-nums", fontWeight: 600, whiteSpace: "nowrap" }} data-distance>{km(o.distance_m)}</Typography>
          </MenuItem>
        ))}
      </Menu>
    </Stack>
  );
}

/** Kunlik ish jadvali: mashina → haydovchi → xizmat turi (yuridik / jismoniy, mahallalar). GPS-monitoring ham shuni o'qiydi. */
/** «Barcha tumanlarim»da kartaning ustida tuman nomi. */
function DistrictTag({ name }: { name: string }) {
  return <Typography variant="caption" color="text.secondary" sx={{ display: "block", fontWeight: 600, mb: 0.25 }}>{name}</Typography>;
}
