import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TableSortLabel, TextField, Tooltip, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import ArrowBackIcon from "@mui/icons-material/ArrowBack";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { getSocket } from "@/lib/socket";
import type { GpsCompare, GpsCompareRow } from "@/types";
import { useNavigate } from "react-router-dom";
import { useAppSelector } from "@/store";
import { TodayWatch } from "@/components/gps/TodayWatch";
import { todayLocal } from "@/pages/gps/AlertsTab";

type SortKey = "name" | "pct" | "yesterday" | "went" | "alerts" | "no_gps" | "unassigned" | "idle";
const pctColor = (p: number | null | undefined) => (p == null ? undefined : p >= 80 ? "#2e7d32" : p >= 50 ? "#f9a825" : "#d32f2f");
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");

/**
 * «GPS nazorat» (GPS PR-G3, qaror №34): admin — barcha GPS ulangan tumanlar, manager — o'z tumanlari. Faqat o'qish.
 * Sukut — eng past qamrov yuqorida. Qator bosilsa — shu tumanning «GPS nazorat — bugun» sahifasi (W4; «Ko'rdim» — hudud manageri).
 */
export function GpsWatchTab() {
  const { t, tErr } = useI18n();
  const nav = useNavigate();
  const role = useAppSelector((s) => s.auth.user?.role);
  const [day, setDay] = useState(todayLocal());
  const [data, setData] = useState<GpsCompare | null>(null);
  const [open, setOpen] = useState<GpsCompareRow | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; asc: boolean }>({ key: "pct", asc: true });
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => gpsApi.compare(day).then(setData).catch(fail), [day, fail]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => {
    if (day !== todayLocal() || open) return;
    const s = getSocket();
    const on = () => { load(); };
    s.on("gps:alerts", on);
    const h = window.setInterval(load, 60_000);
    return () => { s.off("gps:alerts", on); window.clearInterval(h); };
  }, [day, open, load]);

  const rows = useMemo(() => {
    const r = [...(data?.districts ?? [])];
    const v = (x: GpsCompareRow): number | string => sort.key === "name" ? x.name : sort.key === "went" ? x.went - x.vehicles
      : (x[sort.key] as number | null) ?? (sort.asc ? Infinity : -Infinity);
    r.sort((a, b) => { const p = v(a), q = v(b); const c = p < q ? -1 : p > q ? 1 : a.name.localeCompare(b.name); return sort.asc ? c : -c; });
    return r;
  }, [data, sort]);

  if (open) return (
    <Stack spacing={1.5} data-gps-watch-district={open.district_id}>
      <Box><Button startIcon={<ArrowBackIcon />} onClick={() => { setOpen(null); load(); }} id="gps-watch-back">{t("gw_back")}</Button></Box>
      <TodayWatch district={open.district_id} title={open.name} canAck={role === "manager"}
        onStats={() => nav({ hash: "#stats" }, { replace: true })} />
    </Stack>
  );

  const head = (key: SortKey, label: string) => <TableCell sortDirection={sort.key === key ? (sort.asc ? "asc" : "desc") : false}>
    <TableSortLabel active={sort.key === key} direction={sort.key === key && !sort.asc ? "desc" : "asc"}
      onClick={() => setSort((s) => ({ key, asc: s.key === key ? !s.asc : key === "name" || key === "pct" || key === "yesterday" }))}>
      {label}</TableSortLabel></TableCell>;
  const pctCell = (p: number | null) => <TableCell align="center" sx={{ fontWeight: 700, bgcolor: p == null ? undefined : alpha(pctColor(p)!, 0.16) }}>
    {p != null ? `${p}%` : "—"}</TableCell>;
  const num = (n: number, bad = false) => <TableCell align="center" sx={{ color: bad && n > 0 ? "error.main" : undefined, fontWeight: bad && n > 0 ? 700 : 400 }}>
    {n || "—"}</TableCell>;

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="gps-watch">
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{t("gw_title")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day"), max: todayLocal() }} />
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("gw_hint")}</Typography>
      {!data ? <CircularProgress size={24} /> : !rows.length ? <Alert severity="info">{t("gw_empty")}</Alert> :
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ minWidth: 1000, "& th": { fontWeight: 700, bgcolor: "action.hover", whiteSpace: "nowrap" } }}>
            <TableHead><TableRow>
              {head("name", t("district"))}{head("pct", t("gw_today"))}{head("yesterday", t("gw_yesterday"))}
              <TableCell>{t("gw_week")}</TableCell>
              {head("went", t("gw_vehicles"))}{head("alerts", t("gw_alerts"))}{head("no_gps", t("gw_no_gps"))}
              {head("unassigned", t("gw_unassigned"))}{head("idle", t("gw_idle"))}<TableCell>{t("gw_computed")}</TableCell>
            </TableRow></TableHead>
            <TableBody>{rows.map((r) => (
              <TableRow key={r.district_id} hover onClick={() => setOpen(r)} sx={{ cursor: "pointer" }} data-watch-row={r.name}>
                <TableCell sx={{ fontWeight: 600, color: "primary.main" }}>{r.name}</TableCell>
                {pctCell(r.pct)}{pctCell(r.yesterday)}
                <TableCell><Week w={r.week} /></TableCell>
                <TableCell align="center" sx={{ fontFamily: "ui-monospace, monospace" }}>{r.vehicles ? `${r.went} / ${r.vehicles}` : "—"}</TableCell>
                {num(r.alerts, true)}{num(r.no_gps, true)}{num(r.unassigned, true)}{num(r.idle)}
                <TableCell sx={{ whiteSpace: "nowrap" }}>
                  {r.computed_at ? new Date(r.computed_at + "Z").toLocaleTimeString("ru-RU", { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" }) : "—"}
                  {r.stale && <Chip size="small" color="error" label={t("gw_stale")} sx={{ ml: 0.75 }} data-stale />}
                </TableCell>
              </TableRow>))}</TableBody>
          </Table>
        </TableContainer>}
    </Paper>
  );
}

/** 7 kunlik qamrov — kichik ustunli grafik (bo'sh kun — kulrang chiziqcha). */
function Week({ w }: { w: GpsCompareRow["week"] }) {
  return (
    <Stack direction="row" spacing={0.4} alignItems="flex-end" sx={{ height: 28 }} data-week>
      {w.map((x) => <Tooltip key={x.day} title={`${dmy(x.day)}: ${x.pct != null ? x.pct + "%" : "—"}`}>
        <Box sx={{ width: 9, height: x.pct == null ? 2 : Math.max(2, (x.pct / 100) * 28), borderRadius: 0.5,
          bgcolor: x.pct == null ? "action.disabledBackground" : pctColor(x.pct) }} />
      </Tooltip>)}
    </Stack>
  );
}
