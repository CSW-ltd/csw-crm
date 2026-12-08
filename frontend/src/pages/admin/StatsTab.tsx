import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Alert, Box, Breadcrumbs, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Link, ListItemText, ListSubheader, Menu, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  Tab, TableHead, TableRow, TableSortLabel, Tabs, TextField, ToggleButton, ToggleButtonGroup, Tooltip, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import DownloadIcon from "@mui/icons-material/Download";
import PersonIcon from "@mui/icons-material/Person";
import PinIcon from "@mui/icons-material/PushPinOutlined";
import PinnedIcon from "@mui/icons-material/PushPin";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";
import { Link as RouterLink } from "react-router-dom";
import { topicsApi, type StatQuery } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { getSocket } from "@/lib/socket";
import { Paged, usePaged } from "@/components/Pager";
import { VehiclesTab } from "./VehiclesTab";
import { AgentMfy } from "./stats/AgentMfy";
import { ContractsPanel } from "./ContractsTab";
import { DragRow } from "@/components/DragRow";
import { PeriodFilter, todayIso, usePeriod } from "@/components/PeriodFilter";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { StatCovSub, StatDistrictRow, StatDrill, StatRegionRow, StatKpi, StatOked, StatRecord, StatStaffRow, StatTopic, StatTopicData, StatUncovered, StatUnit, StatOkedTable, StatOkedTRow } from "@/types";
import type { RefData } from "./AdminHome";

/**
 * Admin Statistika — mavzular bo'yicha (wireframe v3, S1): yuqorida mavzular orolchasi, KPI'lar (oldingi davrga solishtirish),
 * grafiklar va jadval Tuman → Xodim → Yozuv. S1: Murojaatlar va Tushum, S1b: Shartnomalar (legal); qolgan mavzular «tez orada».
 * «Xodimlar bo'yicha ko'rish» — S5.
 */
const TOPIC_COLOR: Record<StatTopic, string> = { cov: "#2e7d32", pay: "#8d5b00", ctr: "#00796b", tex: "#37474f", wrk: "#00838f", ident: "#5e35b1", req: "#6a1b9a",
  r_all: "#1a4e8a", r_gps: "#b71c1c", r_legal: "#00796b", r_operator: "#6a1b9a", r_accountant: "#8d5b00", r_billing: "#5e35b1", r_hr: "#00838f" };
// S5 — rol ko'rinishlari ustunlari (services/stats_roles.COLS bilan bir xil)
const RCOLS: Record<string, [string, StatUnit][]> = {
  r_gps: [["g_assigned", "cnt"], ["g_printed", "cnt"], ["g_closed72", "pct"], ["g_acked", "cnt"], ["g_sched_days", "cnt"], ["g_loc", "cnt"]],
  r_legal: [["l_created", "cnt"], ["l_approved", "cnt"], ["l_returned", "cnt"], ["l_days", "day"], ["l_deleted", "cnt"]],
  r_operator: [["o_received", "cnt"], ["o_repeat", "cnt"], ["o_overdue", "cnt"], ["o_done", "cnt"], ["o_new_company", "cnt"]],
  r_accountant: [["a_payments", "cnt"], ["a_imported", "cnt"], ["a_sum", "som"], ["a_approved", "cnt"], ["a_pid", "cnt"], ["a_returned", "cnt"]],
  r_all: [["staff", "cnt"], ["logged", "pct"], ["g_assigned", "cnt"], ["l_created", "cnt"], ["o_received", "cnt"], ["a_payments", "cnt"]],
};
const isRole = (t: StatTopic) => t.startsWith("r_");
/** B3: shartnoma hodisalarida jonli yangilanadigan mavzular. */
const LIVE_TOPICS = new Set<string>(["ctr", "ident", "wrk", "r_all", "r_legal", "r_accountant"]);
// Tumanlar jadvali ustunlari (kalit — KPI nomi bilan bir xil bo'lsa, KPI bosilganda shu ustun bo'yicha tartiblanadi)
const DCOLS: Partial<Record<StatTopic, [string, StatUnit][]>> = {
  req: [["received", "cnt"], ["done", "cnt"], ["pending", "cnt"], ["overdue", "cnt"], ["repeat", "pct"]],
  pay: [["paid", "som"], ["count", "cnt"], ["collection", "pct"], ["debt", "som"]],
  ctr: [["signed", "cnt"], ["created", "cnt"], ["review", "cnt"], ["review_ok", "cnt"], ["sent", "cnt"], ["approved", "cnt"], ["returned", "cnt"],
    ["in_process", "cnt"], ["awaiting", "cnt"], ["d_total", "day"], ["expiring", "cnt"], ["debit", "som"], ["credit", "som"], ["plan_pct", "pct"],
    ["coverage", "pct"], ["uncovered", "cnt"]],
  wrk: [["staff", "cnt"], ["logged", "pct"], ["shifts", "cnt"], ["late", "cnt"], ["actions", "cnt"]],
  ident: [["abon", "cnt"], ["loc_pct", "pct"], ["loc_pending", "cnt"], ["loc_none", "cnt"], ["loc_confirmed", "cnt"], ["loc_changed", "cnt"],
    ["contracts", "cnt"], ["pid_pct", "pct"], ["pid_missing", "cnt"]],
};
const SCOLS: Partial<Record<StatTopic, [string, StatUnit | "h"][]>> = {
  req: [["received", "cnt"], ["done", "cnt"], ["avg_hours", "h"]],
  pay: [["count", "cnt"], ["sum", "som"], ["imported", "cnt"], ["cancelled", "cnt"]],
  ctr: [["created", "cnt"], ["review", "cnt"], ["review_ok", "cnt"], ["sent", "cnt"], ["signed", "cnt"], ["approved", "cnt"], ["returned", "cnt"],
    ["in_process", "cnt"], ["approve_days", "day"]],
  wrk: [["days", "cnt"], ["actions", "cnt"], ["shifts", "cnt"], ["late", "cnt"]],
  ident: [["confirmed", "cnt"], ["changed", "cnt"], ["pid", "cnt"]],
};
// Texnika — agent Excel'i ustunlari (stats_tex.KPIS / JAMI tartibida)
const TEX_K: [string, StatUnit][] = [["went_avg", "n1"], ["idle_avg", "n1"], ["days", "cnt"], ["km", "km"], ["poligon", "cnt"], ["gaz", "cnt"],
  ["fuel", "l"], ["t_total", "dur"], ["t_stop", "dur"], ["t_motor", "dur"], ["t_move", "dur"], ["t_idle", "dur"], ["trip_time", "dur"],
  ["trip_km", "km"], ["trip_fuel", "l"], ["stop_n", "cnt"], ["stop_t", "dur"], ["speed_n", "cnt"], ["sp1", "cnt"], ["sp2", "cnt"], ["sp3", "cnt"], ["stuck", "cnt"],
  ["stuck_max", "day"], ["nogps", "cnt"]];
const TEX_J = ["days", "km", "poligon", "gaz", "t_total", "t_motor", "t_move", "t_idle", "fuel", "trip_time", "trip_km", "trip_fuel",
  "stop_n", "stop_t", "speed_n", "sp1", "sp2", "sp3", "stuck"];
const SUFFIX: Partial<Record<StatUnit, string>> = { som: "st3_u_som", km: "st3_u_km", l: "st3_u_l", kmh: "st3_u_kmh", dur: "st3_u_hm" };
DCOLS.tex = TEX_K;
SCOLS.tex = TEX_J.map((k) => [k, k === "stuck" ? "day" : TEX_K.find((x) => x[0] === k)![1]]);
// Qamrov — agent Excel'lari: MFY haftalik «Жами», «Соатлик» «Жами (туман)» (nazorat soatlari sozlamadan), МСП / konteyner infografikasi
const OBJ_K = ["plan", "done", "other", "missed", "extra", "pct"] as const;
const covCols = (cps: string[] = []): [string, StatUnit][] => [["c_pct", "pct"], ["c_sticks", "cnt"], ["c_passed", "cnt"], ["c_left", "cnt"],
  ["c_fast", "cnt"], ["c_y", "pct"], ...cps.map((_, i): [string, StatUnit] => [`cp${i + 1}`, "pct"]), ["c_day", "pct"], ["c_out", "dur"], ["c_in", "dur"],
  ...(["msp", "kon"] as const).flatMap((k) => OBJ_K.map((o): [string, StatUnit] => [`${k}_${o}`, o === "pct" ? "pct" : "cnt"]))];
const OBJ_LABEL: Record<(typeof OBJ_K)[number], MessageKey> = { plan: "obj_k_plan", done: "obj_st_bordi", other: "obj_st_boshqa",
  missed: "obj_st_bormadi", extra: "obj_st_qoshimcha", pct: "obj_k_pct" };
const OBJ_COLOR: Record<string, [string, string]> = { bordi: ["#C6EFCE", "#006100"], boshqa: ["#FFE699", "#7F6000"], bormadi: ["#FFC7CE", "#9C0006"],
  qoshimcha: ["#E2EFDA", "#375623"], yoq: ["#EDEDED", "#808080"] };
const dcolsOf = (topic: StatTopic, data: StatTopicData | null) => topic === "cov" ? covCols(data?.checkpoints) : isRole(topic) ? RCOLS[topic] ?? [] : DCOLS[topic] ?? [];
type T = ReturnType<typeof useI18n>["t"];
/** Ko'rsatkich nomi: nazorat soatlari va МСП / konteyner ustunlari yig'iladi. */
function kLabel(t: T, key: string, cps: string[] = []): string {
  const cp = /^cp(\d+)$/.exec(key);
  if (cp) return t("st3_k_cp", { t: cps[Number(cp[1]) - 1] ?? "" });
  const ob = /^(msp|kon)_(\w+)$/.exec(key);
  if (ob) return `${ob[1] === "msp" ? "МСП" : t("obj_kind_kon")}: ${t(OBJ_LABEL[ob[2] as (typeof OBJ_K)[number]])}`;
  return t(`st3_k_${key}` as MessageKey);
}
const BAD_UP = new Set(["l_returned", "l_days", "l_deleted", "o_repeat", "o_overdue", "a_returned", "late", "loc_pending", "loc_none", "loc_changed", "pid_missing", "c_left", "c_fast", "c_out", "msp_other", "msp_missed", "kon_other", "kon_missed", "overdue", "pending", "debt", "cancelled", "awaiting", "returned", "expiring", "d_total", "d_review", "d_counterparty", "d_approve", "approve_days", "l_paper", "a_review_ret", "a_review_hours", "debit", "uncovered", "idle_avg", "t_stop",
  "t_idle", "stop_n", "stop_t", "speed_n", "sp1", "sp2", "sp3", "stuck", "stuck_max", "nogps"]);
const SEG = ["#2e9b58", "#f9a825", "#d93a30", "#9aa5a0"];
const CT_SEG = ["#2e9b58", "#f9a825", "#8e24aa", "#3949ab", "#0288d1", "#d93a30", "#9aa5a0"];  // tasdiqlangan … loyiha
const AGING = ["#2e9b58", "#f9a825", "#ef6c00", "#d93a30"];
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const dt = (iso: string | null) => (iso ? new Date(iso + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—");

/** Boshqa bo'limdan Statistikaning ma'lum mavzusini ochish (sessionStorage, bir martalik). */
export const STATS_GO = "csw:stats-go";

export function StatsTab(ref: RefData) {
  const allDistricts = ref.districts;
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [topicList, setTopicList] = useState<{ key: StatTopic; ready: boolean }[] | null>(null);
  const [roleList, setRoleList] = useState<{ key: StatTopic; ready: boolean }[]>([]);
  const [byStaff, setByStaff] = useState(false);
  const topics = byStaff ? roleList : topicList;
  const [topic, setTopic] = useState<StatTopic>("req");
  const per = usePeriod("month");  // yagona davr filtri (components/PeriodFilter)
  const { period, setPeriod, range, ym, yr } = per;
  const [district, setDistrict] = useState<number | "">("");
  const [data, setData] = useState<StatTopicData | null>(null);
  const [loading, setLoading] = useState(false);
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [drill, setDrill] = useState<Drill>({ r: null, d: null, s: null });
  const [drillData, setDrillData] = useState<StatDrill | null>(null);
  const [exporting, setExporting] = useState(false);
  const [sub, setSub] = useState<StatCovSub>("mfy");
  // Qamrov: tepadagi KPI kartalari (har tabga), viloyatga o'tish (filtr tozalangach), tanlangan tumanning MFY / obyekt qatorlari
  const [covKpis, setCovKpis] = useState<Partial<Record<StatCovSub, string[]>>>({});
  const [pendingRegion, setPendingRegion] = useState<number | null>(null);
  const [covStaff, setCovStaff] = useState<StatStaffRow[] | null>(null);
  const [live, setLive] = useState(0);  // B3: shartnoma o'zgarsa — jonli qayta yuklash
  const [liveAt, setLiveAt] = useState<Date | null>(null);

  const fmt = useCallback((v: number | null | undefined, unit: StatUnit | "h"): string => {
    if (v == null) return "—";
    if (unit === "pct") return `${v}%`;
    if (unit === "day") return `${v} ${t("st3_u_day")}`;
    if (unit === "h") return String(v);
    if (unit === "dur") { const m = Math.round(v / 60); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`; }
    if (unit === "n1" || unit === "km" || unit === "l") return (Math.round(v * 10) / 10).toLocaleString("ru-RU");
    if (unit === "som") {
      const a = Math.abs(v);
      return a >= 1e9 ? `${(v / 1e9).toFixed(2)} ${t("st3_u_mlrd")}` : a >= 1e6 ? `${(v / 1e6).toFixed(1)} ${t("st3_u_mln")}` : Math.round(v).toLocaleString("ru-RU");
    }
    return Math.round(v).toLocaleString("ru-RU");
  }, [t]);

  useEffect(() => {
    topicsApi.list().then((r) => {
      setTopicList(r.topics);
      setRoleList(r.roles ?? []);
      setCovKpis(r.cov_kpis ?? {});
      // «#contracts» havolasidan kelgan (admin/manager) — Shartnomalar mavzusi; aks holda birinchi tayyor mavzu
      let go: string | null = null;
      try { go = sessionStorage.getItem(STATS_GO); sessionStorage.removeItem(STATS_GO); } catch { /* */ }
      const first = r.topics.find((x) => x.ready && x.key === go) ?? r.topics.find((x) => x.ready);
      if (first) setTopic(first.key);
    }).catch(fail);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const q: StatQuery = useMemo(() => ({ ...per.params, ...(district !== "" ? { district_id: district } : {}) }), [per.params, district]);
  // Qamrovda «Hafta» yo'q (agent varaqlari oylik)
  useEffect(() => { if (topic === "cov" && period === "week") setPeriod("month"); }, [topic, period]);
  // Qamrov jadvali uchun oylar: Oy — tanlangan oy; Yil — yilning oylari (joriy yilda bugungacha); Bugun / Oraliq — tugash sanasining oyi
  const agMonths = useMemo(() => {
    const cur = todayIso().slice(0, 7);
    if (period === "month") return [ym];
    if (period === "year") return Array.from({ length: 12 }, (_, i) => `${yr}-${String(i + 1).padStart(2, "0")}`).filter((m) => m <= cur);
    return [(period === "range" ? range[1] : todayIso()).slice(0, 7)];
  }, [period, ym, yr, range]);
  const ready = !!topics?.some((x) => x.key === topic && x.ready);

  useEffect(() => {
    setDrill({ r: null, d: null, s: null });
    setDrillData(null);
    if (!ready) { setData(null); return; }
    setLoading(true);
    topicsApi.get(topic, q).then(setData).catch((e) => { setData(null); fail(e); }).finally(() => setLoading(false));
  }, [topic, q, ready, fail]);

  // Tuman tanlangan bo'lsa jadval darhol o'sha tumanning xodimlariga o'tadi
  useEffect(() => {
    if (district !== "" && data?.districts.length === 1 && !drill.d) setDrill({ r: data.regions[0] ?? null, d: data.districts[0], s: null });
  }, [district, data, drill.d]);

  // Filtrda viloyat tanlandi yoki breadcrumb'da tumandan viloyatga qaytildi: tuman filtri tozalanadi, viloyat pog'onasi ochiladi
  useEffect(() => {
    if (pendingRegion == null || !data || district !== "") return;
    const r = data.regions.find((x) => x.region_id === pendingRegion);
    if (r) setDrill({ r, d: null, s: null });
    setPendingRegion(null);
  }, [data, pendingRegion, district]);
  useEffect(() => { setCovStaff(null); }, [topic, sub, drill.d?.district_id, q]);
  useEffect(() => { if (topic === "cov" && drillData?.level === "staff") setCovStaff(drillData.rows as StatStaffRow[]); }, [topic, drillData]);

  useEffect(() => {
    if (!drill.d || !ready) { setDrillData(null); return; }
    if (topic === "cov" && sub === "mfy" && drill.s) return;  // mahalla tanlandi — agent jadvallari qoladi, KPI — covStaff'dan
    setDrillData(null);
    topicsApi.drill(topic, { ...q, district_id: drill.d.district_id, ...(drill.s ? { staff_id: drill.s.user_id } : {}), ...(topic === "cov" ? { sub } : {}) })
      .then(setDrillData).catch(fail);
  }, [drill, topic, q, ready, fail, sub]);

  useEffect(() => {
    if (!LIVE_TOPICS.has(topic)) return;
    const s = getSocket();
    let h: number | undefined;
    const on = (p: { districts?: number[] }) => {
      if (district !== "" && p.districts && !p.districts.includes(district)) return;
      window.clearTimeout(h);
      h = window.setTimeout(() => setLive((x) => x + 1), 1500);
    };
    s.on("stats:changed", on);
    return () => { s.off("stats:changed", on); window.clearTimeout(h); };
  }, [topic, district]);
  useEffect(() => {
    if (!live || !ready) return;
    topicsApi.get(topic, q).then((d) => { setData(d); setLiveAt(new Date()); }).catch(() => undefined);
    if (drill.d) topicsApi.drill(topic, { ...q, district_id: drill.d.district_id, ...(drill.s ? { staff_id: drill.s.user_id } : {}) })
      .then(setDrillData).catch(() => undefined);
  }, [live]); // eslint-disable-line react-hooks/exhaustive-deps

  const doExport = async (agent = false) => {
    setExporting(true);
    try { await (agent ? topicsApi.agentExport(q, topic === "cov" ? "cov" : "tex") : topicsApi.export(topic, q)); } catch (e) { fail(e); } finally { setExporting(false); }
  };

  // Qamrov: jadval pog'onasi va tepadagi filtr — bitta holat (tumanga kirish filtrni ham o'zgartiradi, viloyatga qaytish — tozalaydi)
  const goDrill = (v: Drill) => {
    if (topic === "cov") {
      const did = v.d?.district_id ?? "";
      if (did !== district) {
        setDistrict(did);
        if (!v.d && v.r) setPendingRegion(v.r.region_id);
      }
    }
    setDrill(v);
  };
  const saveCovKpis = (keys: string[]) => {
    const prev = covKpis;
    setCovKpis({ ...prev, [sub]: keys });
    topicsApi.covKpis(sub, keys).then((r) => setCovKpis(r.cov_kpis ?? {})).catch((e) => { setCovKpis(prev); fail(e); });
  };
  const togglePin = (k: string) => {
    const cur = covKpis[sub] ?? [];
    if (cur.includes(k)) saveCovKpis(cur.filter((x) => x !== k));
    else if (cur.length < COV_KPI_MAX) saveCovKpis([...cur, k]);
    else toast(t("st3_kpi_add_hint"), "warning");
  };
  const pickMahalla = (id: number, name: string) => setDrill({ ...drill,
    s: drill.s?.user_id === id ? null : covStaff?.find((x) => x.user_id === id) ?? { user_id: id, name, role: null, values: {} } });

  // S7: orolcha tartibi — darhol ko'rinadi, serverga saqlanadi (xato bo'lsa — avvalgi tartib)
  const reorder = (keys: StatTopic[]) => {
    const prev = byStaff ? roleList : topicList;
    const by = new Map((prev ?? []).map((x) => [x.key, x]));
    const next = keys.map((k) => by.get(k)!).filter(Boolean);
    (byStaff ? setRoleList : setTopicList)(next);
    topicsApi.order(byStaff ? "roles" : "topics", keys).catch((e) => { (byStaff ? setRoleList : setTopicList)(prev ?? []); fail(e); });
  };
  const toggleStaff = () => {
    const next = !byStaff;
    const first = (next ? roleList : topicList ?? []).find((x) => x.ready);
    setByStaff(next);
    setSortKey(null);
    if (first) setTopic(first.key);
  };
  if (!topics) return <CircularProgress size={24} />;
  const lead = data?.kpis[0];
  const districtOpts = allDistricts.length ? allDistricts : (data?.districts ?? []).map((d) => ({ id: d.district_id, name: d.name, region_id: d.region_id ?? 0 }));
  const regionOpts = (ref.regions.length ? ref.regions : (data?.regions ?? []).map((r) => ({ id: r.region_id, name: r.name })))
    .filter((r) => districtOpts.some((d) => d.region_id === r.id));

  return (
    <Stack spacing={2} id="stats-topics">
      {/* filtrlar */}
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
        <PeriodFilter p={per} hide={topic === "cov" ? ["week"] : []} />
        <TextField select size="small" sx={{ minWidth: 200 }} id="stats-district"
          value={district !== "" ? String(district) : drill.r && topic !== "ctr" ? `r${drill.r.region_id}` : ""}
          onChange={(e) => {
            const v = e.target.value;
            if (v.startsWith("r")) {  // viloyat: tuman filtri tozalanadi, jadval viloyat tumanlarini ko'rsatadi
              const rid = Number(v.slice(1));
              if (district !== "") { setDistrict(""); setPendingRegion(rid); }
              else { const r = data?.regions.find((x) => x.region_id === rid); if (r) setDrill({ r, d: null, s: null }); }
              return;
            }
            setDistrict(v === "" ? "" : Number(v));
            if (v === "") setDrill({ r: null, d: null, s: null });
          }} SelectProps={{ displayEmpty: true }}>
          <MenuItem value="">{t("st3_all_districts")}</MenuItem>
          {regionOpts.flatMap((r) => [topic === "ctr" ? <ListSubheader key={`r${r.id}`} sx={{ lineHeight: "30px", fontWeight: 700 }}>{r.name}</ListSubheader>
            : <MenuItem key={`r${r.id}`} value={`r${r.id}`} sx={{ fontWeight: 700 }} data-region={r.id}>{t("st3_region_all", { name: r.name })}</MenuItem>,
            ...districtOpts.filter((d) => d.region_id === r.id).map((d) => <MenuItem key={d.id} value={String(d.id)} sx={{ pl: 3 }}>{d.name}</MenuItem>)])}
        </TextField>
        <Box sx={{ flex: 1 }} />
        {roleList.length > 0 && <Tooltip title={t("st3_by_staff_hint")}><span>
          <Button variant={byStaff ? "contained" : "outlined"} startIcon={<PersonIcon />} onClick={toggleStaff} id="stats-by-staff"
            sx={{ borderWidth: 2, "&:hover": { borderWidth: 2 } }}>{t("st3_by_staff")}</Button>
        </span></Tooltip>}
        {(topic === "tex" || topic === "cov") && <Tooltip title={t(topic === "cov" ? "st3_agent_zip_hint" : "st3_agent_xlsx_hint")}><span>
          <Button variant="outlined" startIcon={<DownloadIcon />} onClick={() => doExport(true)} disabled={!ready || exporting} id="stats-agent-xlsx">
            {t("st3_agent_xlsx")}</Button></span></Tooltip>}
        {LIVE_TOPICS.has(topic) && <Tooltip title={t("st3_live_hint")}><Chip size="small" color="success" variant="outlined" id="stats-live"
          label={liveAt ? t("st3_live_at", { at: liveAt.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" }) }) : t("st3_live")} /></Tooltip>}
        <Button variant="outlined" startIcon={<DownloadIcon />} onClick={() => doExport()} disabled={!ready || exporting}>Excel</Button>
      </Stack>

      {/* mavzular orolchasi */}
      <Box sx={{ position: "sticky", top: 72, zIndex: 3, display: "flex", justifyContent: "center", py: 0.5 }}>
        <DragRow id="stats-island" title={t("st3_drag_hint")} keys={topics.map((x) => x.key)} onReorder={reorder}
          sx={{ gap: 0.5, bgcolor: "#111a22", borderRadius: 999, p: 0.75, overflowX: "auto", maxWidth: "100%", boxShadow: "0 6px 18px rgba(0,0,0,.18)" }}
          render={(k) => {
            const x = topics.find((y) => y.key === k)!;
            const on = x.key === topic;
            return <Box component="button" type="button" data-topic={x.key} onClick={() => { setTopic(x.key); setSortKey(null); }}
              sx={{ border: 0, cursor: "pointer", borderRadius: 999, px: on ? 2.25 : 1.75, py: 0.9, display: "flex", alignItems: "center", gap: 1,
                whiteSpace: "nowrap", font: "inherit", fontSize: 14, bgcolor: on ? "#fff" : "transparent", color: on ? "#111" : x.ready ? "#c8d1d9" : "#6b7782",
                fontWeight: on ? 700 : 500, transition: "all .2s" }}>
              <Box component="i" sx={{ width: 9, height: 9, borderRadius: "50%", bgcolor: TOPIC_COLOR[x.key], opacity: x.ready ? 1 : 0.5 }} />
              {t(`st3_t_${x.key}` as MessageKey)}
              {on && lead && x.key !== "cov" && <Box component="span" sx={{ fontFamily: "monospace", fontSize: 12, bgcolor: "#e8eff8", color: "primary.main", px: 1, borderRadius: 999 }}>
                {fmt(lead.value, lead.unit)}</Box>}
              {!x.ready && <Box component="span" sx={{ fontSize: 10.5, border: 1, borderColor: "#6b7782", px: 0.75, borderRadius: 999 }}>{t("st3_soon")}</Box>}
            </Box>;
          }} />
      </Box>

      {!ready ? <Alert severity="info">{t("st3_soon_body")}</Alert> : !data ? <CircularProgress size={24} /> : <Box sx={{ opacity: loading ? 0.55 : 1, transition: "opacity .2s" }}>
        <Stack direction="row" alignItems="baseline" spacing={1.5} sx={{ mb: 1.5 }}>
          <Typography variant="h6" sx={{ color: TOPIC_COLOR[topic], fontWeight: 800 }}>{t(`st3_t_${topic}` as MessageKey)}</Typography>
          <Typography variant="body2" color="text.secondary">{dmy(data.from)} — {dmy(data.to)}</Typography>
        </Stack>
        {/* S8b: Shartnomalar — ish paneli (toifalar va jadval) tepada, ostida grafiklar va OKED qamrovi; davr va tuman — tepadagi filtr */}
        {topic === "ctr" && <Box sx={{ mb: 2 }}><ContractsPanel districts={allDistricts} ext={{ params: per.params, district }} /></Box>}
        {topic !== "cov" && topic !== "ctr" && <Paper variant="outlined" sx={{ p: 1.5, mb: 2 }}>
          <DrillTable topic={topic} data={data} drill={drill} setDrill={setDrill} drillData={drillData} sortKey={sortKey} fmt={fmt}
            sub={sub} setSub={(v) => { setSub(v); setDrill({ ...drill, s: null }); }}
            onAll={() => { setDistrict(""); setDrill({ r: null, d: null, s: null }); }} />
        </Paper>}
        {topic !== "cov" && topic !== "ctr" && <Box sx={{ display: "grid", gap: 1.25, gridTemplateColumns: { xs: "repeat(2, minmax(0,1fr))", md: "repeat(3, minmax(0,1fr))", xl: "repeat(6, minmax(0,1fr))" }, mb: 2 }}>
          {data.kpis.map((k, i) => <KpiCard key={k.key} k={k} lead={i === 0} sel={sortKey === k.key} fmt={fmt} data={data}
            onClick={() => setSortKey(dcolsOf(topic, data).some((c) => c[0] === k.key) ? k.key : null)} />)}
        </Box>}
        {topic === "cov" && <Paper variant="outlined" sx={{ p: 1.5, mb: 2 }} id="stats-cov-books">
          {/* Uchala tab: Viloyat → Tuman → (MFY: agent varaqlari, mahalla bosiladi | МСП / konteyner: obyektlar → kunlar); tepada — tanlangan KPI'lar */}
          <Tabs value={sub} onChange={(_, v: StatCovSub) => { setSub(v); setDrill({ ...drill, s: null }); }} id="stats-cov-tabs"
            sx={{ mb: 1.5, borderBottom: 1, borderColor: "divider", "& .MuiTab-root": { textTransform: "none", fontWeight: 700 } }}>
            <Tab value="mfy" label={t("st3_cov_mfy")} /><Tab value="msp" label="МСП" /><Tab value="kon" label={t("obj_kind_kon")} />
          </Tabs>
          <CovKpis sub={sub} keys={covKpis[sub] ?? []} setKeys={saveCovKpis} data={data} fmt={fmt} sortKey={sortKey} onSort={setSortKey}
            level={covLevel(t, data, drill, sub, covStaff)} />
          <DrillTable topic={topic} data={data} drill={drill} setDrill={goDrill} drillData={drillData} fmt={fmt}
            sortKey={drill.d && sortKey ? sortKey.replace(/^(msp|kon)_/, "") : sortKey}
            sub={sub} setSub={(v) => { setSub(v); setDrill({ ...drill, s: null }); }} hideSub
            pinned={covKpis[sub] ?? []} onPin={togglePin}
            body={sub === "mfy" && drill.d ? <AgentMfy district={drill.d.district_id} districtName={drill.d.name} months={agMonths}
              sel={drill.s?.user_id ?? null} onPick={pickMahalla} /> : undefined}
            onAll={() => { setDistrict(""); setDrill({ r: null, d: null, s: null }); }} />
        </Paper>}
        <Charts topic={topic} data={data} fmt={fmt} district={district === "" ? undefined : district} />
        {topic === "tex" && <FleetBlock {...ref} />}
      </Box>}
    </Stack>
  );
}

type Fmt = (v: number | null | undefined, unit: StatUnit | "h") => string;
/** Jadval pog'onalari: Viloyat → Tuman → Xodim (Texnika'da mashina) → Yozuvlar. */
type Drill = { r: StatRegionRow | null; d: StatDistrictRow | null; s: StatStaffRow | null };

function KpiCard({ k, lead, sel, fmt, data, onClick, na }: { k: StatKpi; lead: boolean; sel: boolean; fmt: Fmt; data: StatTopicData; onClick: () => void; na?: boolean }) {
  const { t } = useI18n();
  const d = k.value != null && k.prev != null && k.prev !== 0 ? Math.round(((k.value - k.prev) / Math.abs(k.prev)) * 1000) / 10 : null;
  const good = d == null || d === 0 ? null : (d > 0) === k.good_up;
  return (
    <Tooltip title={na ? t("st3_kpi_na") : t("st3_prev_was", { from: dmy(data.prev_from), to: dmy(data.prev_to), v: fmt(k.prev, k.unit) })}>
      <Paper variant="outlined" onClick={onClick} data-kpi={k.key} sx={{ p: 1.25, cursor: "pointer", bgcolor: lead ? "#e8eff8" : undefined,
        borderColor: sel ? "primary.main" : lead ? "transparent" : "divider", outline: sel ? "2px solid" : "none", outlineColor: "primary.main",
        "&:hover": { borderColor: "primary.main" } }}>
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", lineHeight: 1.3 }}>{kLabel(t, k.key, data.checkpoints)}</Typography>
        <Typography sx={{ fontFamily: "ui-monospace, monospace", fontSize: 22, fontWeight: 700, color: lead ? "primary.main" : undefined }}>
          {fmt(k.value, k.unit)}{k.value != null && SUFFIX[k.unit] && <Box component="span" sx={{ fontSize: 12, color: "text.secondary", fontWeight: 400 }}> {t(SUFFIX[k.unit] as MessageKey)}</Box>}</Typography>
        <Typography variant="caption" sx={{ color: good == null ? "text.secondary" : good ? "success.main" : "error.main" }}>
          {d == null ? "—" : `${d > 0 ? "▲ +" : d < 0 ? "▼ " : ""}${d}%`} <Box component="span" sx={{ color: "text.secondary" }}>{t("st3_vs_prev")}</Box>
        </Typography>
      </Paper>
    </Tooltip>
  );
}

const COV_KPI_MAX = 8;
const covSubOf = (k: string): StatCovSub => k.startsWith("msp_") ? "msp" : k.startsWith("kon_") ? "kon" : "mfy";
type CovLevel = { name: string; values: Record<string, number | null> | null; prev: Record<string, number | null> };

/** KPI kartalari qaysi pog'onani ko'rsatadi: mahalla / obyekt → tuman → viloyat → doira (respublika yoki o'z viloyati). */
function covLevel(t: T, data: StatTopicData, drill: Drill, sub: StatCovSub, staff: StatStaffRow[] | null): CovLevel {
  // МСП / konteyner obyekt qatorlarida kalitlar prefiksisiz (plan, done, …) — KPI kalitlariga moslanadi
  const pre = (v?: Record<string, number | null>) => !v ? {} : sub === "mfy" ? v : Object.fromEntries(Object.entries(v).map(([k, x]) => [`${sub}_${k}`, x]));
  if (drill.s) {
    const r = staff?.find((x) => x.user_id === drill.s!.user_id);
    return { name: drill.s.name, values: staff ? pre(r?.values) : null, prev: pre(r?.prev) };
  }
  if (drill.d) {
    const r = data.districts.find((x) => x.district_id === drill.d!.district_id) ?? drill.d;
    return { name: r.name, values: r.values, prev: r.prev ?? {} };
  }
  if (drill.r) {
    const r = data.regions.find((x) => x.region_id === drill.r!.region_id) ?? drill.r;
    return { name: r.name, values: r.values, prev: r.prev ?? {} };
  }
  return { name: data.regions.length === 1 ? data.regions[0].name : t("st3_republic"),
    values: Object.fromEntries(data.kpis.map((k) => [k.key, k.value])), prev: Object.fromEntries(data.kpis.map((k) => [k.key, k.prev])) };
}

/** Qamrov: foydalanuvchi tanlagan KPI kartalari (jadval ustunlaridan) — sudrab tartiblash, × olib tashlash, «KPI» menyusi. */
function CovKpis({ sub, keys, setKeys, data, level, fmt, sortKey, onSort }: { sub: StatCovSub; keys: string[]; setKeys: (k: string[]) => void;
  data: StatTopicData; level: CovLevel; fmt: Fmt; sortKey: string | null; onSort: (k: string | null) => void }) {
  const { t } = useI18n();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const meta = new Map(data.kpis.map((k) => [k.key, k]));
  const opts = covCols(data.checkpoints).filter(([k]) => covSubOf(k) === sub && meta.has(k)).map(([k]) => k);
  const shown = keys.filter((k) => meta.has(k));
  return <Box sx={{ mb: 1.5 }} id="cov-kpis">
    <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: shown.length ? 1 : 0 }}>
      <Typography variant="caption" color="text.secondary" id="cov-kpi-level">{t("st3_kpi_level", { name: level.name })}</Typography>
      {!shown.length && <Typography variant="caption" color="text.disabled">· {t("st3_kpi_empty")}</Typography>}
      <Box sx={{ flex: 1 }} />
      <Tooltip title={t("st3_kpi_add_hint")}><Button size="small" variant="outlined" startIcon={<AddIcon />} id="cov-kpi-add"
        onClick={(e) => setAnchor(e.currentTarget)}>{t("st3_kpi_add")}</Button></Tooltip>
    </Stack>
    <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)} slotProps={{ paper: { sx: { maxHeight: 420 } } }}>
      {opts.map((k) => { const on = keys.includes(k);
        return <MenuItem key={k} dense data-opt={k} disabled={!on && keys.length >= COV_KPI_MAX}
          onClick={() => setKeys(on ? keys.filter((x) => x !== k) : [...keys, k])}>
          <Checkbox size="small" checked={on} sx={{ p: 0.25, mr: 1 }} /><ListItemText primary={kLabel(t, k, data.checkpoints)} />
        </MenuItem>; })}
    </Menu>
    {shown.length > 0 && <DragRow keys={shown} onReorder={setKeys} title={t("st3_drag_hint")}
      sx={{ gap: 1.25, overflowX: "auto", pb: 0.5 }}
      render={(k) => {
        const m = meta.get(k)!;
        const na = level.values != null && !(k in level.values);
        const kk: StatKpi = { ...m, value: level.values?.[k] ?? null, prev: level.prev[k] ?? null };
        return <Box sx={{ position: "relative", flex: "0 0 auto", width: 180, "&:hover .kx": { opacity: 1 } }}>
          <KpiCard k={kk} lead={false} sel={sortKey === k} fmt={fmt} data={data} na={na} onClick={() => onSort(sortKey === k ? null : k)} />
          <IconButton size="small" className="kx" aria-label="remove" data-unpin={k} onClick={(e) => { e.stopPropagation(); setKeys(keys.filter((x) => x !== k)); }}
            sx={{ position: "absolute", top: 2, right: 2, p: 0.25, opacity: 0, transition: "opacity .15s" }}><CloseIcon sx={{ fontSize: 14 }} /></IconButton>
        </Box>;
      }} />}
  </Box>;
}

function Card({ title, children, id }: { title: string; children: ReactNode; id?: string }) {
  return <Paper variant="outlined" sx={{ p: 1.5, minWidth: 0 }} id={id}><Typography sx={{ fontWeight: 700, mb: 1 }}>{title}</Typography>{children}</Paper>;
}

function LineChart({ s, color, fmt, unit }: { s: StatTopicData["series"]; color: string; fmt: Fmt; unit: StatUnit }) {
  const { t } = useI18n();
  const W = 640, H = 190, n = s.cur.length;
  const mx = Math.max(1, ...s.cur, ...s.prev.map((x) => x ?? 0));
  const x = (i: number) => 36 + (n <= 1 ? (W - 46) / 2 : (i / (n - 1)) * (W - 46));
  const y = (v: number) => H - 22 - (v / mx) * (H - 36);
  const pts = (arr: (number | null)[]) => arr.map((v, i) => (v == null ? null : `${x(i)},${y(v)}`)).filter(Boolean).join(" ");
  const step = Math.max(1, Math.ceil(n / 8));
  return <Box>
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={t("st3_cur")}>
      {[0, 0.5, 1].map((f) => <g key={f}><line x1={36} x2={W - 10} y1={y(mx * f)} y2={y(mx * f)} stroke="#e3e7eb" />
        <text x={32} y={y(mx * f) + 3} fontSize={10} fill="#889" textAnchor="end">{fmt(mx * f, unit === "som" ? "som" : unit === "pct" ? "pct" : "cnt")}</text></g>)}
      {s.labels.map((l, i) => i % step === 0 && <text key={i} x={x(i)} y={H - 6} fontSize={10} fill="#889" textAnchor="middle">{l}</text>)}
      <polyline points={pts(s.prev)} fill="none" stroke="#9aa5a0" strokeWidth={2} strokeDasharray="5 4" />
      <polyline points={pts(s.cur)} fill="none" stroke={color} strokeWidth={2.4} />
      {s.cur.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={n > 40 ? 0 : 2.5} fill={color}><title>{`${s.labels[i]}: ${fmt(v, unit)}`}</title></circle>)}
    </svg>
    <Stack direction="row" spacing={2} sx={{ fontSize: 12, color: "text.secondary" }}>
      <span><Box component="i" sx={{ display: "inline-block", width: 12, height: 3, bgcolor: color, mr: 0.5, verticalAlign: "middle" }} />{t("st3_cur")}</span>
      <span><Box component="i" sx={{ display: "inline-block", width: 12, height: 3, bgcolor: "#9aa5a0", mr: 0.5, verticalAlign: "middle" }} />{t("st3_prevp")}</span>
    </Stack>
  </Box>;
}

function StackBars({ rows, parts, colors, fmt, unit }: { rows: { name: string; parts: number[] }[]; parts: string[]; colors: string[]; fmt: Fmt; unit: StatUnit }) {
  const { t } = useI18n();
  if (!rows.some((r) => r.parts.some((p) => p > 0))) return <Typography variant="body2" color="text.secondary">{t("st3_empty")}</Typography>;
  return <Stack spacing={0.75}>
    {rows.map((r) => { const tot = r.parts.reduce((a, b) => a + b, 0);
      return <Box key={r.name} sx={{ display: "grid", gridTemplateColumns: "150px 1fr 80px", gap: 1, alignItems: "center", fontSize: 13 }}>
        <Typography noWrap sx={{ fontSize: 13 }}>{r.name}</Typography>
        <Box sx={{ height: 14, bgcolor: "#eef1f4", borderRadius: 1, overflow: "hidden", display: "flex" }}>
          {r.parts.map((p, i) => p > 0 && <Tooltip key={i} title={`${parts[i]}: ${fmt(p, unit)}`}><Box sx={{ width: `${(p / (tot || 1)) * 100}%`, bgcolor: colors[i] }} /></Tooltip>)}
        </Box>
        <Typography sx={{ fontSize: 13, fontFamily: "monospace", textAlign: "right" }}>{fmt(tot, unit)}</Typography>
      </Box>; })}
    <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ fontSize: 12, color: "text.secondary", pt: 0.5 }}>
      {parts.map((p, i) => <span key={p}><Box component="i" sx={{ display: "inline-block", width: 12, height: 10, borderRadius: 0.5, bgcolor: colors[i], mr: 0.5, verticalAlign: -1 }} />{p}</span>)}
    </Stack>
  </Stack>;
}

function Bars({ items, color, fmt, unit }: { items: { label: string; value: number }[]; color: string; fmt: Fmt; unit: StatUnit }) {
  return <StackBars rows={items.map((x) => ({ name: x.label, parts: [x.value] }))} parts={[""]} colors={[color]} fmt={fmt} unit={unit} />;
}

function Charts({ topic, data, fmt, district }: { topic: StatTopic; data: StatTopicData; fmt: Fmt; district?: number }) {
  const { t } = useI18n();
  const c = data.charts, color = TOPIC_COLOR[topic];
  const grid2 = { display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "1.5fr 1fr" }, mb: 1.5 };
  const grid3 = { display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "repeat(3, 1fr)" } };
  const k = (p: string, x: string) => t(`${p}${x}` as MessageKey);
  if (isRole(topic)) return <Box sx={grid2}>
    <Card title={t("st3_c_role_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="cnt" /></Card>
    <Card title={t("st3_c_role_parts")}><StackBars rows={c.parts ?? []} parts={(data.cols ?? []).map((x) => kLabel(t, x))}
      colors={["#1a4e8a", "#2e9b58", "#f9a825", "#d93a30", "#6a1b9a", "#00838f"]} fmt={fmt} unit="cnt" /></Card>
  </Box>;
  if (topic === "wrk") return <Box sx={grid2}>
    <Card title={t("st3_c_wrk_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="cnt" /></Card>
    <Card title={t("st3_c_wrk_roles")}><StackBars rows={c.roles ?? []} parts={(data.roles ?? []).map((r) => t(`r_${r}` as MessageKey))}
      colors={["#1a4e8a", "#00796b", "#8d5b00", "#b71c1c", "#6a1b9a", "#2e7d32"]} fmt={fmt} unit="cnt" /></Card>
  </Box>;
  if (topic === "ident") return <>
    <Box sx={grid2}>
      <Card title={t("st3_c_ident_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_ident_loc")}><StackBars rows={c.loc ?? []} parts={["confirmed", "pending", "none"].map((x) => k("st3_i_loc_", x))}
        colors={[SEG[0], SEG[1], SEG[2]]} fmt={fmt} unit="cnt" /></Card>
    </Box>
    <Card title={t("st3_c_ident_pid")}><StackBars rows={c.pid ?? []} parts={[t("st3_k_pid_pct"), t("st3_k_pid_missing")]} colors={[SEG[0], SEG[2]]} fmt={fmt} unit="cnt" />
      <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.75 }}>{t("st3_i_hint")}</Typography></Card>
  </>;
  if (topic === "cov") return <Box sx={grid2}>
    <Card title={t("st3_c_cov_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="pct" /></Card>
    <Stack spacing={1.5}>
      <Card title={t("st3_c_cov_mfy")}><StackBars rows={c.mfy ?? []} parts={[t("st3_k_c_passed"), t("st3_k_c_left")]} colors={["#2e9b58", "#d93a30"]} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_cov_obj")}><StackBars rows={c.obj ?? []} parts={(["done", "other", "missed"] as const).map((x) => t(OBJ_LABEL[x]))} colors={SEG} fmt={fmt} unit="cnt" /></Card>
    </Stack>
  </Box>;
  if (topic === "tex") return <>
    <Box sx={grid2}>
      <Card title={t("st3_c_tex_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_fleet")}><StackBars rows={c.fleet ?? []} parts={[t("st3_k_went_avg"), t("st3_k_idle_avg")]} colors={["#2e9b58", "#d93a30"]} fmt={(v) => fmt(v, "n1")} unit="cnt" /></Card>
    </Box>
    <Card title={t("st3_c_tex_top")}><Bars items={(c.top ?? []).map((x) => ({ label: `${x.key} · ${fmt(x.km, "km")} ${t("st3_u_km")}`, value: x.value }))} color={color} fmt={fmt} unit="cnt" /></Card>
  </>;
  if (topic === "ctr") return <>
    <Box sx={grid2}>
      <Card title={t("st3_c_ctr_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_ctr_status")}><StackBars rows={c.status ?? []} parts={["approved", "signed", "sent", "ready", "review", "returned", "draft"].map((x) => k("cs_", x))}
        colors={CT_SEG} fmt={fmt} unit="cnt" /></Card>
    </Box>
    <Box sx={{ ...grid3, gridTemplateColumns: { xs: "1fr", lg: "2fr 1fr 1fr" } }}>
      <Card title={t("st3_c_funnel")} id="chart-funnel"><StackBars rows={c.funnel ?? []} parts={["review", "review_ok", "sent", "signed", "approved"].map((x) => k("st3_k_", x))}
        colors={["#0288d1", "#3949ab", "#8e24aa", "#f9a825", "#2e9b58"]} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_durations")} id="chart-durations">{(c.durations ?? []).length
        ? <Bars items={(c.durations ?? []).map((x) => ({ label: k("st3_k_", x.key), value: x.value }))} color={color} fmt={(v) => fmt(v, "day")} unit="cnt" />
        : <Typography color="text.secondary" variant="body2">{t("st3_empty")}</Typography>}</Card>
      <Card title={t("st3_c_sign")} id="chart-sign"><Bars items={(c.sign ?? []).map((x) => ({ label: x.key === "electronic" ? t("sm_electronic") : k("pr_", x.key), value: x.value }))}
        color={color} fmt={fmt} unit="cnt" /></Card>
    </Box>
    <Box sx={{ ...grid2, gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" } }}>
      <Card title={t("st3_c_balance")}><StackBars rows={c.balance ?? []} parts={[t("st3_k_debit"), t("st3_k_credit")]} colors={["#d93a30", "#2e9b58"]} fmt={fmt} unit="som" /></Card>
      <Card title={t("st3_c_plan")}><StackBars rows={c.plan ?? []} parts={["normal", "over", "behind"].map((x) => k("st3_pl_", x))} colors={SEG} fmt={fmt} unit="cnt" />
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.75 }}>{t("st3_plan_hint")}</Typography></Card>
    </Box>
    <Box sx={{ ...grid3, gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" } }}>
      <Card title={t("st3_c_type")}><Bars items={(c.type ?? []).map((x) => ({ label: k("ct_", x.key), value: x.value }))} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_oked")} id="chart-oked">{c.oked ? <OkedCard o={c.oked} district={district} />
        : <Alert severity="info" variant="outlined">{t("st3_oked_none")}</Alert>}</Card>
    </Box>
    {data.oked_table && <Card title={t("st3_c_oked_table")} id="oked-table"><OkedTable tb={data.oked_table} /></Card>}
  </>;
  if (topic === "req") return <>
    <Box sx={grid2}>
      <Card title={t("st3_c_req_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_status")}><StackBars rows={c.status ?? []} parts={["done", "progress", "overdue", "failed"].map((x) => k("st3_s_", x))} colors={SEG} fmt={fmt} unit="cnt" /></Card>
    </Box>
    <Box sx={grid3}>
      <Card title={t("st3_c_source")}><Bars items={(c.source ?? []).map((x) => ({ label: k("src_", x.key), value: x.value }))} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_close")}><Bars items={(c.close ?? []).map((x) => ({ label: k("st3_b_", x.key), value: x.value }))} color={color} fmt={fmt} unit="cnt" /></Card>
      <Card title={t("st3_c_fail")}><Bars items={(c.fail ?? []).map((x) => ({ label: k("st3_f_", x.key), value: x.value }))} color="#d93a30" fmt={fmt} unit="cnt" /></Card>
    </Box>
  </>;
  return <>
    <Box sx={grid2}>
      <Card title={t("st3_c_pay_series")} id="chart-series"><LineChart s={data.series} color={color} fmt={fmt} unit="som" /></Card>
      <Card title={t("st3_c_aging")}><StackBars rows={c.aging ?? []} parts={["le30", "d31_60", "d61_90", "gt90"].map((x) => k("st3_a_", x))} colors={AGING} fmt={fmt} unit="som" /></Card>
    </Box>
    <Box sx={{ ...grid3, gridTemplateColumns: { xs: "1fr", lg: "1fr 1fr" } }}>
      <Card title={t("st3_c_paysrc")}><Bars items={(c.source ?? []).map((x) => ({ label: `${k("st3_ps_", x.key)} (${x.count ?? 0})`, value: x.value }))} color={color} fmt={fmt} unit="som" /></Card>
      <Card title={t("st3_c_top")}>{c.top_debtors?.length ? <Table size="small"><TableBody>
        {c.top_debtors.map((x) => <TableRow key={x.customer_id}><TableCell><Link component={RouterLink} to={`/admin/korxona/${x.customer_id}`}>{x.name}</Link></TableCell>
          <TableCell align="right" sx={{ fontFamily: "monospace" }}>{fmt(x.value, "som")}</TableCell></TableRow>)}
      </TableBody></Table> : <Typography variant="body2" color="text.secondary">{t("st3_empty")}</Typography>}</Card>
    </Box>
  </>;
}

/** Reestr qamrovi (S1c-3): soha yoki OKED bo'limi bo'yicha faol subyektlar vs shartnoma tuzilganlar; qator → shartnomasizlar ro'yxati. */
function OkedCard({ o, district }: { o: StatOked; district?: number }) {
  const { t } = useI18n();
  const [by, setBy] = useState<"sector" | "section">("sector");
  const [open, setOpen] = useState<{ sector?: number; section?: string; label: string } | null>(null);
  const rows = [...(by === "sector" ? o.sectors : o.sections)].sort((a, b) => b.total - a.total);
  const label = (k: number | string) => t((by === "sector" ? `sector_${k}` : `oked_s_${k === "?" ? "none" : k}`) as MessageKey);
  return <Box>
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
      <Typography sx={{ fontSize: 13 }}>{t("st3_oked_sum", { total: o.total.toLocaleString("ru-RU"), done: o.contracted.toLocaleString("ru-RU"),
        pct: o.pct ?? 0, idle: o.idle.toLocaleString("ru-RU") })}</Typography>
      <Box sx={{ flex: 1 }} />
      <ToggleButtonGroup size="small" exclusive value={by} onChange={(_, v) => v && setBy(v)}>
        <ToggleButton value="sector" sx={{ py: 0.25 }}>{t("st3_oked_by_sector")}</ToggleButton>
        <ToggleButton value="section" sx={{ py: 0.25 }}>{t("st3_oked_by_section")}</ToggleButton>
      </ToggleButtonGroup>
    </Stack>
    <Stack spacing={0.5} sx={{ maxHeight: 320, overflowY: "auto" }}>
      {rows.map((r) => { const pct = r.total ? Math.round((100 * r.contracted) / r.total) : 0;
        return <Tooltip key={String(r.key)} title={t("st3_oked_open")}><Box data-oked={r.key} onClick={() => setOpen({ ...(by === "sector" ? { sector: Number(r.key) } : { section: String(r.key) }), label: label(r.key) })}
          sx={{ display: "grid", gridTemplateColumns: "minmax(0, 190px) 1fr 130px", gap: 1, alignItems: "center", fontSize: 13, cursor: "pointer", borderRadius: 1, px: 0.5, "&:hover": { bgcolor: "action.hover" } }}>
          <Typography noWrap sx={{ fontSize: 13 }}>{by === "section" && r.key !== "?" ? `${r.key} · ` : ""}{label(r.key)}</Typography>
          <Box sx={{ height: 12, bgcolor: "#e6e9ec", borderRadius: 1, overflow: "hidden" }}><Box sx={{ width: `${pct}%`, height: "100%", bgcolor: "#2e9b58" }} /></Box>
          <Typography sx={{ fontSize: 12.5, fontFamily: "monospace", textAlign: "right" }}>{r.contracted.toLocaleString("ru-RU")}/{r.total.toLocaleString("ru-RU")} · {pct}%
            {r.in_process ? <Box component="span" sx={{ color: "secondary.main" }} title={t("st3_in_process")}> +{r.in_process}</Box> : null}</Typography>
        </Box></Tooltip>; })}
    </Stack>
    <Button size="small" sx={{ mt: 1 }} onClick={() => setOpen({ label: t("st3_oked_all") })} id="uncovered-all">{t("st3_oked_list")}</Button>
    {open && <UncoveredDialog q={{ district_id: district, sector: open.sector, section: open.section }} title={open.label} onClose={() => setOpen(null)} />}
  </Box>;
}

/** B4: Tuman × OKED bo'limi (A–U). Katak: imzolangan / reestrda · % (+ jarayonda); bosilsa — shartnomasizlar ro'yxati. */
function OkedTable({ tb }: { tb: StatOkedTable }) {
  const { t } = useI18n();
  const [sort, setSort] = useState<string | null>(null);
  const [open, setOpen] = useState<{ q: { district_id?: number; region_id?: number; section?: string }; label: string } | null>(null);
  const cols = [...tb.cols, "total"];
  const pctOf = (r: StatOkedTRow, k: string) => { const v = r.cells[k]; return v && v[0] ? (100 * v[1]) / v[0] : null; };
  const color = (p: number | null) => p == null ? undefined : p >= 70 ? "rgba(46,155,88,.22)" : p >= 40 ? "rgba(249,168,37,.25)" : "rgba(217,58,48,.18)";
  const colName = (k: string) => k === "total" ? t("st3_ot_total") : k === "?" ? t("st3_ot_none") : k;
  const colTitle = (k: string) => k === "total" ? t("st3_ot_total") : t(`oked_s_${k === "?" ? "none" : k}` as MessageKey);
  const byRegion = (rid: number) => {
    const ds = tb.districts.filter((d) => d.region_id === rid);
    return sort ? [...ds].sort((a, b) => (pctOf(a, sort) ?? 101) - (pctOf(b, sort) ?? 101)) : ds;
  };
  const cell = (r: StatOkedTRow, k: string) => {
    const v = r.cells[k];
    if (!v) return <TableCell key={k} />;
    const p = pctOf(r, k);
    const q = { ...(r.kind === "district" ? { district_id: r.id } : r.kind === "region" ? { region_id: r.id } : {}), ...(k === "total" ? {} : { section: k }) };
    return <TableCell key={k} align="center" data-cell={`${r.kind}-${r.id ?? 0}-${k}`} onClick={() => setOpen({ q, label: `${r.name || t("st3_ot_total")} · ${colTitle(k)}` })}
      sx={{ bgcolor: color(p), cursor: "pointer", whiteSpace: "nowrap", px: 0.75, "&:hover": { outline: "2px solid", outlineColor: "primary.main" } }}>
      <Box sx={{ fontSize: 12, fontFamily: "monospace" }}>{v[1].toLocaleString("ru-RU")}/{v[0].toLocaleString("ru-RU")}</Box>
      <Box sx={{ fontSize: 11.5, fontWeight: 700 }}>{p == null ? "—" : `${Math.round(p)}%`}
        {v[2] ? <Box component="span" sx={{ color: "secondary.main", fontWeight: 600 }} title={t("st3_in_process")}> +{v[2]}</Box> : null}</Box>
    </TableCell>;
  };
  const line = (r: StatOkedTRow, bold = false) => <TableRow key={`${r.kind}-${r.id ?? 0}`} data-row={r.kind} sx={bold ? { "& td": { fontWeight: 700, borderTop: 2, borderColor: "divider" } } : undefined}>
    <TableCell sx={{ position: "sticky", left: 0, bgcolor: "background.paper", zIndex: 1, whiteSpace: "nowrap", fontWeight: bold ? 700 : 400 }}>
      {r.name || t("st3_ot_total")}</TableCell>
    {r.has_reg ? cols.map((k) => cell(r, k)) : <TableCell colSpan={cols.length}><Typography variant="caption" color="text.secondary">{t("st3_ot_noreg")}</Typography></TableCell>}
  </TableRow>;
  return <Box>
    <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>{t("st3_ot_hint")}</Typography>
    <TableContainer sx={{ maxHeight: 560 }}><Table size="small" stickyHeader id="oked-table-grid">
      <TableHead><TableRow>
        <TableCell sx={{ position: "sticky", left: 0, zIndex: 3, bgcolor: "background.paper" }}>{t("district")}</TableCell>
        {cols.map((k) => <TableCell key={k} align="center" sx={{ fontWeight: 700, cursor: "pointer", px: 0.75 }} onClick={() => setSort(sort === k ? null : k)}>
          <Tooltip title={colTitle(k)}><span>{colName(k)}{sort === k ? " ↑" : ""}</span></Tooltip></TableCell>)}
      </TableRow></TableHead>
      <TableBody>
        {tb.regions.map((rg) => [...byRegion(rg.id!).map((d) => line(d)), ...(tb.regions.length > 1 || byRegion(rg.id!).length > 1 ? [line(rg, true)] : [])])}
        {tb.regions.length > 1 && line(tb.total, true)}
      </TableBody>
    </Table></TableContainer>
    {open && <UncoveredDialog q={open.q} title={open.label} onClose={() => setOpen(null)} />}
  </Box>;
}

function UncoveredDialog({ q, title, onClose }: { q: { district_id?: number; region_id?: number; sector?: number; section?: string }; title: string; onClose: () => void }) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<StatUncovered | null>(null);
  const pgU = usePaged(data?.rows);
  useEffect(() => { topicsApi.uncovered(q).then(setData).catch((e) => { toast(tErr(errorCode(e), errorMessage(e)), "error"); onClose(); }); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <Dialog open onClose={onClose} maxWidth="lg" fullWidth>
    <DialogTitle>{t("st3_uncovered_title")}: {title}{data ? ` — ${data.total.toLocaleString("ru-RU")}` : ""}</DialogTitle>
    <DialogContent dividers>
      {!data ? <CircularProgress size={22} /> : !data.rows.length ? <Typography color="text.secondary">{t("st3_empty")}</Typography> :
        <TableContainer><Table size="small" id="uncovered-table" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover", whiteSpace: "nowrap" } }}>
          <TableHead><TableRow>{["district", "stir", "name", "oked", "address", "phone", "director"].map((k) => <TableCell key={k}>{t(`st3_u_${k}` as MessageKey)}</TableCell>)}</TableRow></TableHead>
          <TableBody>{pgU.rows.map((r) => <TableRow key={r.id}>
            <TableCell>{r.district}</TableCell><TableCell sx={{ fontFamily: "monospace" }}>{r.stir}</TableCell>
            <TableCell>{r.name}{r.in_process && <Chip size="small" color="secondary" variant="outlined" label={t("st3_in_process")} sx={{ ml: 1 }} />}</TableCell>
            <TableCell sx={{ fontFamily: "monospace" }}>{r.oked ?? "—"}</TableCell><TableCell>{r.address ?? "—"}</TableCell>
            <TableCell>{r.phone ?? "—"}</TableCell><TableCell>{r.director ?? "—"}</TableCell>
          </TableRow>)}</TableBody></Table></TableContainer>}
      {pgU.pager}
      {data && data.total > data.rows.length && <Typography variant="caption" color="text.secondary">{t("st3_limit", { n: data.limit })}</Typography>}
    </DialogContent>
    <DialogActions><Button onClick={onClose}>{t("close")}</Button></DialogActions>
  </Dialog>;
}

/** «Hozirgi texnika»: «Mashinalar» bo'limi Texnika mavzusiga ko'chdi (qo'shish, tahrirlash, o'chirish — avvalgi huquqlar bilan). */
function FleetBlock(ref: RefData) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  return <Paper variant="outlined" sx={{ p: 1.5, mt: 2 }} id="fleet-block">
    <Stack direction="row" alignItems="center" sx={{ mb: open ? 1 : 0 }}>
      <Typography sx={{ fontWeight: 700, flex: 1 }}>{t("st3_fleet_title")}</Typography>
      <Button size="small" onClick={() => setOpen((o) => !o)}>{t(open ? "st3_hide" : "st3_show")}</Button>
    </Stack>
    {open && <VehiclesTab {...ref} />}
  </Paper>;
}

/** Mashina → kunlar: agentning kunlik varag'i ustunlari (B–AB). */
function TexDays({ recs, fmt }: { recs: StatRecord[]; fmt: Fmt }) {
  const { t } = useI18n();
  const cols: [string, StatUnit][] = [["t_total", "dur"], ["t_stop", "dur"], ["t_motor", "dur"], ["t_move", "dur"], ["t_idle", "dur"], ["gaz", "cnt"],
    ["poligon", "cnt"], ["km", "km"], ["fuel", "l"], ["trip_time", "dur"], ["trip_km", "km"], ["trip_fuel", "l"], ["stop_n", "cnt"], ["stop_t", "dur"],
    ["speed_n", "cnt"], ["sp1", "cnt"], ["sp2", "cnt"], ["sp3", "cnt"]];
  return <>
    <TableHead><TableRow>{["day", "driver", "mfy", "start", "end"].map((c) => <TableCell key={c}>{t(`st3_td_${c}` as MessageKey)}</TableCell>)}
      {cols.map(([k]) => <TableCell key={k} align="right">{t(`st3_k_${k}` as MessageKey)}</TableCell>)}
      <TableCell>{t("st3_td_stuck")}</TableCell><TableCell>{t("st3_td_note")}</TableCell></TableRow></TableHead>
    <TableBody>{recs.map((r) => { const st = r.stuck as { since: string | null; days: number | null } | null;
      return <TableRow key={String(r.id)} sx={{ bgcolor: r.went ? undefined : "#fce4d6" }}>
        <TableCell sx={{ whiteSpace: "nowrap" }}>{dmy(String(r.day))}</TableCell><TableCell>{(r.driver as string) ?? "—"}</TableCell>
        <TableCell>{r.mfy === "legal" ? t("st3_td_legal") : (r.mfy as string) || "—"}</TableCell>
        <TableCell>{(r.start as string) ?? "—"}</TableCell><TableCell>{(r.end as string) ?? "—"}</TableCell>
        {cols.map(([k, u]) => <TableCell key={k} align="right" sx={{ fontFamily: "monospace" }}>{fmt(r[k] as number | null, u)}</TableCell>)}
        <TableCell sx={{ whiteSpace: "nowrap" }}>{st ? `${st.since ? dmy(st.since) : t("st3_td_nodata")}${st.days ? ` · ${st.days} ${t("st3_u_day")}` : ""}` : ""}</TableCell>
        <TableCell>{r.has_gps === false ? t("st3_td_nogps") : r.final === false ? t("st3_td_notfinal") : ""}</TableCell>
      </TableRow>; })}</TableBody>
  </>;
}

/** S5: xodim yozuvlari — vaqt, ko'rsatkich, hujjat raqami, korxona. */
function RoleRecs({ recs, company }: { recs: StatRecord[]; company: (r: StatRecord) => ReactNode }) {
  const { t } = useI18n();
  return <>
    <TableHead><TableRow>{["at", "action", "ref"].map((c) => <TableCell key={c}>{t(`st3_w_${c}` as MessageKey)}</TableCell>)}
      <TableCell>{t("st3_i_customer")}</TableCell></TableRow></TableHead>
    <TableBody>{recs.map((r) => <TableRow key={String(r.id)} data-m={String(r.m)}>
      <TableCell sx={{ whiteSpace: "nowrap" }}>{dt(String(r.at))}</TableCell>
      <TableCell>{t(`st3_k_${r.m}` as MessageKey)}</TableCell>
      <TableCell sx={{ fontFamily: "monospace" }}>{String(r.ref ?? "—")}</TableCell>
      <TableCell>{r.customer_id ? company(r) : "—"}</TableCell>
    </TableRow>)}</TableBody>
  </>;
}

/** Xodim → amallar: shartnoma tarixi, murojaat holatlari, Vaziyat hodisalari va smenalar. */
function WrkRecs({ recs, company }: { recs: StatRecord[]; company: (r: StatRecord) => ReactNode }) {
  const { t } = useI18n();
  const act = (r: StatRecord) => r.src === "contract" ? t(`ce_ev_${r.action}` as MessageKey) : r.src === "request" ? t(`s_${r.action}` as MessageKey)
    : r.src === "situation" ? t(`k_${r.action}` as MessageKey) : t(`st3_w_${r.action}` as MessageKey);
  return <>
    <TableHead><TableRow>{["at", "src", "action", "ref"].map((c) => <TableCell key={c}>{t(`st3_w_${c}` as MessageKey)}</TableCell>)}</TableRow></TableHead>
    <TableBody>{recs.map((r) => <TableRow key={String(r.id)} data-src={String(r.src)}>
      <TableCell sx={{ whiteSpace: "nowrap" }}>{dt(String(r.at))}</TableCell>
      <TableCell><Chip size="small" variant="outlined" color={r.action === "late" ? "error" : "default"} label={t(`st3_w_${r.src}` as MessageKey)} /></TableCell>
      <TableCell>{act(r)}</TableCell>
      <TableCell>{r.src !== "situation" && r.customer_id ? <>{String(r.ref ?? "")} · {company({ ...r, customer: t("st3_i_customer") })}</> : String(r.ref ?? "")}</TableCell>
    </TableRow>)}</TableBody>
  </>;
}

/** Xodim → korxonalar: joylashuvni tasdiqlagani / o'zgartirgani, Platforma ID bilan tuzgani. */
function IdentRecs({ recs, company }: { recs: StatRecord[]; company: (r: StatRecord) => ReactNode }) {
  const { t } = useI18n();
  const LOC: Record<string, "success" | "warning" | "default"> = { confirmed: "success", pending: "warning", none: "default" };
  return <>
    <TableHead><TableRow>{["customer", "number", "loc", "as"].map((c) => <TableCell key={c}>{t(`st3_i_${c}` as MessageKey)}</TableCell>)}
      <TableCell>Platforma ID</TableCell><TableCell>{t("st3_w_at")}</TableCell></TableRow></TableHead>
    <TableBody>{recs.map((r) => <TableRow key={String(r.id)} data-as={String(r.as)}>
      <TableCell>{company(r)}</TableCell><TableCell sx={{ fontFamily: "monospace" }}>{String(r.number ?? "—")}</TableCell>
      <TableCell><Chip size="small" color={LOC[String(r.loc)] ?? "default"} label={t(`st3_i_loc_${r.loc}` as MessageKey)} /></TableCell>
      <TableCell>{t(`st3_sc_${r.as}` as MessageKey)}</TableCell>
      <TableCell sx={{ fontFamily: "monospace" }}>{String(r.platform_id ?? "—")}</TableCell>
      <TableCell sx={{ whiteSpace: "nowrap" }}>{dt(r.at as string | null)}</TableCell>
    </TableRow>)}</TableBody>
  </>;
}

/** MFY → kunlar: agentning «Соатлик» qatorlari (B texnika, C МФЙ — sarlavhada, birinchi kirish, Кечаги якун, nazorat soatlari,
 * Кунлик қамров, ташқари / ичида вақт). Bir kunda bir necha texnika bo'lsa — kun ustunlari birlashtiriladi. */
function CovDays({ recs, fmt, cps }: { recs: StatRecord[]; fmt: Fmt; cps: string[] }) {
  const { t } = useI18n();
  return <>
    <TableHead><TableRow><TableCell>{t("st3_td_day")}</TableCell><TableCell>{t("st3_cd_vehicle")}</TableCell><TableCell>{t("st3_cd_first")}</TableCell>
      <TableCell align="right">{t("st3_k_c_y")}</TableCell>
      {cps.map((c) => <TableCell key={c} align="right">{t("st3_k_cp", { t: c })}</TableCell>)}
      <TableCell align="right">{t("st3_k_c_day")}</TableCell><TableCell align="right">{t("st3_k_c_out")}</TableCell><TableCell align="right">{t("st3_k_c_in")}</TableCell>
    </TableRow></TableHead>
    <TableBody>{recs.map((r) => { const span = r.first ? Number(r.n) : 0; const cpv = (r.cps as (number | null)[]) ?? []; const same = (r.same as boolean[]) ?? [];
      const top = { rowSpan: span, sx: { fontFamily: "monospace" } } as const;
      return <TableRow key={String(r.id)} data-day={String(r.day)}>
        {span > 0 && <TableCell rowSpan={span} sx={{ whiteSpace: "nowrap" }}>{dmy(String(r.day))}{r.final === false && <Typography variant="caption" color="text.secondary" sx={{ display: "block" }}>{t("st3_cd_notfinal")}</Typography>}</TableCell>}
        <TableCell sx={{ whiteSpace: "nowrap" }}>{r.vehicle ? String(r.vehicle).replace("  (SmartGPS'да йўқ)", ` (${t("st3_cd_nolink")})`) : "—"}</TableCell>
        <TableCell>{(r.first_in as string) ?? "—"}</TableCell>
        {span > 0 && <><TableCell align="right" {...top}>{fmt(r.c_y as number | null, "pct")}</TableCell>
          {cps.map((c, i) => <TableCell key={c} align="right" rowSpan={span} sx={{ fontFamily: "monospace", bgcolor: same[i] && i > 0 ? "#fce4d6" : undefined }}>{fmt(cpv[i], "pct")}</TableCell>)}
          <TableCell align="right" {...top}>{fmt(r.c_day as number | null, "pct")}</TableCell></>}
        <TableCell align="right" sx={{ fontFamily: "monospace" }}>{fmt(r.c_out as number | null, "dur")}</TableCell>
        <TableCell align="right" sx={{ fontFamily: "monospace" }}>{fmt(r.c_in as number | null, "dur")}</TableCell>
      </TableRow>; })}</TableBody>
  </>;
}

/** МСП / konteyner → kunlar: holat (agent ranglari), biriktirilgan texnika, xizmat tashriflari. */
function ObjDays({ recs }: { recs: StatRecord[] }) {
  const { t } = useI18n();
  const hms = (s: number) => `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  return <>
    <TableHead><TableRow><TableCell>{t("st3_td_day")}</TableCell><TableCell>{t("sch_col_status")}</TableCell><TableCell>{t("obj_col_plan")}</TableCell>
      <TableCell>{t("obj_col_visits")}</TableCell></TableRow></TableHead>
    <TableBody>{recs.map((r) => { const [bg, fg] = OBJ_COLOR[String(r.status)] ?? OBJ_COLOR.yoq;
      const vs = (r.visits as { unit: string; in: string | null; out: string | null; dur_s: number }[]) ?? [];
      return <TableRow key={String(r.id)} data-status={String(r.status)}>
        <TableCell sx={{ whiteSpace: "nowrap" }}>{dmy(String(r.day))}</TableCell>
        <TableCell><Chip size="small" sx={{ bgcolor: bg, color: fg, fontWeight: 700 }}
          label={`${t(`obj_st_${r.status}` as MessageKey)}${r.status === "boshqa" && r.other ? `: ${r.other}` : ""}`} /></TableCell>
        <TableCell sx={{ fontFamily: "monospace" }}>{String(r.plan ?? "")}</TableCell>
        <TableCell>{vs.map((v, j) => <Typography key={j} variant="body2" sx={{ whiteSpace: "nowrap" }}><b>{v.unit}</b> {v.in}–{v.out ?? ""} · {hms(v.dur_s)}</Typography>)}</TableCell>
      </TableRow>; })}</TableBody>
  </>;
}

function DrillTable({ topic, data, drill, setDrill, drillData, sortKey, fmt, onAll, sub, setSub, hideSub, pinned, onPin, body }: {
  topic: StatTopic; data: StatTopicData; drill: Drill;
  setDrill: (v: Drill) => void; drillData: StatDrill | null; sortKey: string | null; fmt: Fmt; onAll: () => void;
  sub: StatCovSub; setSub: (v: StatCovSub) => void; hideSub?: boolean;
  /** Qamrov: tepadagi KPI'lar (📌) va tuman pog'onasidagi o'z jadvali (MFY — agent varaqlari) */
  pinned?: string[]; onPin?: (k: string) => void; body?: ReactNode }) {
  const { t } = useI18n();
  const [sort, setSort] = useState<{ key: string; asc: boolean } | null>(null);
  useEffect(() => { if (sortKey) setSort({ key: sortKey, asc: !BAD_UP.has(sortKey) }); }, [sortKey]);
  const cov = topic === "cov";
  // Qamrov: har tab faqat o'z ustunlari (MFY / МСП / konteyner)
  const dcols = cov ? dcolsOf(topic, data).filter(([k]) => covSubOf(k) === sub) : dcolsOf(topic, data);
  const role = isRole(topic);
  const scols: [string, StatUnit | "h"][] = role ? (topic === "r_all" ? (RCOLS.r_all ?? []).slice(1) : RCOLS[topic] ?? []) : !cov ? SCOLS[topic] ?? [] : sub === "mfy"
    ? [["c_sticks", "cnt"], ["c_passed", "cnt"], ["c_left", "cnt"], ["c_fast", "cnt"], ["c_pct", "pct"], ["c_y", "pct"],
      ...(data.checkpoints ?? []).map((_, i): [string, StatUnit] => [`cp${i + 1}`, "pct"]), ["c_day", "pct"], ["c_in", "dur"]]
    : OBJ_K.map((o) => [o, o === "pct" ? "pct" : "cnt"]);
  const color = TOPIC_COLOR[topic];
  // Doiradagi tumanlar bitta viloyatda bo'lsa — viloyat pog'onasi o'tkazib yuboriladi (nomi yo'l ko'rsatkichida qoladi)
  const multi = data.regions.length > 1;
  const region = drill.r ?? (multi ? null : data.regions[0] ?? null);
  const atRegions = multi && !drill.r && !drill.d;
  const hint = atRegions ? t("st3_hint_reg") : !drill.d ? t("st3_hint_d") : body ? t("st3_pick_mahalla") : !drill.s ? t(cov ? "st3_cov_hint_m" : topic === "wrk" ? "st3_hint_w" : role ? "st3_hint_role" : "st3_hint_s") : t("st3_hint_r");
  const crumb = (label: string, active: boolean, go: () => void) => active ? <Link component="button" onClick={go}>{label}</Link>
    : <Typography fontWeight={700} fontSize={14}>{label}</Typography>;
  const crumbs = <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
    <Breadcrumbs sx={{ flex: 1, fontSize: 14 }}>
      {multi && crumb(t("st3_all_regions"), !atRegions, onAll)}
      {region && crumb(region.name, !!drill.d, () => { if (!multi && !cov) onAll(); else setDrill({ r: region, d: null, s: null }); })}
      {drill.d && crumb(drill.d.name, !!drill.s, () => setDrill({ r: drill.r, d: drill.d, s: null }))}
      {drill.s && <Typography fontWeight={700} fontSize={14}>{drill.s.name}</Typography>}
    </Breadcrumbs>
    {cov && drill.d && !hideSub && <ToggleButtonGroup size="small" exclusive value={sub} onChange={(_, v: StatCovSub | null) => v && setSub(v)} id="stats-cov-sub">
      <ToggleButton value="mfy" sx={{ py: 0.25 }}>{t("st3_cov_mfy")}</ToggleButton>
      <ToggleButton value="msp" sx={{ py: 0.25 }}>МСП</ToggleButton>
      <ToggleButton value="kon" sx={{ py: 0.25 }}>{t("obj_kind_kon")}</ToggleButton>
    </ToggleButtonGroup>}
    <Typography variant="caption" color="text.secondary">{hint}</Typography>
  </Stack>;
  // 📌 — Qamrovda ustunni tepaga KPI qilish (МСП / konteyner obyektlari jadvalida kalit tab prefiksisiz)
  const pin = (key: string) => {
    if (!onPin) return null;
    const k = cov && sub !== "mfy" && !key.startsWith(`${sub}_`) ? `${sub}_${key}` : key;
    const on = !!pinned?.includes(k);
    return <Tooltip title={t(on ? "st3_kpi_unpin" : "st3_kpi_pin")}><IconButton size="small" className={on ? "pin on" : "pin"} data-pin={k}
      onClick={(e) => { e.stopPropagation(); onPin(k); }} sx={{ p: 0.25, ml: 0.25, color: on ? "primary.main" : "text.disabled" }}>
      {on ? <PinnedIcon sx={{ fontSize: 15 }} /> : <PinIcon sx={{ fontSize: 15 }} />}</IconButton></Tooltip>;
  };
  const head = (key: string, label: string) => <TableCell align="right" sortDirection={sort?.key === key ? (sort.asc ? "asc" : "desc") : false}>
    <TableSortLabel active={sort?.key === key} direction={sort?.key === key && !sort.asc ? "desc" : "asc"}
      onClick={() => setSort((s) => ({ key, asc: s?.key === key ? !s.asc : true }))}>{label}</TableSortLabel>{pin(key)}</TableCell>;
  const order = <T,>(rows: T[], val: (r: T) => number | string | null) => !sort ? rows : [...rows].sort((a, b) => {
    const p = val(a), q = val(b); const c = p == null ? 1 : q == null ? -1 : p < q ? -1 : p > q ? 1 : 0; return sort.asc ? c : -c; });
  const sx = { "& th": { fontWeight: 700, bgcolor: "action.hover", whiteSpace: "nowrap" },
    "& th .pin:not(.on)": { opacity: 0 }, "& th:hover .pin": { opacity: 1 } };
  const colLabel = (k: string) => cov && sub !== "mfy" ? t(OBJ_LABEL[k.replace(/^(msp|kon)_/, "") as (typeof OBJ_K)[number]]) : kLabel(t, k, data.checkpoints);
  if (drill.d && body) return <>{crumbs}{body}</>;

  if (!drill.d) {
    type U = { key: number; name: string; sub?: number; values: Record<string, number | null>; trend: number[]; go: () => void };
    const units: U[] = atRegions
      ? data.regions.map((r) => ({ key: r.region_id, name: r.name, sub: r.districts, values: r.values, trend: r.trend, go: () => setDrill({ r, d: null, s: null }) }))
      : data.districts.filter((d) => !region || d.region_id == null || d.region_id === region.region_id)
        .map((d) => ({ key: d.district_id, name: d.name, values: d.values, trend: d.trend, go: () => setDrill({ r: region, d, s: null }) }));
    const rows = order(units, (r) => sort?.key === "name" ? r.name : r.values[sort?.key ?? ""] ?? null);
    return <>{crumbs}<TableContainer><Table size="small" sx={sx} id={atRegions ? "stats-regions" : "stats-districts"}>
      <TableHead><TableRow><TableCell><TableSortLabel active={sort?.key === "name"} direction={sort?.key === "name" && !sort.asc ? "desc" : "asc"}
        onClick={() => setSort((s) => ({ key: "name", asc: s?.key === "name" ? !s.asc : true }))}>{t(atRegions ? "st3_region" : "st3_district")}</TableSortLabel></TableCell>
        {dcols.map(([k]) => head(k, colLabel(k)))}<TableCell>{t("st3_trend8")}</TableCell></TableRow></TableHead>
      <TableBody>{rows.map((r) => { const mx = Math.max(1, ...r.trend);
        return <TableRow key={r.key} hover sx={{ cursor: "pointer" }} onClick={r.go} data-row={r.name}>
          <TableCell sx={{ fontWeight: 600, color: "primary.main", whiteSpace: "nowrap" }}>{r.name}
            {r.sub != null && <Box component="span" sx={{ ml: 0.75, fontSize: 12, color: "text.secondary", fontWeight: 400 }}>{t("st3_n_districts", { n: r.sub })}</Box>}</TableCell>
          {dcols.map(([k, u]) => <TableCell key={k} align="right" sx={{ fontFamily: "monospace", bgcolor: sort?.key === k ? alpha(color, 0.06) : undefined }}>{fmt(r.values[k], u)}</TableCell>)}
          <TableCell><Stack direction="row" spacing={0.3} alignItems="flex-end" sx={{ height: 20 }}>
            {r.trend.map((v, i) => <Box key={i} sx={{ width: 6, height: Math.max(1, (v / mx) * 20), bgcolor: color, opacity: 0.8, borderRadius: 0.3 }} />)}</Stack></TableCell>
        </TableRow>; })}
        {cov && rows.length > 1 && (() => {  // «Jami» — shu pog'ona (viloyat qatori yoki doira bo'yicha KPI qiymatlari)
          const tot = !atRegions && region ? data.regions.find((x) => x.region_id === region.region_id)?.values ?? {}
            : Object.fromEntries(data.kpis.map((k) => [k.key, k.value]));
          return <TableRow id="stats-total" sx={{ "& td": { fontWeight: 800, borderTop: 2, borderColor: "divider" } }}>
            <TableCell>{t("st3_total")}</TableCell>
            {dcols.map(([k, u]) => <TableCell key={k} align="right" sx={{ fontFamily: "monospace" }}>{fmt(tot[k], u)}</TableCell>)}<TableCell /></TableRow>;
        })()}</TableBody></Table></TableContainer></>;
  }
  if (!drillData) return <>{crumbs}<CircularProgress size={20} /></>;
  if (cov && drillData.level === "staff") {
    const rows = order(drillData.rows as StatStaffRow[], (r) => sort?.key === "name" ? r.name : r.values[sort?.key ?? ""] ?? null);
    const lbl = (k: string) => sub === "mfy" ? kLabel(t, k, data.checkpoints) : t(OBJ_LABEL[k as (typeof OBJ_K)[number]]);
    return <>{crumbs}{!rows.length ? <Typography color="text.secondary">{t("st3_empty")}</Typography> :
      <TableContainer><Table size="small" sx={sx} id="stats-staff"><TableHead><TableRow>
        <TableCell>{sub === "mfy" ? t("st3_cov_mfy") : t("obj_col_name")}</TableCell>
        {scols.map(([k]) => head(k, lbl(k)))}
        {sub === "mfy" && <><TableCell>{t("st3_cov_fast_ids")}</TableCell><TableCell>{t("st3_cov_left_ids")}</TableCell></>}</TableRow></TableHead>
        <TableBody>{rows.map((r) => <TableRow key={r.user_id} hover sx={{ cursor: "pointer" }} onClick={() => setDrill({ r: drill.r, d: drill.d, s: r })} data-row={r.name}>
          <TableCell sx={{ fontWeight: 600, color: "primary.main", whiteSpace: "nowrap" }}>{r.name}</TableCell>
          {scols.map(([k, u]) => <TableCell key={k} align="right" sx={{ fontFamily: "monospace" }}>{fmt(r.values[k], u)}</TableCell>)}
          {sub === "mfy" && <>
            <TableCell sx={{ fontSize: 12, maxWidth: 220 }}>{r.fast_ids || ""}</TableCell>
            <TableCell sx={{ fontSize: 12, maxWidth: 320 }}><Tooltip title={r.week ? `${t("st3_cov_week")}: ${dmy(r.week)}` : ""}><span>{r.left_ids || ""}</span></Tooltip></TableCell>
          </>}
        </TableRow>)}</TableBody></Table></TableContainer>}</>;
  }
  if (drillData.level === "staff") {
    const rows = order(drillData.rows as StatStaffRow[], (r) => sort?.key === "name" ? r.name : r.values[sort?.key ?? ""] ?? null);
    return <>{crumbs}{!rows.length ? <Typography color="text.secondary">{t("st3_empty")}</Typography> :
      <TableContainer><Table size="small" sx={sx} id="stats-staff"><TableHead><TableRow><TableCell>{t(topic === "tex" ? "st3_vehicle" : "st3_staff")}</TableCell><TableCell>{t(topic === "tex" ? "st3_model" : "st3_role")}</TableCell>
        {scols.map(([k]) => head(k, role ? kLabel(t, k) : t(`${topic === "tex" ? (k === "stuck" ? "st3_j_" : "st3_k_") : "st3_sc_"}${k}` as MessageKey)))}
        {topic === "wrk" && <TableCell>{t("st3_sc_last")}</TableCell>}</TableRow></TableHead>
        <TableBody>{rows.map((r) => <TableRow key={r.user_id} hover sx={{ cursor: "pointer" }} onClick={() => setDrill({ r: drill.r, d: drill.d, s: r })} data-row={r.name}>
          <TableCell sx={{ fontWeight: 600, color: "primary.main" }}>{r.name}</TableCell>
          <TableCell>{topic === "tex" ? r.model ?? "—" : r.role ? t(`r_${r.role}` as MessageKey) : "—"}</TableCell>
          {scols.map(([k, u]) => <TableCell key={k} align="right" sx={{ fontFamily: "monospace" }}>{fmt(r.values[k], u)}</TableCell>)}
          {topic === "wrk" && <TableCell sx={{ whiteSpace: "nowrap" }}>{dt(r.last ?? null)}</TableCell>}
        </TableRow>)}</TableBody></Table></TableContainer>}</>;
  }
  const allRecs = drillData.rows as StatRecord[];
  const company = (r: StatRecord) => <Link component={RouterLink} to={`/admin/korxona/${r.customer_id}`}>{String(r.customer)}</Link>;
  const KIND_COLOR: Record<string, "success" | "warning" | "error" | "default"> = { done: "success", progress: "warning", overdue: "error", failed: "default" };
  const CT_COLOR: Record<string, "success" | "warning" | "error" | "info" | "primary" | "secondary" | "default"> = { approved: "success", signed: "warning",
    returned: "error", review: "info", ready: "primary", sent: "secondary" };
  return <>{crumbs}{!allRecs.length ? <Typography color="text.secondary">{t("st3_empty")}</Typography> :
    <Paged items={allRecs} off={cov && sub === "mfy"}>{(recs) => <TableContainer><Table size="small" sx={sx} id="stats-records">
      {topic === "tex" ? <TexDays recs={recs} fmt={fmt} /> : role ? <RoleRecs recs={recs} company={company} /> : cov ? (sub === "mfy" ? <CovDays recs={recs} fmt={fmt} cps={data.checkpoints ?? []} />
        : <ObjDays recs={recs} />) : topic === "wrk" ? <WrkRecs recs={recs} company={company} /> : topic === "ident" ? <IdentRecs recs={recs} company={company} /> : topic === "ctr" ? <>
        <TableHead><TableRow>{["ctr_number", "customer", "day", "type", "status", "stages", "days", "valid_to"].map((c) => <TableCell key={c}>{t(`st3_r_${c}` as MessageKey)}</TableCell>)}</TableRow></TableHead>
        <TableBody>{recs.map((r) => <TableRow key={String(r.id)}>
          <TableCell sx={{ fontFamily: "monospace" }}>{String(r.number ?? `#${r.id}`)}</TableCell><TableCell>{company(r)}</TableCell>
          <TableCell>{dmy(String(r.day))}</TableCell><TableCell>{t(`ct_${r.type}` as MessageKey)}</TableCell>
          <TableCell><Chip size="small" color={CT_COLOR[String(r.status)] ?? "default"} label={t(`cs_${r.status}` as MessageKey)} />
            {r.paper_reason ? <Typography variant="caption" display="block" color="warning.main">{t(`pr_${r.paper_reason}` as MessageKey)}</Typography> : null}</TableCell>
          <TableCell sx={{ fontSize: 12 }}>{((r.stages as string[] | undefined) ?? []).map((x) => t(`st3_k_${x}` as MessageKey)).join(" → ") || "—"}</TableCell>
          <TableCell>{r.days != null ? fmt(Number(r.days), "day") : "—"}</TableCell>
          <TableCell>{dmy(String(r.valid_to))}</TableCell>
        </TableRow>)}</TableBody></> : topic === "req" ? <>
        <TableHead><TableRow>{["number", "customer", "created", "status", "finished", "as"].map((c) => <TableCell key={c}>{t(`st3_r_${c}` as MessageKey)}</TableCell>)}</TableRow></TableHead>
        <TableBody>{recs.map((r) => <TableRow key={String(r.id)}>
          <TableCell sx={{ fontFamily: "monospace" }}>{String(r.number ?? `#${r.id}`)}</TableCell><TableCell>{company(r)}</TableCell>
          <TableCell>{dt(r.created_at as string)}</TableCell>
          <TableCell><Chip size="small" color={KIND_COLOR[String(r.kind)]} label={t(`st3_s_${r.kind}` as MessageKey)} /></TableCell>
          <TableCell>{dt(r.finished_at as string | null)}</TableCell><TableCell>{t(`st3_as_${r.as}` as MessageKey)}</TableCell>
        </TableRow>)}</TableBody></> : <>
        <TableHead><TableRow>{["doc", "customer", "paid_on", "amount", "source", "status"].map((c) => <TableCell key={c} align={c === "amount" ? "right" : undefined}>{t(`st3_r_${c}` as MessageKey)}</TableCell>)}</TableRow></TableHead>
        <TableBody>{recs.map((r) => <TableRow key={String(r.id)} sx={{ opacity: r.cancelled ? 0.6 : 1 }}>
          <TableCell sx={{ fontFamily: "monospace" }}>{String(r.doc_no ?? `#${r.id}`)}</TableCell><TableCell>{company(r)}</TableCell>
          <TableCell>{dmy(String(r.paid_on))}</TableCell><TableCell align="right" sx={{ fontFamily: "monospace" }}>{fmt(r.amount as number, "som")}</TableCell>
          <TableCell>{t(`st3_ps_${r.source}` as MessageKey)}</TableCell>
          <TableCell><Chip size="small" color={r.cancelled ? "error" : "success"} variant="outlined" label={t(r.cancelled ? "st3_r_cancelled" : "st3_r_active")} /></TableCell>
        </TableRow>)}</TableBody></>}
    </Table></TableContainer>}</Paged>}
    {allRecs.length >= (drillData.limit ?? Infinity) && <Typography variant="caption" color="text.secondary">{t("st3_limit", { n: drillData.limit ?? 0 })}</Typography>}
  </>;
}
