/** Qamrov KPI (foydalanuvchi ro'yxati, 2026-12-09) — doim JORIY HAFTA (dushanba → bugun), davr tanlovi ta'sir qilmaydi.
 * MFY qamrovi % · biriktirilgan mahalla ichida / tashqarida vaqt · borilmagan konteynerlar · borilmagan МСП.
 * Karta bosilsa: bir nechta tuman — avval tumanlar, tuman bosilsa — o'sha tuman jadvali. */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Box, ButtonBase, CircularProgress, Dialog, DialogContent, DialogTitle, IconButton, Link, Stack, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { usePageSize } from "@/components/Pager";
import { Pct, XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { WeekKpi, WeekKpiKey, WeekKpiVals } from "@/types";
import { useStatFmt } from "./statFmt";

const dmy = (s: string) => s.split("-").reverse().join(".");
type Row = Record<string, string | number | null>;

export function WeekKpis({ district, region }: { district?: number; region?: number | null }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const [d, setD] = useState<WeekKpi | null>(null);
  const [open, setOpen] = useState<WeekKpiKey | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => {
    let off = false;
    setD(null);
    gpsApi.bookWeekKpi(district ? { district_id: district } : region ? { region_id: region } : {})
      .then((r) => { if (!off) setD(r); }).catch(fail);
    return () => { off = true; };
  }, [district, region, fail]);
  if (!d) return <Box id="week-kpis" sx={{ py: 1 }}><CircularProgress size={20} /></Box>;
  const v = d.total;
  const card = (k: WeekKpiKey, title: string, main: ReactNode, sub: ReactNode) =>
    <ButtonBase key={k} data-kpi={k} onClick={() => setOpen(k)} sx={{ display: "block", textAlign: "left", p: 1.25, borderRadius: 1.5,
      border: 1, borderColor: "divider", "&:hover": { borderColor: "primary.main" } }}>
      <Typography variant="caption" color="text.secondary" component="div" sx={{ fontWeight: 600 }}>{title}</Typography>
      <Typography component="div" sx={{ fontWeight: 800, fontSize: 22, lineHeight: 1.3 }}>{main}</Typography>
      <Typography variant="caption" color="text.secondary" component="div">{sub}</Typography>
    </ButtonBase>;
  return <Stack spacing={0.75} id="week-kpis">
    <Typography variant="caption" color="text.secondary">{t("wk_title", { from: dmy(d.from), to: dmy(d.to) })}</Typography>
    <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))" }}>
      {card("mfy", t("wk_mfy"), v.mfy_pct == null ? "—" : <Pct v={v.mfy_pct / 100} />, t("wk_mfy_sub", { p: v.mfy_passed.toLocaleString("ru-RU"), n: v.mfy_sticks.toLocaleString("ru-RU"), v: v.mfy_visited ?? 0, m: v.mfy_mahallas ?? 0 }))}
      {card("time", t("wk_time"), <>{fmt(v.t_in, "dur")} <Box component="span" sx={{ color: "text.secondary", fontWeight: 400 }}>/</Box> {fmt(v.t_out, "dur")}</>,
        t("wk_time_sub"))}
      {card("kon", t("wk_kon"), v.kon_missed, t("wk_missed_sub", { n: v.kon_plan }))}
      {card("msp", t("wk_msp"), v.msp_missed, t("wk_missed_sub", { n: v.msp_plan }))}
    </Box>
    {open && <KpiDialog k={open} d={d} district={district} onClose={() => setOpen(null)} />}
  </Stack>;
}

const val = (k: WeekKpiKey, v: WeekKpiVals, fmt: ReturnType<typeof useStatFmt>): ReactNode =>
  k === "mfy" ? (v.mfy_pct == null ? "—" : <Pct v={v.mfy_pct / 100} />)
    : k === "time" ? `${fmt(v.t_in, "dur")} / ${fmt(v.t_out, "dur")}` : k === "kon" ? v.kon_missed : v.msp_missed;

const sortVal = (k: WeekKpiKey, v: WeekKpiVals) => (k === "mfy" ? v.mfy_pct : k === "time" ? v.t_out : k === "kon" ? v.kon_missed : v.msp_missed);

function KpiDialog({ k, d, district, onClose }: { k: WeekKpiKey; d: WeekKpi; district?: number; onClose: () => void }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const single = district ?? (d.districts.length === 1 ? d.districts[0].district_id : undefined);
  const [dist, setDist] = useState<number | undefined>(single);
  const [rows, setRows] = useState<Row[] | null>(null);
  useEffect(() => {
    setRows(null);
    if (dist) gpsApi.bookWeekKpiDetail(k, dist).then((r) => setRows(r.rows)).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));
  }, [k, dist, tErr]);
  const title = t(`wk_${k}`);
  const dname = d.districts.find((x) => x.district_id === dist)?.name;
  const cols: { key: string; label: string; num?: boolean; cell?: (r: Row) => ReactNode }[] =
    k === "mfy" ? [{ key: "name", label: t("wk_c_mahalla") }, { key: "sticks", label: t("wk_c_sticks"), num: true },
      { key: "passed", label: t("wk_c_passed"), num: true }, { key: "left", label: t("wk_c_left"), num: true },
      { key: "pct", label: t("wk_c_pct"), num: true, cell: (r) => r.pct == null ? "—" : <Pct v={(r.pct as number) / 100} /> }]
    : k === "time" ? [{ key: "name", label: t("wk_c_vehicle") }, { key: "mahallas", label: t("wk_c_mahallas") },
      { key: "days", label: t("wk_c_days"), num: true },
      { key: "inside", label: t("wk_c_in"), num: true, cell: (r) => fmt(r.inside as number, "dur") },
      { key: "outside", label: t("wk_c_out"), num: true, cell: (r) => fmt(r.outside as number, "dur") },
      { key: "out_pct", label: t("wk_c_out_pct"), num: true, cell: (r) => r.out_pct == null ? "—" : `${r.out_pct}%` }]
    : [{ key: "name", label: t(k === "kon" ? "wk_c_kon" : "wk_c_msp") }, { key: "group", label: t("wk_c_group") },
      { key: "mahalla", label: t("wk_c_mahalla") },
      { key: "loc", label: t("wk_c_loc"), cell: (r) => <Link href={`https://www.openstreetmap.org/?mlat=${r.lat}&mlon=${r.lng}#map=18/${r.lat}/${r.lng}`}
        target="_blank" rel="noopener noreferrer" sx={{ fontFamily: "monospace", fontSize: 12 }}>{r.lat}, {r.lng}</Link> }];
  const size = usePageSize();
  const pgD = useList(d.districts, { cols: { name: (r) => r.name, value: (r) => sortVal(k, r) }, text: (r) => [r.name], reset: "d" });
  const pg = useList(rows, { cols: Object.fromEntries(cols.map((c) => [c.key, (r: Row) => r[c.key] as string | number | null])), reset: dist,
    text: (r) => [r.name, r.mahalla, r.mahallas, r.group] as (string | null)[] });
  return <Dialog open onClose={onClose} fullWidth maxWidth={k === "time" || k === "mfy" ? "md" : "md"}>
    <DialogTitle sx={{ display: "flex", alignItems: "center", gap: 1 }}>
      <Box sx={{ flex: 1 }}>{title} · {dmy(d.from)}–{dmy(d.to)}{dname ? ` · ${dname}` : ""}</Box>
      <IconButton onClick={onClose} aria-label="close"><CloseIcon /></IconButton>
    </DialogTitle>
    <DialogContent>
      {!dist ? <>
        <Box sx={{ mb: 1 }}>{pgD.search}</Box>
        <XTable id="wk-districts">
          <thead><tr><XTh w={40}>№</XTh><XTh><SortLabel s={pgD.s} k="name">{t("district")}</SortLabel></XTh><XTh num w={160}><SortLabel s={pgD.s} k="value">{title}</SortLabel></XTh></tr></thead>
          <tbody>{pgD.rows.map((r, i) => <tr key={r.district_id} data-district={r.district_id}>
            <XTd num>{pgD.page * size + i + 1}</XTd>
            <XTd><Link component="button" underline="hover" sx={{ fontWeight: 600 }} onClick={() => setDist(r.district_id)}>{r.name}</Link></XTd>
            <XTd num>{val(k, r, fmt)}</XTd></tr>)}</tbody>
        </XTable>{pgD.pager}</>
        : <>
          {!single && <Link component="button" onClick={() => setDist(undefined)} sx={{ mb: 1, display: "block" }} id="wk-back">← {t("wk_back")}</Link>}
          {!rows ? <CircularProgress size={22} /> : <>
            <Box sx={{ mb: 1 }}>{pg.search}</Box>
            <XTable id="wk-detail">
              <thead><tr><XTh w={40}>№</XTh>{cols.map((c) => <XTh key={c.key} num={c.num}>{c.key === "loc" ? c.label : <SortLabel s={pg.s} k={c.key}>{c.label}</SortLabel>}</XTh>)}</tr></thead>
              <tbody>
                {pg.rows.map((r, i) => <tr key={String(r.id)} data-row={String(r.id)}>
                  <XTd num>{pg.page * size + i + 1}</XTd>
                  {cols.map((c) => <XTd key={c.key} num={c.num}>{c.cell ? c.cell(r) : (r[c.key] ?? "—")}</XTd>)}</tr>)}
                {!pg.shown.length && <tr><XTd cs={cols.length + 1} sx={{ color: "text.secondary", textAlign: "center" }}>{t("wk_empty")}</XTd></tr>}
              </tbody>
            </XTable>{pg.pager}</>}
        </>}
    </DialogContent>
  </Dialog>;
}
