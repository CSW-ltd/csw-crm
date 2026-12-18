/** «Yillik hisob»: yil boshidan jami — GPS rahbari / admin'da firmalar (accordion), dispetcher va managerda o'z tumanlari jadvali.
 * Ustunlar — agent «Жами» varag'i. Server: services/gps/yearly.py (GET /gps/vehicles/year). */
import { useEffect, useMemo, useState } from "react";
import { Accordion, AccordionDetails, AccordionSummary, Alert, Box, Button, Chip, CircularProgress, Link, MenuItem, Paper, Stack, TextField, Typography } from "@mui/material";
import ExpandIcon from "@mui/icons-material/ExpandMore";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SearchBox, SortLabel, useList } from "@/components/ListTools";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { fmtCol, JAMI_COLS, num0, sumValues } from "@/lib/fleet";
import { formatDateTime } from "@/lib/format";
import { searchKey } from "@/lib/searchKey";
import type { FleetYearData, YearVehicle } from "@/types";

const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const full = (r: YearVehicle) => r.passport === r.passport_of;
const COLS: Record<string, (r: YearVehicle) => string | number | null | undefined> = { plate: (r) => r.plate, district: (r) => r.district, passport: (r) => r.passport,
  ...Object.fromEntries(JAMI_COLS.map(([k]) => [k, (r: YearVehicle) => r.values[k]])) };

function YearTable({ rows, many, onOpen }: { rows: YearVehicle[]; many: boolean; onOpen: (id: number) => void }) {
  const { t } = useI18n();
  const l = useList(rows, { cols: COLS });
  const total = useMemo(() => sumValues(rows), [rows]);
  return <>
    <XTable>
      <thead><tr>
        <XTh w={110}><SortLabel s={l.s} k="plate">{t("plate")}</SortLabel></XTh>
        {many && <XTh w={130}><SortLabel s={l.s} k="district">{t("district")}</SortLabel></XTh>}
        <XTh num w={74}><SortLabel s={l.s} k="passport">{t("fy_passport")}</SortLabel></XTh>
        {JAMI_COLS.map(([k]) => <XTh key={k} num w={k.startsWith("sp") || k === "days" ? 74 : 100}><SortLabel s={l.s} k={k}>{t((k === "stuck" ? "fy_stuck" : `st3_k_${k}`) as MessageKey)}</SortLabel></XTh>)}
      </tr></thead>
      <tbody>
        {l.rows.map((r) => <tr key={r.key ?? r.id} data-fy={r.id} style={{ opacity: r.is_active ? 1 : 0.55 }}>
          <XTd sx={{ whiteSpace: "nowrap" }}>{r.moved ? <span title={t("fy_moved", { d: "" })} style={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 14 }}>{r.plate} →</span>
            : <Link component="button" data-card={r.id} onClick={() => onOpen(r.id)} sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 14 }}>{r.plate}</Link>}</XTd>
          {many && <XTd>{r.district ?? "—"}</XTd>}
          <XTd num sx={{ color: full(r) ? "success.main" : "warning.main", fontWeight: 700 }}>{r.passport}/{r.passport_of}</XTd>
          {JAMI_COLS.map(([k, u]) => <XTd key={k} num sx={(k === "stuck" || k === "sp3") && (r.values[k] ?? 0) > 0 ? { color: "error.main", fontWeight: 700 } : undefined}>{fmtCol(r.values[k], u)}</XTd>)}
        </tr>)}
        <tr className="xt-total"><XTd>{t("st3_total")}</XTd>{many && <XTd />}<XTd num>{rows.filter(full).length}/{rows.length}</XTd>
          {JAMI_COLS.map(([k, u]) => <XTd key={k} num>{k === "stuck" ? t("fy_n", { n: total.stuck ?? 0 }) : fmtCol(total[k], u)}</XTd>)}</tr>
      </tbody>
    </XTable>
    {l.pager}
  </>;
}

export function FleetYear({ district, reload, onOpen }: { district?: number; reload: number; onOpen: (id: number, year: number) => void }) {
  const { t, tErr } = useI18n();
  const [d, setD] = useState<FleetYearData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [year, setYear] = useState<number | undefined>();
  const [dist, setDist] = useState<number | "">(district ?? "");
  const [q, setQ] = useState("");
  const [gaps, setGaps] = useState(false);
  const [open, setOpen] = useState<number | null>(null);  // 0 — firma belgilanmagan
  const [busy, setBusy] = useState(false);
  const query = { year, district_id: dist || undefined };
  useEffect(() => {
    let live = true;
    gpsApi.vehiclesYear(query).then((x) => { if (live) { setD(x); setErr(null); } }).catch((e) => live && setErr(tErr(errorCode(e), errorMessage(e))));
    return () => { live = false; };
  }, [year, dist, reload]); // eslint-disable-line react-hooks/exhaustive-deps
  const words = searchKey(q).split(" ").filter(Boolean).join(" ");
  const rows = useMemo(() => (d?.items ?? []).filter((r) => (!gaps || (r.is_active && !full(r)))
    && words.split(" ").every((w) => `${searchKey(r.plate)} ${searchKey(r.plate).replace(/\s/g, "")} ${searchKey(r.gps_name ?? "")}`.includes(w))), [d, gaps, words]);
  const sum = useMemo(() => sumValues(rows), [rows]);
  const groups = useMemo(() => d?.firms && [...d.firms, { id: 0, name: "" }].map((f) => ({ ...f, rows: rows.filter((r) => (r.firm_id ?? 0) === f.id) }))
    .filter((g) => g.rows.length > 0 || (g.id !== 0 && !words && !gaps)), [d, rows, words, gaps]);
  if (err && !d) return <Alert severity="error">{err}</Alert>;
  if (!d) return <CircularProgress size={24} />;
  const many = d.districts.length > 1 && dist === "";
  const go = (id: number) => onOpen(id, d.year);
  const excel = async () => {
    setBusy(true);
    try { await gpsApi.vehiclesYearExport(query); } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  const kpi = (label: string, value: string, sub?: string) => <Box sx={{ flex: "1 1 110px" }}><Typography variant="body2" color="text.secondary">{label}</Typography>
    <Typography sx={{ fontSize: 24, fontWeight: 700, letterSpacing: "-.02em", whiteSpace: "nowrap", lineHeight: 1.3 }}>{value}</Typography>
    {sub && <Typography variant="caption" color="text.secondary">{sub}</Typography>}</Box>;
  const mini = (label: string, value: string, bad?: boolean) => <Box sx={{ width: 92, display: { xs: "none", sm: "block" } }}><Typography variant="caption" color="text.secondary" display="block">{label}</Typography>
    <Typography component="span" sx={{ fontWeight: 700, whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums", color: bad ? "error.main" : undefined }}>{value}</Typography></Box>;

  return <Stack spacing={1.5} id="fleet-year">
    {err && <Alert severity="error">{err}</Alert>}
    <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center">
      <TextField size="small" select id="fy-year" label={t("fy_year")} value={d.year} sx={{ minWidth: 100 }} onChange={(e) => setYear(Number(e.target.value))}>
        {d.years.map((y) => <MenuItem key={y} value={y}>{y}</MenuItem>)}</TextField>
      {d.districts.length > 1 && <TextField size="small" select id="fy-district" label={t("district")} value={dist} sx={{ minWidth: 200 }}
        onChange={(e) => setDist(e.target.value === "" ? "" : Number(e.target.value))}>
        <MenuItem value="">{t("all")}</MenuItem>{d.districts.map((x) => <MenuItem key={x.id} value={x.id}>{x.name}</MenuItem>)}</TextField>}
      <SearchBox id="fy-q" value={q} onChange={setQ} placeholder={t("mv_search")} />
      <Chip id="fy-gaps" label={t("vp_gaps")} color={gaps ? "warning" : "default"} variant={gaps ? "filled" : "outlined"} onClick={() => setGaps(!gaps)} />
      <Box sx={{ flex: 1 }} />
      <Button variant="outlined" startIcon={<DownloadIcon />} id="fy-excel" disabled={busy} onClick={excel}>Excel</Button>
    </Stack>
    {d.started ? <Typography variant="body2" color="text.secondary">{t("fy_period", { a: dmy(d.from), b: dmy(d.to) })}
      {d.updated_at && ` · ${t("fy_updated", { at: formatDateTime(new Date(d.updated_at + "Z")) })}`}</Typography>
      : <Alert severity="info" id="fy-not-started">{t("fy_not_started", { d: dmy(d.from) })}</Alert>}
    <Paper variant="outlined" sx={{ p: 2, display: "flex", flexWrap: "wrap", gap: 2 }} id="fy-kpi">
      {kpi(t("mv_nav_all"), num0(rows.length), t("fy_full", { n: rows.filter(full).length }))}
      {kpi(t("st3_k_km"), `${num0(sum.km)} km`)}{kpi(t("st3_k_poligon"), num0(sum.poligon))}{kpi(t("st3_k_fuel"), num0(sum.fuel))}
      {kpi(t("fy_speed"), num0(sum.speed_n), `91+ km/h: ${num0(sum.sp3)}`)}{kpi(t("fy_stuck_n"), num0(sum.stuck))}
    </Paper>
    {!rows.length && (words || gaps || !groups?.length) ? <Alert severity="info">{t("fm_no_vehicles")}</Alert>
      : !groups ? <Box><YearTable rows={rows} many={many} onOpen={go} /></Box>
      : groups.map((g) => { const s = sumValues(g.rows); const on = open === g.id || !!words;
        return <Accordion key={g.id} data-firm-acc={g.id} disableGutters variant="outlined" expanded={on} onChange={(_, v) => setOpen(v ? g.id : null)}
          TransitionProps={{ unmountOnExit: true }} sx={{ borderRadius: 2, "&:before": { display: "none" } }}>
          <AccordionSummary expandIcon={<ExpandIcon />}><Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center" sx={{ width: "100%", pr: 1 }}>
            <Box sx={{ flex: "1 1 180px" }}><Typography fontWeight={700} color={g.id ? undefined : "warning.main"}>{g.id ? g.name : t("fm_none")}</Typography>
              <Typography variant="caption" color="text.secondary">{t("fy_vehicles", { n: g.rows.length })}</Typography></Box>
            {mini(t("fy_km"), num0(s.km))}{mini(t("fy_pol"), num0(s.poligon))}{mini(t("fy_fuel"), num0(s.fuel))}{mini(t("fy_speed"), num0(s.speed_n))}
            {mini(t("fy_stuck_n"), num0(s.stuck), (s.stuck ?? 0) > 0)}{mini(t("fy_passport"), `${g.rows.filter(full).length}/${g.rows.length}`)}
          </Stack></AccordionSummary>
          <AccordionDetails sx={{ pt: 0 }}>{g.rows.length ? <YearTable rows={g.rows} many={many} onOpen={go} /> : <Typography color="text.secondary">{t("fm_no_vehicles")}</Typography>}</AccordionDetails>
        </Accordion>; })}
  </Stack>;
}
