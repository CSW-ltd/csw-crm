import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Drawer, IconButton, Paper, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import CloseIcon from "@mui/icons-material/Close";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CoverageData, CoverageMahalla, CoveragePanel, StickStatus } from "@/types";
import { DayChart, MapAndAlerts, PanelKpis, StaleBanner, StickList, Timeline } from "./CoveragePanel";

const CoverageMap = lazy(() => import("@/components/CoverageMap"));  // Leaflet — alohida bo'lak

const todayLocal = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const hms = (s: number | null | undefined) => (s == null ? "" : `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`);
export const STICK_COLOR: Record<StickStatus, string> = { ok: "#2e7d32", prev: "#00897b", tez: "#8e24aa", yoq: "#d32f2f" };

/** Foiz katagi foni: qizil → sariq → yashil (agent Excel'idagi shartli formatlash kabi), mavzuga mos shaffof. */
function pctBg(p: number | null | undefined) {
  if (p == null) return undefined;
  const c = p >= 80 ? "#2e7d32" : p >= 50 ? "#f9a825" : "#d32f2f";
  return alpha(c, 0.18);
}

/**
 * «MFY qamrovi» (GPS PR-E) — agentning «Соатлик» jadvali: jadvaldagi har mahalla, unga biriktirilgan texnika, birinchi kirgan
 * vaqt, kechagi yakun, nazorat soatlari foizlari (hafta boshidan davom etuvchi; o'zgarmagan soat — qizil bo'sh katak), kunlik
 * qamrov, hududdan tashqari va ichida vaqt. Mahalla bosilsa — tafsilot paneli (tayoqchalar xaritada, 7 kun). Bugun — har daqiqa.
 */
export function CoverageTab({ district, title, canAck = false, onGo, onOpenVehicle }: { district: number; title?: string; canAck?: boolean;
  onGo?: (target: "mahalla" | "vehicle") => void; onOpenVehicle?: (id: number) => void }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(todayLocal());
  const [data, setData] = useState<CoverageData | null>(null);
  const [panel, setPanel] = useState<CoveragePanel | null>(null);  // PR-G2: KPI, xarita, grafik, vaqt chizig'i
  const [open, setOpen] = useState<number | null>(null);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const load = useCallback(async () => {
    try {
      const [c, p] = await Promise.all([gpsApi.coverage(day, district), gpsApi.coveragePanel(day, district)]);
      setData(c); setPanel(p);
    } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { setData(null); setPanel(null); load(); }, [load]);
  const today = day === todayLocal();
  useEffect(() => {
    if (day !== todayLocal()) return;
    const h = window.setInterval(load, 60_000);
    return () => window.clearInterval(h);
  }, [day, load]);
  const k = data?.kpi;
  const cps = data?.checkpoints ?? [];

  return (
    <Paper variant="outlined" sx={{ p: 2 }} data-coverage={district}>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("cov_title")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />
        <Box sx={{ flex: 1 }} />
        {data && <Typography variant="caption" color="text.secondary" data-cov-calc>
          {data.computed_at ? t(data.final ? "cov_calc_final" : "cov_calc", { t: new Date(data.computed_at + "Z").toLocaleTimeString("ru-RU", { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" }) })
            : t("cov_not_calc")}</Typography>}
        <Button variant="outlined" startIcon={<DownloadIcon />} onClick={() => gpsApi.coverageExport(day, district).catch(fail)}
          data-cov-export>{t("cov_export")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
        {t("cov_hint", { v: data?.vmax ?? 15, w: data?.workday ?? "07:00-18:00" })}</Typography>
      {panel && <Stack spacing={1.5} sx={{ mb: 1.5 }}><StaleBanner p={panel} today={today} /><PanelKpis p={panel} /></Stack>}
      {!data ? <CircularProgress size={24} /> : !data.groups.length ? <Alert severity="info">{t("cov_empty")}</Alert> :
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ minWidth: 980, "& td, & th": { borderRight: 1, borderRightColor: "divider" } }}>
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover", textAlign: "center", lineHeight: 1.2 } }}>
              <TableCell sx={{ width: 40 }}>{t("sch_col_n")}</TableCell><TableCell sx={{ textAlign: "left !important" }}>MFY</TableCell>
              <TableCell>{t("cov_col_vehicle")}</TableCell><TableCell>{t("cov_col_first")}</TableCell><TableCell>{t("cov_col_yesterday")}</TableCell>
              {cps.map((c) => <TableCell key={c}>{c}</TableCell>)}
              <TableCell>{t("cov_col_day")}</TableCell><TableCell>{t("cov_col_out")}</TableCell><TableCell>{t("cov_col_in")}</TableCell>
            </TableRow></TableHead>
            <TableBody>
              {data.groups.map((g, n) => {
                const vs = g.vehicles.length ? g.vehicles : [null];
                return vs.map((v, j) => (
                  <TableRow key={`${g.mahalla_id}-${j}`} hover data-cov-row={g.name}>
                    {j === 0 && <>
                      <TableCell rowSpan={vs.length} sx={{ color: "text.secondary" }}>{n + 1}</TableCell>
                      <TableCell rowSpan={vs.length}>
                        <Box component="button" type="button" onClick={() => setOpen(g.mahalla_id)} data-cov-open={g.name}
                          sx={{ all: "unset", cursor: "pointer", fontWeight: 600, color: "primary.main", "&:hover": { textDecoration: "underline" } }}>
                          {g.name}</Box>
                        <Typography variant="caption" display="block" color="text.secondary">
                          {g.computed ? t("cov_sticks", { n: g.total }) : t("cov_not_calc")}</Typography>
                      </TableCell>
                    </>}
                    <TableCell sx={{ fontFamily: "ui-monospace, monospace", whiteSpace: "nowrap" }}>
                      {v?.plate ?? "—"}{v && !v.has_gps && <Chip size="small" color="error" variant="outlined" label={t("cov_no_gps")} sx={{ ml: 0.5 }} />}</TableCell>
                    <TableCell align="center">{v?.first_in ?? ""}</TableCell>
                    {j === 0 && <>
                      <TableCell rowSpan={vs.length} align="center" sx={{ bgcolor: pctBg(g.yesterday) }}>{g.yesterday != null ? `${g.yesterday}%` : ""}</TableCell>
                      {g.checkpoints.map((c, i) => <TableCell key={i} rowSpan={vs.length} align="center" data-cp={cps[i]}
                        sx={{ bgcolor: c?.same ? alpha("#ff4b4b", 0.55) : pctBg(c?.pct) }}>
                        {c && !c.same ? `${c.pct}%` : ""}</TableCell>)}
                      <TableCell rowSpan={vs.length} align="center" sx={{ fontWeight: 700, bgcolor: pctBg(g.day) }}>{g.day != null ? `${g.day}%` : ""}</TableCell>
                    </>}
                    <TableCell align="center">{hms(v?.outside_s)}</TableCell>
                    <TableCell align="center">{hms(v?.inside_s)}</TableCell>
                  </TableRow>));
              })}
              <TableRow sx={{ "& td": { fontWeight: 700, bgcolor: "action.hover" } }}>
                <TableCell colSpan={5} align="right">{t("cov_total")}</TableCell>
                {k!.checkpoints.map((p, i) => <TableCell key={i} align="center">{p != null ? `${p}%` : ""}</TableCell>)}
                <TableCell align="center">{k!.pct != null ? `${k!.pct}%` : ""}</TableCell><TableCell colSpan={2} />
              </TableRow>
            </TableBody>
          </Table>
        </TableContainer>}
      <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1 }}>{t("cov_legend")}</Typography>
      {panel && <Stack spacing={1.5} sx={{ mt: 2 }}>
        <MapAndAlerts district={district} day={day} today={today} p={panel} canAck={canAck} onGo={(to) => onGo?.(to)} />
        <DayChart p={panel} />
        <Timeline p={panel} onOpenVehicle={onOpenVehicle} />
        {panel.sticks.length > 0 && <StickList p={panel} />}
      </Stack>}
      {open != null && <MahallaDrawer id={open} day={day} district={district} onClose={() => setOpen(null)} />}
    </Paper>
  );
}

/** Mahalla tafsiloti: tayoqchalar holati (xaritada va ro'yxatda), 7 kunlik qamrov, biriktirilgan texnika. */
function MahallaDrawer({ id, day, district, onClose }: { id: number; day: string; district: number; onClose: () => void }) {
  const { t, tErr } = useI18n();
  const [d, setD] = useState<CoverageMahalla | null>(null);
  useEffect(() => {
    setD(null);
    gpsApi.coverageMahalla(id, day, district).then(setD).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, day, district]);
  const labels: Record<StickStatus, string> = { ok: t("cov_st_ok"), prev: t("cov_st_prev"), tez: t("cov_st_tez"), yoq: t("cov_st_yoq") };
  const order: StickStatus[] = ["yoq", "tez", "prev", "ok"];
  return (
    <Drawer anchor="right" open onClose={onClose} PaperProps={{ sx: { width: { xs: "100%", sm: 520 }, p: 2 } }}>
      <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{d?.name ?? "…"}</Typography>
        <IconButton onClick={onClose} aria-label={t("close")}><CloseIcon /></IconButton>
      </Stack>
      {!d ? <CircularProgress size={24} /> : <Stack spacing={1.5} data-cov-drawer={d.name}>
        <Typography variant="body2" color="text.secondary">{dmy(d.day)} · {t("cov_sticks", { n: d.total })}
          {d.pct != null && <> · <b>{d.pct}%</b></>}{d.vehicles.length ? ` · ${d.vehicles.join(", ")}` : ""}</Typography>
        <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
          {order.map((s) => <Chip key={s} size="small" label={`${labels[s]}: ${d.counts[s]}`} data-count={s}
            sx={{ bgcolor: alpha(STICK_COLOR[s], 0.18), color: "text.primary", fontWeight: 600, borderLeft: `4px solid ${STICK_COLOR[s]}` }} />)}
        </Stack>
        {(d.boundary || d.sticks.length > 0) && <Suspense fallback={<CircularProgress size={24} />}>
          <CoverageMap boundary={d.boundary} sticks={d.sticks} labels={labels} /></Suspense>}
        <Box>
          <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{t("cov_week")}</Typography>
          <Stack direction="row" spacing={0.75} alignItems="flex-end" sx={{ height: 90 }} data-cov-history>
            {d.history.map((h) => <Tooltip key={h.day} title={`${dmy(h.day)}: ${h.pct != null ? h.pct + "%" : "—"}`}>
              <Stack alignItems="center" sx={{ flex: 1, height: "100%", justifyContent: "flex-end" }}>
                <Box sx={{ width: "100%", height: `${Math.max(2, (h.pct ?? 0) * 0.65)}px`, borderRadius: 0.5,
                  bgcolor: h.pct == null ? "action.disabledBackground" : pctBg(h.pct)?.replace(/0\.18\)$/, "0.8)") }} />
                <Typography variant="caption" color="text.secondary">{h.day.slice(8, 10)}</Typography>
              </Stack></Tooltip>)}
          </Stack>
        </Box>
        <Box>
          <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{t("cov_sticks_list")}</Typography>
          {[...d.sticks].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status)).map((s) =>
            <Stack key={s.id} direction="row" spacing={1} alignItems="center" sx={{ py: 0.25, fontSize: 14 }} data-stick={s.status}>
              <Box sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: STICK_COLOR[s.status], flexShrink: 0 }} />
              <Box sx={{ flex: 1 }}>{s.name ?? `#${s.id}`}</Box>
              <Typography variant="caption" color="text.secondary">{labels[s.status]}{s.at ? ` · ${s.at}` : ""}
                {s.speed != null ? ` · ${Math.round(s.speed)} km/soat` : ""}{s.near_m != null ? ` · ${s.near_m} m` : ""}</Typography>
            </Stack>)}
        </Box>
      </Stack>}
    </Drawer>
  );
}
