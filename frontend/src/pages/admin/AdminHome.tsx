import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Stack, Typography } from "@mui/material";
import StatsIcon from "@mui/icons-material/Insights";
import SituationIcon from "@mui/icons-material/NotificationImportant";
import AlertsIcon from "@mui/icons-material/NotificationsActive";
import GpsWatchIcon from "@mui/icons-material/SatelliteAlt";
import AppealsIcon from "@mui/icons-material/AssignmentLate";
import CompaniesIcon from "@mui/icons-material/Business";
import ContractsIcon from "@mui/icons-material/Description";
import OrderFormsIcon from "@mui/icons-material/ReceiptLong";
import InvoicesIcon from "@mui/icons-material/RequestQuote";
import PaymentsIcon from "@mui/icons-material/Payments";
import UsersIcon from "@mui/icons-material/People";
import DistrictsIcon from "@mui/icons-material/Map";
import VehiclesIcon from "@mui/icons-material/LocalShipping";
import GeozonesIcon from "@mui/icons-material/Hexagon";
import SettingsIcon from "@mui/icons-material/Settings";
import { SideNav, type SideNavItem } from "@/components/SideNav";
import type { MessageKey } from "@/i18n/messages";
import { useLocation, useNavigate } from "react-router-dom";
import { useSituation } from "@/components/Situation";
import { useCan } from "@/hooks/useCan";
import { adminApi } from "@/api/endpoints";
import { useI18n } from "@/i18n/I18nContext";
import { useAppSelector } from "@/store";
import type { District, Region } from "@/types";
import { OrdersTab } from "./OrdersTab";
import { AdminCompaniesTab } from "./AdminCompaniesTab";
import { CompaniesTab } from "./CompaniesTab";
import { PaymentsTab } from "./PaymentsTab";
import { ContractWizard } from "./ContractWizard";
import { ContractsTab } from "./ContractsTab";
import NoteAddIcon from "@mui/icons-material/NoteAdd";
import { STATS_GO, StatsTab } from "./StatsTab";
import { DistrictsTab } from "./DistrictsTab";
import { SettingsTab } from "./SettingsTab";
import { SituationTab } from "./SituationTab";
import { InvoicesTab, OrderFormsTab } from "./InvoicesTab";
import { UsersTab } from "./UsersTab";
import { VehiclesTab } from "./VehiclesTab";
import { GeozonesTab } from "./GeozonesTab";
import { SitesTab } from "@/pages/gps/SitesTab";
import SitesIcon from "@mui/icons-material/Storefront";
import { GpsWatchTab } from "./GpsWatchTab";
import { AlertReport } from "@/components/gps/AlertReport";
import { AlertsBoard, useManagerAlerts } from "@/components/gps/AlertsBoard";
import { HeadCleanupView, HeadFunctions, HeadJournalView, HeadStaff } from "@/components/head/HeadBoard";
import FunctionsIcon from "@mui/icons-material/ToggleOff";
import { useClosed } from "@/hooks/useClosed";
import TrailsIcon from "@mui/icons-material/Timeline";
import ReportsIcon from "@mui/icons-material/Assessment";
import { ReportsTab } from "@/pages/gps/ReportsTab";
import { TrailsTab } from "@/pages/gps/TrailsTab";
import HeadStaffIcon from "@mui/icons-material/ManageAccounts";
import CleanupIcon from "@mui/icons-material/DeleteSweep";
import JournalIcon from "@mui/icons-material/History";

const TABS = ["stats", "situation", "gpswatch", "gpstrails", "gpsreports", "gpsalerts", "appeals", "companies", "customers", "contracts", "sites", "orderforms", "invoices", "payments", "users", "districts", "vehicles", "geozones", "settings", "headstaff", "headfunctions", "headjournal", "headcleanup"] as const;
type TabId = (typeof TABS)[number];

// Chap menyu: guruh va ikonka (Nazorat · Ish · Moliya · Ma'lumotnoma · Tizim)
const NAV_META: Record<TabId, [MessageKey, JSX.Element]> = {
  stats: ["nav_g_control", <StatsIcon fontSize="small" />], situation: ["nav_g_control", <SituationIcon fontSize="small" />],
  gpswatch: ["nav_g_control", <GpsWatchIcon fontSize="small" />], gpstrails: ["nav_g_control", <TrailsIcon fontSize="small" />], gpsreports: ["nav_g_control", <ReportsIcon fontSize="small" />], gpsalerts: ["nav_g_control", <AlertsIcon fontSize="small" />], appeals: ["nav_g_work", <AppealsIcon fontSize="small" />],
  companies: ["nav_g_work", <CompaniesIcon fontSize="small" />], customers: ["nav_g_work", <CompaniesIcon fontSize="small" />],
  contracts: ["nav_g_work", <ContractsIcon fontSize="small" />], sites: ["nav_g_work", <SitesIcon fontSize="small" />], orderforms: ["nav_g_work", <OrderFormsIcon fontSize="small" />],
  invoices: ["nav_g_finance", <InvoicesIcon fontSize="small" />], payments: ["nav_g_finance", <PaymentsIcon fontSize="small" />],
  users: ["nav_g_ref", <UsersIcon fontSize="small" />], districts: ["nav_g_ref", <DistrictsIcon fontSize="small" />],
  vehicles: ["nav_g_ref", <VehiclesIcon fontSize="small" />], geozones: ["nav_g_ref", <GeozonesIcon fontSize="small" />],
  settings: ["nav_g_system", <SettingsIcon fontSize="small" />],
  headstaff: ["nav_g_head", <HeadStaffIcon fontSize="small" />], headfunctions: ["nav_g_head", <FunctionsIcon fontSize="small" />], headjournal: ["nav_g_head", <JournalIcon fontSize="small" />], headcleanup: ["nav_g_head", <CleanupIcon fontSize="small" />],  // R2a
};

export interface RefData { regions: Region[]; districts: District[]; reload: () => Promise<void>; canWrite: boolean }

// Yorliq → uni ko'rsatadigan ruxsat ("admin" — faqat admin)
const TAB_PERM: Record<TabId, string[] | "admin"> = {
  situation: "admin", gpswatch: "admin", gpstrails: "admin", gpsreports: "admin", gpsalerts: "admin", stats: ["stats.view"], appeals: ["appeals.view", "orders.view", "requests.view"], customers: ["customers.view"], companies: ["accounting.view"], contracts: ["customers.contract", "accounting.payments"], sites: ["customers.contract"], orderforms: ["accounting.payments"], invoices: ["accounting.payments"], payments: ["accounting.payments"], users: ["staff.view"], districts: "admin",
  vehicles: ["vehicles.view"], geozones: ["dispatch.import"], settings: ["settings.view", "settings.radius_edit"],
  headstaff: "admin", headfunctions: "admin", headjournal: "admin", headcleanup: "admin",  // R2a: aslida — faqat rol rahbari (pastda)
};

/** Boshqaruv paneli: yorliqlar ruxsatlarga qarab (admin — hammasi). Server har amalni o'zi ham tekshiradi. */
export function AdminHome() {
  const { t } = useI18n();
  const role = useAppSelector((s) => s.auth.user?.role);
  const isHead = useAppSelector((s) => !!s.auth.user?.is_head);
  const can = useCan();
  const closed = useClosed();
  const canWrite = role === "admin";
  // Legal va buxgalter uchun «Korxonalar» — faqat statistika (debitor/kreditor); admin/manager — korxonalar bazasi
  const statsOnly = role === "legal" || role === "accountant";
  const tabs = TABS.filter((x) => (x === "companies" ? statsOnly : x === "customers" ? !statsOnly : true))
    .filter((x) => x === "headcleanup" ? isHead && role === "legal"  // T: faqat yuridik bo'lim rahbari
      : x === "headstaff" || x === "headfunctions" || x === "headjournal" ? isHead  // R2a: rol rahbari (legal / buxgalter)
      : x === "situation" ? role === "admin" || role === "manager" || role === "accountant"  // o'z tumanlari
      : x === "gpswatch" || x === "gpsalerts" ? role === "admin" || role === "manager"  // GPS nazorat (PR-G3); ogohlantirishlar: manager — javob, admin — hisobot
      : x === "stats" ? statsOnly || can("stats.view")  // Statistika v3: legal — Shartnomalar, Murojaatlar; buxgalter — Tushum (o'z mavzulari)
      : x === "contracts" && (role === "admin" || (role === "manager" && can("stats.view"))) ? false  // S8b: Statistika › Shartnomalar ichida
      : x === "sites" ? role === "legal"  // 2026-12-21: bozorlar — legal korxonalarni biriktiradi / chiqaradi (nuqtani GPS chizadi)
      : x === "vehicles" ? role === "admin" || role === "manager"  // «Mening mashinalarim» (SmartGPS «Мониторинг»), o'z doirasi
      : TAB_PERM[x] === "admin" ? role === "admin" : (TAB_PERM[x] as string[]).some(can));
  const [newContract, setNewContract] = useState(false);
  const loc = useLocation();
  const nav = useNavigate();
  const situation = useSituation();
  const alertOpen = useManagerAlerts(role === "manager");
  // "#companies" (legal/buxgalter) ↔ "#customers" (admin/manager) — ikkalasi ham «Korxonalar»
  const hash = loc.hash === "#companies" && !statsOnly ? "#customers" : loc.hash === "#customers" && statsOnly ? "#companies" : loc.hash;
  // Legal/buxgalter uchun Statistika — qo'shimcha; kirganda avvalgidek ish bo'limi ochiladi
  const tab: TabId | undefined = tabs.find((x) => hash === `#${x}`) ?? (statsOnly ? tabs.find((x) => x !== "stats") : undefined) ?? tabs[0];
  // S8b: admin/manager uchun «#contracts» (bildirishnoma, eski havola) → Statistika › Shartnomalar
  useEffect(() => {
    if (loc.hash === "#contracts" && !tabs.includes("contracts") && tabs.includes("stats")) {
      try { sessionStorage.setItem(STATS_GO, "ctr"); } catch { /* */ }
      nav({ hash: "#stats" }, { replace: true });
    }
  }, [loc.hash]); // eslint-disable-line react-hooks/exhaustive-deps
  const [regions, setRegions] = useState<Region[]>([]);
  const [districts, setDistricts] = useState<District[]>([]);

  const reload = useCallback(async () => {
    const [r, d] = await Promise.all([adminApi.regions(), adminApi.districts()]);
    setRegions(r);
    setDistricts(d);
  }, []);
  useEffect(() => { reload().catch(() => undefined); }, [reload]);

  const ref: RefData = { regions, districts, reload, canWrite };
  // Yorliq URL'dagi #hash'da: qo'ng'iroqcha "/admin#situation" ga o'tkazadi
  const pick = (v: TabId) => nav({ hash: `#${v}` }, { replace: true });
  const items: SideNavItem<TabId>[] = tabs.map((x) => ({ id: x, label: t(`tab_${x}`), icon: NAV_META[x][1], group: t(NAV_META[x][0]),
    testId: `admin-tab-${x}`, badge: x === "situation" && situation?.unread ? [situation.unread, "error"] : x === "gpsalerts" && alertOpen ? [alertOpen, "error"] : undefined }));

  if (!tabs.length) return <Alert severity="info">{t("no_panels")}</Alert>;
  return (
    <SideNav items={items} value={tab} onPick={pick} navId="admin-nav">
    <Stack spacing={2}>
      <Stack direction="row" alignItems="center" spacing={2} useFlexGap flexWrap="wrap">
        <Typography variant="h5" sx={{ flex: 1 }}>{tab ? t(`tab_${tab}`) : ""}
          <Box component="span" sx={{ color: "text.secondary", fontSize: 14, fontWeight: 400, ml: 1.5 }}>
            {t(role === "admin" ? "admin_title" : tabs.length === 1 && tabs[0] === "customers" ? "customers_title" : "work_panel")}</Box></Typography>
        {role === "legal" && can("customers.create") && !(closed("legal_new_contract") && closed("legal_existing")) && <Button id="new-contract" variant="contained" disableElevation startIcon={<NoteAddIcon />}
          onClick={() => setNewContract(true)} sx={{ flexShrink: 0, bgcolor: "#00A651", "&:hover": { bgcolor: "#008C44" } }}>
          {t("new_contract")}</Button>}
      </Stack>
      {newContract && <ContractWizard districts={districts} onClose={() => setNewContract(false)} />}
      {tab === "situation" && <SituationTab {...ref} />}
      {tab === "stats" && <StatsTab {...ref} />}
      {tab === "gpswatch" && <GpsWatchTab />}
      {tab === "gpstrails" && <TrailsTab canZones />}
      {tab === "gpsreports" && <ReportsTab districts={ref.districts.filter((d) => d.is_active)} canZones />}
      {tab === "gpsalerts" && (role === "manager" ? <AlertsBoard onGo={() => pick("gpswatch")} /> : <AlertReport />)}
      {tab === "headstaff" && <HeadStaff />}
      {tab === "headfunctions" && <HeadFunctions />}
      {tab === "headjournal" && <HeadJournalView />}
      {tab === "headcleanup" && <HeadCleanupView />}
      {tab === "appeals" && <OrdersTab {...ref} />}
      {tab === "customers" && <AdminCompaniesTab {...ref} />}
      {tab === "companies" && <CompaniesTab {...ref} />}
      {tab === "contracts" && <ContractsTab {...ref} />}
      {tab === "sites" && <Box sx={{ maxWidth: 1100 }}><SitesTab districts={ref.districts} canEdit={false} legal /></Box>}
      {tab === "orderforms" && <OrderFormsTab {...ref} />}
      {tab === "invoices" && <InvoicesTab {...ref} />}
      {tab === "payments" && <PaymentsTab {...ref} />}
      {tab === "users" && <UsersTab {...ref} />}
      {tab === "districts" && <DistrictsTab {...ref} />}
      {tab === "vehicles" && <VehiclesTab {...ref} />}
      {tab === "geozones" && <GeozonesTab {...ref} />}
      {tab === "settings" && <SettingsTab {...ref} />}
    </Stack>
    </SideNav>
  );
}

/** Yorliq ichidagi son: absolute badge emas — yorliq chegarasidan chiqmaydi va kesilmaydi. */
export function CountPill({ n }: { n: number }) {
  return <Box component="span" data-testid="count-pill" sx={{ minWidth: 20, height: 20, px: 0.75, borderRadius: 10, bgcolor: "error.main", color: "error.contrastText",
    fontSize: 12, fontWeight: 600, lineHeight: "20px", textAlign: "center", fontVariantNumeric: "tabular-nums" }}>{n > 99 ? "99+" : n}</Box>;
}

export function districtLabel(districts: District[], id: number | null | undefined): string {
  return districts.find((d) => d.id === id)?.name ?? "—";
}
