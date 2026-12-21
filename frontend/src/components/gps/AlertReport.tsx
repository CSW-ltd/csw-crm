/** Ogohlantirishlar oylik hisoboti (qaror 2026-12-16) — admin va GPS rol rahbari: tuman va manager kesimi, izohlar, Excel. */
import { useCallback, useEffect, useState } from "react";
import { Box, Button, Chip, CircularProgress, MenuItem, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SearchBox, SortLabel, sortQuery, useList, useSort } from "@/components/ListTools";
import { Pager, usePageSize } from "@/components/Pager";
import { MonthYearPicker, todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { saveBlob } from "@/pages/admin/ContractWizard";
import type { AlertReport as Report, AlertReportItem, GpsAlertKind } from "@/types";

const KINDS: GpsAlertKind[] = ["no_entry", "cov_same", "out_long", "no_gps", "gps_missing", "sv_missing", "sv_letters", "zone_error", "zone_drift"];
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const HEAD = { "& th": { fontWeight: 700, bgcolor: "action.hover" } } as const;
const BOX = { border: 1, borderColor: "divider", borderRadius: 1 } as const;

export function AlertReport() {
  const { t, tErr } = useI18n();
  const [month, setMonth] = useState(todayIso().slice(0, 7));
  const [rep, setRep] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [pick, setPick] = useState<{ district_id?: number; manager_id?: number; label: string } | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => {
    let on = true;
    setRep(null); setPick(null);
    gpsApi.alertReport(month).then((r) => { if (on) setRep(r); }).catch(fail);
    return () => { on = false; };
  }, [month, fail]);
  const wait = (m: number | null) => (m == null ? "—" : m < 60 ? t("alr_min", { m }) : t("alr_hm", { h: Math.floor(m / 60), m: m % 60 }));
  const ds = useList(rep?.districts, { cols: { name: (r) => r.name, managers: (r) => r.managers.join(", "), total: (r) => r.total, seen: (r) => r.seen,
    unseen: (r) => r.unseen, avg: (r) => r.avg_min, ...Object.fromEntries(KINDS.map((k) => [k, (r: Report["districts"][number]) => r.kinds[k]])) },
    text: (r) => [r.name, r.region, ...r.managers], searchId: "alr-d-search" });
  const ms = useList(rep?.managers, { cols: { name: (r) => r.name, districts: (r) => r.districts.join(", "), total: (r) => r.total, seen: (r) => r.seen,
    unseen: (r) => r.unseen, avg: (r) => r.avg_min }, text: (r) => [r.name, ...r.districts], searchId: "alr-m-search" });
  const doExport = async () => {
    setBusy(true);
    try { saveBlob(await gpsApi.alertReportExport(month), `ogohlantirishlar-${month}.xlsx`); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const kpi = (label: string, v: string | number, bad?: boolean) => <Paper variant="outlined" sx={{ px: 1.5, py: 1 }}>
    <Typography variant="caption" color="text.secondary">{label}</Typography>
    <Typography sx={{ fontWeight: 700, fontSize: 24, fontVariantNumeric: "tabular-nums", color: bad ? "error.main" : undefined }}>{v}</Typography></Paper>;
  const bad = (n: number | null) => (n ? { color: "error.main", fontWeight: 700 } : undefined);

  return <Stack spacing={2} id="alert-report">
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
      <MonthYearPicker id="alr" value={month} onChange={setMonth} />
      <Box sx={{ flex: 1 }} />
      <Button variant="outlined" startIcon={<DownloadIcon />} disabled={busy || !rep} onClick={doExport} id="alr-xlsx">{t("alr_xlsx")}</Button>
    </Stack>
    {!rep ? <CircularProgress size={24} /> : <>
      <Box sx={{ display: "grid", gap: 1.25, gridTemplateColumns: { xs: "repeat(2, 1fr)", md: "repeat(4, 1fr)" } }} id="alr-kpi">
        {kpi(t("alr_total"), rep.total.total)}{kpi(t("alr_seen"), rep.total.seen)}
        {kpi(t("alr_unseen"), rep.total.unseen, rep.total.unseen > 0)}{kpi(t("alr_avg"), wait(rep.total.avg_min))}
      </Box>
      <Paper variant="outlined" sx={{ p: 2 }} id="alr-districts">
        <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}><Typography variant="h6" sx={{ flex: 1 }}>{t("alr_by_district")}</Typography>{ds.search}</Stack>
        {!ds.rows.length ? <Typography color="text.secondary">{t("alr_empty")}</Typography> : <TableContainer sx={BOX}><Table size="small" sx={{ minWidth: 1100, ...HEAD }}>
          <TableHead><TableRow>
            <TableCell><SortLabel s={ds.s} k="name">{t("district")}</SortLabel></TableCell><TableCell><SortLabel s={ds.s} k="managers">{t("alr_manager")}</SortLabel></TableCell>
            <TableCell align="right"><SortLabel s={ds.s} k="total">{t("alr_total")}</SortLabel></TableCell><TableCell align="right"><SortLabel s={ds.s} k="seen">{t("alr_seen")}</SortLabel></TableCell>
            <TableCell align="right"><SortLabel s={ds.s} k="unseen">{t("alr_unseen")}</SortLabel></TableCell><TableCell align="right"><SortLabel s={ds.s} k="avg">{t("alr_avg")}</SortLabel></TableCell>
            {KINDS.map((k) => <TableCell key={k} align="right"><SortLabel s={ds.s} k={k}>{t(`al_kind_${k}` as MessageKey)}</SortLabel></TableCell>)}
          </TableRow></TableHead>
          <TableBody>{ds.rows.map((r) => <TableRow key={r.district_id} hover sx={{ cursor: "pointer" }} selected={pick?.district_id === r.district_id}
            onClick={() => setPick({ district_id: r.district_id, label: r.name })} data-alr-district={r.name}>
            <TableCell sx={{ fontWeight: 600, color: "primary.main" }}>{r.name}</TableCell><TableCell>{r.managers.join(", ") || "—"}</TableCell>
            <TableCell align="right">{r.total}</TableCell><TableCell align="right">{r.seen}</TableCell><TableCell align="right" sx={bad(r.unseen)}>{r.unseen}</TableCell>
            <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>{wait(r.avg_min)}</TableCell>
            {KINDS.map((k) => <TableCell key={k} align="right">{r.kinds[k] || "—"}</TableCell>)}
          </TableRow>)}</TableBody>
        </Table></TableContainer>}
        {ds.pager}
      </Paper>
      <Paper variant="outlined" sx={{ p: 2 }} id="alr-managers">
        <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}><Typography variant="h6" sx={{ flex: 1 }}>{t("alr_by_manager")}</Typography>{ms.search}</Stack>
        {!ms.rows.length ? <Typography color="text.secondary">{t("alr_empty")}</Typography> : <TableContainer sx={BOX}><Table size="small" sx={HEAD}>
          <TableHead><TableRow>
            <TableCell><SortLabel s={ms.s} k="name">{t("alr_staff")}</SortLabel></TableCell><TableCell><SortLabel s={ms.s} k="districts">{t("hd_col_districts")}</SortLabel></TableCell>
            <TableCell align="right"><SortLabel s={ms.s} k="total">{t("alr_in_districts")}</SortLabel></TableCell><TableCell align="right"><SortLabel s={ms.s} k="seen">{t("alr_seen_self")}</SortLabel></TableCell>
            <TableCell align="right"><SortLabel s={ms.s} k="unseen">{t("alr_unseen")}</SortLabel></TableCell><TableCell align="right"><SortLabel s={ms.s} k="avg">{t("alr_avg")}</SortLabel></TableCell>
          </TableRow></TableHead>
          <TableBody>{ms.rows.map((r) => <TableRow key={r.user_id} hover sx={{ cursor: "pointer" }} selected={pick?.manager_id === r.user_id}
            onClick={() => setPick({ manager_id: r.user_id, label: r.name })} data-alr-manager={r.name}>
            <TableCell sx={{ fontWeight: 600, color: "primary.main" }}>{r.name}{!r.manager && <Chip size="small" label={t("alr_not_manager")} sx={{ ml: 1 }} />}</TableCell>
            <TableCell>{r.districts.join(", ") || "—"}</TableCell><TableCell align="right">{r.total ?? "—"}</TableCell><TableCell align="right">{r.seen}</TableCell>
            <TableCell align="right" sx={bad(r.unseen)}>{r.unseen ?? "—"}</TableCell><TableCell align="right">{wait(r.avg_min)}</TableCell>
          </TableRow>)}</TableBody>
        </Table></TableContainer>}
        {ms.pager}
      </Paper>
      <Items month={month} pick={pick} onClear={() => setPick(null)} wait={wait} fail={fail} />
    </>}
  </Stack>;
}

/** Ogohlantirishlar va izohlar ro'yxati — server sahifalaydi; tuman yoki manager qatori bosilsa shular bo'yicha. */
function Items({ month, pick, onClear, wait, fail }: { month: string; pick: { district_id?: number; manager_id?: number; label: string } | null;
  onClear: () => void; wait: (m: number | null) => string; fail: (e: unknown) => void }) {
  const { t } = useI18n();
  const [data, setData] = useState<{ total: number; items: AlertReportItem[] } | null>(null);
  const [state, setState] = useState("all");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const size = usePageSize();
  const s = useSort();
  useEffect(() => { const h = window.setTimeout(() => setQuery(q.trim()), 300); return () => window.clearTimeout(h); }, [q]);
  useEffect(() => setPage(0), [month, pick, state, query, s.sort]);
  useEffect(() => {
    let on = true;
    gpsApi.alertReportItems({ month, district_id: pick?.district_id, manager_id: pick?.manager_id, state, q: query || undefined, page: page + 1,
      page_size: size, ...sortQuery(s.sort) }).then((r) => { if (on) setData(r); }).catch(fail);
    return () => { on = false; };
  }, [month, pick, state, query, page, size, s.sort, fail]);
  const col = (k: string, label: MessageKey) => <TableCell><SortLabel s={s} k={k}>{t(label)}</SortLabel></TableCell>;
  return <Paper variant="outlined" sx={{ p: 2 }} id="alr-items">
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
      <Typography variant="h6">{t("alr_items")}</Typography>
      {pick && <Chip size="small" color="primary" label={pick.label} onDelete={onClear} />}
      <Box sx={{ flex: 1 }} />
      <TextField select size="small" id="alr-state" value={state} onChange={(e) => setState(e.target.value)} sx={{ minWidth: 150 }}>
        {(["all", "seen", "unseen"] as const).map((x) => <MenuItem key={x} value={x}>{t(x === "all" ? "all" : x === "seen" ? "alr_seen" : "alr_unseen")}</MenuItem>)}
      </TextField>
      <SearchBox id="alr-i-search" value={q} onChange={setQ} />
    </Stack>
    {!data ? <CircularProgress size={24} /> : !data.items.length ? <Typography color="text.secondary">{t("alr_empty")}</Typography> :
      <TableContainer sx={BOX}><Table size="small" sx={{ minWidth: 1100, ...HEAD }}>
        <TableHead><TableRow>{col("day", "alr_when")}{col("district", "district")}{col("kind", "alr_kind")}{col("vehicles", "al_vehicle")}{col("places", "al_place")}
          {col("by", "alr_who")}{col("minutes_to_ack", "alr_wait")}{col("note", "alr_note")}</TableRow></TableHead>
        <TableBody>{data.items.map((x) => <TableRow key={x.id} data-alr-item={x.id}>
          <TableCell sx={{ whiteSpace: "nowrap" }}>{dmy(x.day)} {x.started}</TableCell><TableCell>{x.district}</TableCell>
          <TableCell>{t(`al_kind_${x.kind}` as MessageKey)}</TableCell>
          <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>{x.vehicles.join(", ") || "—"}</TableCell><TableCell>{x.places.join(", ") || "—"}</TableCell>
          <TableCell>{x.ack?.by ?? <Box component="span" sx={{ color: "error.main" }}>{t("alr_unseen")}</Box>}</TableCell>
          <TableCell sx={{ whiteSpace: "nowrap" }}>{wait(x.minutes_to_ack)}</TableCell><TableCell sx={{ maxWidth: 360, overflowWrap: "anywhere" }}>{x.ack?.note ?? "—"}</TableCell>
        </TableRow>)}</TableBody>
      </Table></TableContainer>}
    {data && <Pager id="alr-pager" total={data.total} page={page} onPage={setPage} />}
  </Paper>;
}
