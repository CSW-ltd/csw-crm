/** W1: GPS «kitob» 1-ekran — Respublika → Viloyat → Tumanlar matritsasi (wireframe «Main»).
 * Admin › Statistika › Qamrov (tuman tanlanmaganda) va dispatch «Qamrov (umumiy)»da bitta komponent: KPI qatori (foydalanuvchi
 * tanlaydi), matritsa (saralash, 📌 — KPI'ga), «Жами», 8 haftalik trend, grafiklar. Tuman qatori — onDistrict (tuman ko'rinishi). */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Box, Breadcrumbs, Button, CircularProgress, IconButton, Link, Paper, Stack, Tooltip, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import PinIcon from "@mui/icons-material/PushPinOutlined";
import PinnedIcon from "@mui/icons-material/PushPin";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { PeriodFilter, usePeriod } from "@/components/PeriodFilter";
import { Pct, XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { BookMatrix, BookRow, BookVals } from "@/types";
import { Card, LineChart, StackBars } from "./charts";
import { KPI_MAX, KpiStrip, type KpiLevel, type KpiMeta } from "./KpiStrip";
import { useStatFmt, type Fmt } from "./statFmt";

type Q = Record<string, string | number | undefined>;
const PCT_KEYS = new Set(["c_pct", "c_day", "msp_pct", "kon_pct"]);
const OBJ_COLORS = ["#2e9b58", "#f9a825", "#d93a30"];

export function CovBook({ params, region, setRegion, onDistrict, showPeriod }: {
  params?: Q; region?: number | null; setRegion?: (id: number | null) => void; onDistrict: (id: number, name: string) => void; showPeriod?: boolean }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const own = usePeriod("week");
  const q = params ?? own.params;
  const [data, setData] = useState<BookMatrix | null>(null);
  const [loading, setLoading] = useState(false);
  const [pinned, setPinned] = useState<string[]>([]);
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [regionOwn, setRegionOwn] = useState<number | null>(null);
  const reg = region !== undefined ? region : regionOwn;
  const pickRegion = setRegion ?? setRegionOwn;
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const key = JSON.stringify(q);

  useEffect(() => {
    let off = false;
    setLoading(true);
    gpsApi.bookMatrix(q).then((r) => { if (!off) { setData(r); setPinned(r.pinned); } }).catch(fail).finally(() => { if (!off) setLoading(false); });
    return () => { off = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const opts: KpiMeta[] = useMemo(() => (data?.cols ?? []).map((c) => ({ ...c, label: t(`bk_${c.key}` as MessageKey) })), [data, t]);
  const savePins = (keys: string[]) => {
    const prev = pinned;
    setPinned(keys);
    gpsApi.bookKpis(keys).then((r) => setPinned(r.pinned)).catch((e) => { setPinned(prev); fail(e); });
  };
  const togglePin = (k: string) => {
    if (pinned.includes(k)) savePins(pinned.filter((x) => x !== k));
    else if (pinned.length < KPI_MAX) savePins([...pinned, k]);
    else toast(t("st3_kpi_add_hint"), "warning");
  };
  const [zipping, setZipping] = useState(false);
  const zip = async () => { setZipping(true); try { await gpsApi.bookAgentZip(q); } catch (e) { fail(e); } finally { setZipping(false); } };

  if (!data) return <CircularProgress size={24} />;
  // daraja: bitta viloyat bo'lsa — darhol uning tumanlari; viloyat tanlangan — tumanlar; aks holda — viloyatlar
  const oneRegion = data.regions.length <= 1;
  const regRow = reg != null ? data.regions.find((r) => r.region_id === reg) ?? null : oneRegion ? data.regions[0] ?? null : null;
  const showDistricts = !!regRow || oneRegion;
  const rows = showDistricts ? data.districts.filter((d) => !regRow || d.region_id === regRow.region_id) : data.regions;
  const total: KpiLevel = regRow ? { name: regRow.name, values: regRow.values, prev: regRow.prev }
    : { name: t("st3_republic"), values: Object.fromEntries(data.kpis.map((k) => [k.key, k.value])), prev: Object.fromEntries(data.kpis.map((k) => [k.key, k.prev])) };

  return <Stack spacing={1.5} id="cov-book" sx={{ opacity: loading ? 0.55 : 1, transition: "opacity .2s" }}>
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
      {(showPeriod ?? !params) && <PeriodFilter p={own} id="book-period" />}
      <Breadcrumbs id="book-crumbs" sx={{ fontWeight: 600 }}>
        {regRow && !oneRegion ? <Link component="button" underline="hover" onClick={() => pickRegion(null)}>{t("st3_republic")}</Link>
          : <Typography fontWeight={700}>{oneRegion && regRow ? regRow.name : t("st3_republic")}</Typography>}
        {regRow && !oneRegion && <Typography fontWeight={700}>{regRow.name}</Typography>}
      </Breadcrumbs>
      <Typography variant="body2" color="text.secondary">{data.from.split("-").reverse().join(".")} — {data.to.split("-").reverse().join(".")}</Typography>
      <Box sx={{ flex: 1 }} />
      <Tooltip title={t("st3_agent_zip_hint")}><span><Button variant="outlined" size="small" startIcon={<DownloadIcon />} disabled={zipping}
        onClick={zip} id="book-zip">{t("bk_zip")}</Button></span></Tooltip>
    </Stack>
    <KpiStrip opts={opts} keys={pinned} setKeys={savePins} level={total} fmt={fmt} sortKey={sortKey} onSort={setSortKey}
      prevFrom={data.prev_from} prevTo={data.prev_to} id="book-kpis" />
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <CovMatrix rows={rows} total={total} districts={showDistricts} fmt={fmt} sortKey={sortKey} setSortKey={setSortKey} pinned={pinned} onPin={togglePin}
        onRow={(r) => (showDistricts ? onDistrict(r.district_id!, r.name) : pickRegion(r.region_id ?? null))} />
    </Paper>
    <BookCharts data={data} fmt={fmt} />
  </Stack>;
}

/** Matritsa: qator — viloyat yoki tuman; ustunlar — agent ko'rsatkichlari; sarlavha bosilsa saralanadi, 📌 — KPI'ga. */
export function CovMatrix({ rows, total, districts, fmt, sortKey, setSortKey, pinned, onPin, onRow }: {
  rows: BookRow[]; total: KpiLevel; districts: boolean; fmt: Fmt; sortKey: string | null; setSortKey: (k: string | null) => void;
  pinned: string[]; onPin: (k: string) => void; onRow: (r: BookRow) => void }) {
  const { t } = useI18n();
  const cols = ["c_pct", "c_day", "c_left", "msp_pct", "kon_pct", "went_avg", "stuck"];
  const sorted = useMemo(() => !sortKey ? rows : [...rows].sort((a, b) => (b.values[sortKey] ?? -1) - (a.values[sortKey] ?? -1)), [rows, sortKey]);
  const head = (k: string) => {
    const on = pinned.includes(k);
    return <XTh key={k} num w={k === "went_avg" ? 120 : 96} onClick={() => setSortKey(sortKey === k ? null : k)}
      sx={{ cursor: "pointer", whiteSpace: "pre-line", color: sortKey === k ? "primary.main" : undefined }}>
      <Stack direction="row" alignItems="center" justifyContent="flex-end" spacing={0.25}>
        <span>{t(k === "went_avg" ? "bk_tex" : (`bk_${k}` as MessageKey))}{sortKey === k ? " ▼" : ""}</span>
        <Tooltip title={t(on ? "st3_kpi_unpin" : "st3_kpi_add")}><IconButton size="small" data-pin={k} sx={{ p: 0.25 }}
          onClick={(e) => { e.stopPropagation(); onPin(k); }}>
          {on ? <PinnedIcon sx={{ fontSize: 15 }} color="primary" /> : <PinIcon sx={{ fontSize: 15, opacity: 0.5 }} />}</IconButton></Tooltip>
      </Stack>
    </XTh>;
  };
  const cell = (k: string, v: BookVals) => {
    if (PCT_KEYS.has(k)) return <XTd key={k} num>{v[k] == null ? "—" : <Pct v={(v[k] as number) / 100} />}</XTd>;
    if (k === "went_avg") return <XTd key={k} num>{fmt(v.went_avg, "n1")} / {fmt(v.fleet, "n1")}</XTd>;
    return <XTd key={k} num sx={k === "stuck" && (v[k] ?? 0) > 0 ? { color: "error.main", fontWeight: 700 } : undefined}>{fmt(v[k], "cnt")}</XTd>;
  };
  return <XTable big id="book-matrix">
    <thead><tr>
      <XTh w={180}>{t(districts ? "district" : "region")}</XTh>
      {cols.map(head)}
      <XTh center w={110}>{t("bk_trend")}</XTh>
    </tr></thead>
    <tbody>
      {sorted.map((r) => <tr key={`${r.district_id ?? "r"}-${r.region_id}`} data-row={r.district_id ?? `r${r.region_id}`}>
        <XTd><Tooltip title={t(districts ? "bk_open_district" : "bk_open_region")}>
          <Link component="button" underline="hover" onClick={() => onRow(r)} sx={{ fontWeight: 600, textAlign: "left" }}>{r.name}</Link></Tooltip>
          {!districts && r.districts != null && <Typography variant="caption" color="text.secondary" sx={{ display: "block" }}>{t("bk_districts_n", { n: r.districts })}</Typography>}
        </XTd>
        {cols.map((k) => cell(k, r.values))}
        <XTd center><Spark v={r.trend} /></XTd>
      </tr>)}
      {total.values && <tr className="xt-total" data-row="total"><XTd>{t("st3_total")} · {total.name}</XTd>{cols.map((k) => cell(k, total.values!))}<XTd /></tr>}
    </tbody>
  </XTable>;
}

function Spark({ v }: { v: number[] }) {
  if (!v?.length) return null;
  const W = 96, H = 26, mx = Math.max(1, ...v);
  const pts = v.map((x, i) => `${(i / Math.max(1, v.length - 1)) * (W - 4) + 2},${H - 3 - (x / mx) * (H - 6)}`).join(" ");
  return <svg width={W} height={H} aria-hidden><polyline points={pts} fill="none" stroke="#1a4e8a" strokeWidth={1.8} /></svg>;
}

/** Grafiklar: kunlik qamrov % (joriy / o'tgan davr) va МСП / konteyner holatlari. */
export function BookCharts({ data, fmt }: { data: BookMatrix; fmt: Fmt }) {
  const { t } = useI18n();
  return <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "1.5fr 1fr" } }} id="book-charts">
    <Card title={t("bk_c_series")}><LineChart s={data.series} color="#1a4e8a" fmt={fmt} unit="pct" /></Card>
    <Card title={t("bk_c_obj")}><StackBars rows={data.charts.obj ?? []} parts={[t("obj_st_bordi"), t("obj_st_boshqa"), t("obj_st_bormadi")]}
      colors={OBJ_COLORS} fmt={fmt} unit="cnt" /></Card>
  </Box>;
}
