import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Paper, Stack, Table,
  TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { usePaged } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { TexReport, TexRow } from "@/types";

const todayLocal = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const hms = (s: number | null | undefined) => (s == null || s < 60 ? "" : `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`);
const num = (v: number | null | undefined, d = 1) => (v == null ? "" : v.toFixed(d).replace(/\.0$/, ""));
const G0 = 6 * 60, G1 = 20 * 60;  // smena chizig'i: 06:00–20:00 (daqiqa)
const MV = "#2e7d32", ST = "#f9a825", IDLE = "#d32f2f";
type Filter = "all" | "work" | "viol";
type Sort = "mv" | "km" | "pl";

/** Epoch → Toshkent kunidagi daqiqa (06:00–20:00 oralig'iga qisiladi). */
const mins = (t: number, day: string) => Math.max(G0, Math.min(G1, (t - Date.parse(day + "T00:00:00+05:00") / 1000) / 60));

/**
 * «Texnika» (GPS PR-F): agentning kunlik hisoboti (A–AD, smena bo'yicha) va v3 «Bugun» ko'rinishi — 6 KPI, smena chizig'i,
 * turib qolganlar. Hisob har soatda (06:05–18:05), ertasi 10:05 da yakuniy. Excel — oy bo'yicha, agent formatida.
 */
export function TexnikaTab({ district, title }: { district: number; title?: string }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(todayLocal());
  const [data, setData] = useState<TexReport | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("mv");
  const [idleEdit, setIdleEdit] = useState<TexRow | null>(null);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const load = useCallback(async () => {
    try { setData(await gpsApi.texnika(day, district)); } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => {
    if (day !== todayLocal()) return;
    const h = window.setInterval(load, 5 * 60_000);
    return () => window.clearInterval(h);
  }, [day, load]);

  const rows = data?.rows ?? [];
  const pg = usePaged(rows);
  const lines = useMemo(() => {
    const seg = new Map((data?.timeline ?? []).map((x) => [x.vehicle_id, x.segs]));
    let ls = rows.filter((r) => r.went).map((r) => ({ r, segs: seg.get(r.vehicle_id) ?? [] }));
    if (filter === "viol") ls = ls.filter((x) => (x.r.v.tezlik_soni ?? 0) > 0 || (x.r.v.toxtash_soni ?? 0) > 0);
    const mv = (x: { r: TexRow }) => x.r.v.harakat ?? 0;
    return [...ls].sort((a, b) => (sort === "mv" ? mv(b) - mv(a) : sort === "km" ? (b.r.v.probeg ?? 0) - (a.r.v.probeg ?? 0) : a.r.plate.localeCompare(b.r.plate)));
  }, [rows, data, filter, sort]);
  const idle = rows.filter((r) => r.idle);
  const k = data?.kpi;

  return (
    <Paper variant="outlined" sx={{ p: 2 }} data-texnika={district}>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("tex_title")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />
        <Box sx={{ flex: 1 }} />
        {data && <Typography variant="caption" color="text.secondary" data-tex-calc>
          {data.computed_at ? t(data.final ? "cov_calc_final" : "cov_calc", { t: new Date(data.computed_at + "Z").toLocaleTimeString("ru-RU",
            { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" }) }) : t("cov_not_calc")}</Typography>}
        <Button variant="outlined" startIcon={<DownloadIcon />} onClick={() => gpsApi.texnikaExport(day, district).catch(fail)}
          data-tex-export>{t("tex_export")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("tex_hint")}</Typography>
      {!data ? <CircularProgress size={24} /> : !rows.length ? <Alert severity="info">{t("sch_no_vehicles")}</Alert> : <>
        <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ mb: 2 }} data-tex-kpi>
          {[[t("tex_kpi_out"), `${k!.out} / ${k!.all}`, k!.all ? k!.out / k!.all : null],
            [t("tex_kpi_idle"), String(k!.idle), null, k!.idle ? t("tex_kpi_idle_max", { n: k!.idle_max }) : ""],
            [t("tex_kpi_km"), `${num(k!.km)} km`, null, t("tex_kpi_fuel", { n: num(k!.fuel) })],
            [t("tex_kpi_pol"), String(k!.poligon)],
            [t("tex_kpi_stop"), String(k!.stop10), null, hms(k!.stop10_s)],
            [t("tex_kpi_speed"), String(k!.speed)]].map(([l, v, bar, sub], i) =>
            <Paper key={i} variant="outlined" sx={{ px: 1.5, py: 1, minWidth: 150, flex: "1 1 150px" }}>
              <Typography variant="caption" color="text.secondary">{l}</Typography>
              <Typography variant="h6" sx={{ lineHeight: 1.3, color: i === 1 && k!.idle ? IDLE : i === 5 && k!.speed ? IDLE : undefined }}>{v as string}</Typography>
              {bar != null && <Box sx={{ height: 6, borderRadius: 3, bgcolor: "action.hover", overflow: "hidden" }}>
                <Box sx={{ height: "100%", width: `${(bar as number) * 100}%`, bgcolor: MV }} /></Box>}
              {sub ? <Typography variant="caption" color="text.secondary">{sub as string}</Typography> : null}
            </Paper>)}
        </Stack>

        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 3fr) minmax(0, 1fr)" }, mb: 2 }}>
          <Paper variant="outlined" sx={{ p: 1.5 }} data-tex-timeline>
            <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
              <Typography variant="subtitle2" sx={{ flex: 1 }}>{t("tex_timeline")}</Typography>
              {(["all", "work", "viol"] as Filter[]).map((f) => <Chip key={f} size="small" clickable label={t(`tex_f_${f}`)}
                color={filter === f ? "primary" : "default"} variant={filter === f ? "filled" : "outlined"} onClick={() => setFilter(f)} />)}
              <TextField select size="small" value={sort} onChange={(e) => setSort(e.target.value as Sort)} sx={{ width: 160 }}
                label={t("tex_sort")}>
                <MenuItem value="mv">{t("tex_sort_mv")}</MenuItem><MenuItem value="km">{t("tex_sort_km")}</MenuItem>
                <MenuItem value="pl">{t("tex_sort_pl")}</MenuItem></TextField>
            </Stack>
            <Stack direction="row" sx={{ pl: "130px", pr: "110px", mb: 0.5 }}>
              <Box sx={{ position: "relative", flex: 1, height: 16 }}>
                {[6, 8, 10, 12, 14, 16, 18, 20].map((h) => <Typography key={h} variant="caption" color="text.secondary"
                  sx={{ position: "absolute", left: `${((h * 60 - G0) / (G1 - G0)) * 100}%`, transform: "translateX(-50%)" }}>{String(h).padStart(2, "0")}</Typography>)}
              </Box>
            </Stack>
            {filter !== "work" && idle.map((r) => <Stack key={`i${r.vehicle_id}`} direction="row" alignItems="center" sx={{ mb: 0.5 }}>
              <Box sx={{ width: 130, flexShrink: 0 }}><Typography variant="body2" sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, color: IDLE }}>{r.plate}</Typography>
                <Typography variant="caption" color="text.secondary">{t("tex_idle_days", { n: r.idle?.days ?? "?" })}</Typography></Box>
              <Box sx={{ flex: 1, height: 14, borderRadius: 1, bgcolor: alpha(IDLE, 0.15) }} /><Box sx={{ width: 110 }} /></Stack>)}
            {lines.map(({ r, segs }) => <Stack key={r.vehicle_id} direction="row" alignItems="center" sx={{ mb: 0.5 }} data-tl={r.plate}>
              <Box sx={{ width: 130, flexShrink: 0 }}><Typography variant="body2" sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{r.plate}</Typography>
                <Typography variant="caption" color="text.secondary" noWrap component="div">{r.mahallas.join(" + ") || (r.service === "legal" ? t("sch_mode_legal") : "")}</Typography></Box>
              <Box sx={{ position: "relative", flex: 1, height: 14, borderRadius: 1, bgcolor: "action.hover" }}>
                {segs.map(([a, b, kind], i) => { const x0 = mins(a, day), x1 = mins(b, day); return x1 > x0 &&
                  <Tooltip key={i} title={`${kind === "mv" ? t("tex_mv") : t("tex_st")}: ${new Date(a * 1000).toLocaleTimeString("ru-RU", { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" })}–${new Date(b * 1000).toLocaleTimeString("ru-RU", { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit" })}`}>
                    <Box sx={{ position: "absolute", top: 0, bottom: 0, left: `${((x0 - G0) / (G1 - G0)) * 100}%`, width: `${((x1 - x0) / (G1 - G0)) * 100}%`,
                      bgcolor: kind === "mv" ? MV : ST, borderRadius: 0.5 }} /></Tooltip>; })}
              </Box>
              <Box sx={{ width: 110, pl: 1, flexShrink: 0 }}><Typography variant="caption" component="div"><b>{num(r.v.probeg)} km</b> · {r.v.poligon ?? 0} pol.</Typography>
                <Typography variant="caption" color="text.secondary">{r.shift?.start ?? "—"}–{r.shift?.end ?? "…"}</Typography></Box>
            </Stack>)}
            <Stack direction="row" spacing={2} sx={{ mt: 1 }}>
              {[[MV, t("tex_mv")], [ST, t("tex_st")], [IDLE, t("tex_idle")]].map(([c, l]) => <Stack key={l} direction="row" spacing={0.5} alignItems="center">
                <Box sx={{ width: 12, height: 8, bgcolor: c, borderRadius: 0.5 }} /><Typography variant="caption">{l}</Typography></Stack>)}
            </Stack>
          </Paper>
          <Paper variant="outlined" sx={{ p: 1.5 }} data-tex-idle>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>{t("tex_idle_list")}</Typography>
            {idle.map((r) => <Stack key={r.vehicle_id} direction="row" spacing={1} alignItems="center" sx={{ py: 0.5, borderBottom: 1, borderColor: "divider" }}>
              <Box sx={{ flex: 1 }}><Typography variant="body2" sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{r.plate}</Typography>
                <Typography variant="caption" color="text.secondary">{r.idle?.since ? t("tex_since", { d: dmy(r.idle.since) }) : t("tex_no_history")}
                  {r.has_gps === false ? ` · ${t("tex_no_gps")}` : ""}{r.idle?.manual ? ` · ${t("tex_manual")}` : ""}</Typography></Box>
              <Typography variant="body2" sx={{ color: IDLE, fontWeight: 700 }}>{r.idle?.days != null ? t("tex_idle_days", { n: r.idle.days }) : "?"}</Typography>
              <Button size="small" onClick={() => setIdleEdit(r)} data-idle-edit={r.plate}>{t("edit")}</Button>
            </Stack>)}
            {!idle.length && <Typography variant="body2" color="text.secondary">{t("tex_no_idle")}</Typography>}
          </Paper>
        </Box>

        <Typography variant="subtitle2" sx={{ mb: 1 }}>{t("tex_table")}</Typography>
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ minWidth: 1500, "& td, & th": { borderRight: 1, borderRightColor: "divider", whiteSpace: "nowrap" } }}>
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "background.paper", textAlign: "center", lineHeight: 1.2, fontSize: 12,
              backgroundImage: (th) => `linear-gradient(${th.palette.action.hover}, ${th.palette.action.hover})` } }}>
              {["№", t("sch_col_plate"), t("live_driver"), "MFY", t("tex_c_out"), t("tex_c_in"), t("tex_c_total"), t("tex_c_stand"),
                t("tex_c_motor"), t("tex_c_move"), t("tex_c_idle"), t("tex_c_gas"), t("tex_c_pol"), t("tex_c_km"), t("tex_c_fuel"),
                t("tex_c_trip_t"), t("tex_c_trip_km"), t("tex_c_trip_f"), t("tex_c_stop_n"), t("tex_c_stop_t"), t("tex_c_sp_n"),
                "65–75", "76–90", "91+", t("tex_c_since"), t("tex_c_days"), t("tex_c_note")].map((h, i) =>
                <TableCell key={i} sx={i < 2 ? { position: "sticky", left: i ? 40 : 0, zIndex: 3 } : undefined}>{h}</TableCell>)}
            </TableRow></TableHead>
            <TableBody>{pg.rows.map((r, k) => { const n = pg.page * 10 + k;
              const v = r.v, w = r.went && r.has_gps;
              return <TableRow key={r.vehicle_id} hover data-tex-row={r.plate} data-went={r.went || undefined}
                sx={{ "& td": { bgcolor: "background.paper", backgroundImage: r.idle ? `linear-gradient(${alpha(IDLE, 0.08)}, ${alpha(IDLE, 0.08)})` : "none" } }}>
                <TableCell sx={{ position: "sticky", left: 0, zIndex: 2, width: 40 }}>{n + 1}</TableCell>
                <TableCell sx={{ position: "sticky", left: 40, zIndex: 2, fontFamily: "ui-monospace, monospace", fontWeight: 700,
                  color: r.went ? MV : r.idle ? IDLE : undefined }}>{r.plate}</TableCell>
                <TableCell>{r.driver ?? ""}</TableCell>
                <TableCell sx={{ whiteSpace: "normal !important", minWidth: 160 }}>{r.mahallas.join(", ") || (r.service === "legal" ? t("sch_mode_legal") : "")}</TableCell>
                <TableCell align="center">{w ? r.shift?.start ?? "" : ""}</TableCell>
                <TableCell align="center">{w ? r.shift?.end ?? (r.shift?.open ? "…" : "") : ""}</TableCell>
                {(["umumiy", "turish", "motor", "harakat", "xolostoy"] as const).map((k) => <TableCell key={k} align="center">{w ? hms(v[k]) : ""}</TableCell>)}
                <TableCell align="center">{w ? Math.round(v.gaz ?? 0) : ""}</TableCell>
                <TableCell align="center">{w ? Math.round(v.poligon ?? 0) : ""}</TableCell>
                <TableCell align="center">{w ? num(v.probeg) : ""}</TableCell>
                <TableCell align="center">{w ? num(v.yoqilgi) : ""}</TableCell>
                <TableCell align="center">{w && r.trip ? hms(r.trip.time) : w ? "0" : ""}</TableCell>
                <TableCell align="center">{w ? num(r.trip?.km ?? 0) : ""}</TableCell>
                <TableCell align="center">{w ? num(r.trip?.fuel ?? 0) : ""}</TableCell>
                <TableCell align="center">{w ? Math.round(v.toxtash_soni ?? 0) : ""}</TableCell>
                <TableCell align="center">{w ? hms(v.toxtash_vaqt) : ""}</TableCell>
                <TableCell align="center" sx={{ color: w && (v.tezlik_soni ?? 0) > 0 ? IDLE : undefined }}>{w ? Math.round(v.tezlik_soni ?? 0) : ""}</TableCell>
                {[0, 1, 2].map((i) => <TableCell key={`b${i}`} align="center">{w ? v.tezlik_oraliq?.[i] ?? "" : ""}</TableCell>)}
                <TableCell align="center">{r.idle ? (r.idle.since ? dmy(r.idle.since) : t("tex_no_history")) : ""}</TableCell>
                <TableCell align="center" sx={{ color: IDLE, fontWeight: 700 }}>{r.idle?.days ?? ""}</TableCell>
                <TableCell><Typography variant="caption" color="text.secondary">
                  {r.has_gps === false ? t("tex_no_gps") : r.error ? r.error : !r.computed ? t("cov_not_calc") : ""}</Typography></TableCell>
              </TableRow>;
            })}</TableBody>
          </Table>
        </TableContainer>{pg.pager}
      </>}
      {idleEdit && <IdleDialog row={idleEdit} onClose={() => setIdleEdit(null)} onSave={async (d) => {
        try { await gpsApi.setIdle(idleEdit.vehicle_id, d, district); setIdleEdit(null); toast(t("saved")); await load(); } catch (e) { fail(e); }
      }} />}
    </Paper>
  );
}

/** To'xtagan sanani qo'lda kiritish — GPS tarixi bo'lmagan mashina uchun (yurgan kun qo'lda kiritilgandan ustun). */
function IdleDialog({ row, onSave, onClose }: { row: TexRow; onSave: (d: string | null) => void; onClose: () => void }) {
  const { t } = useI18n();
  const [d, setD] = useState(row.idle?.manual && row.idle.since ? row.idle.since : "");
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>{t("tex_idle_edit")} — {row.plate}</DialogTitle>
      <DialogContent>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>{t("tex_idle_hint")}</Typography>
        <TextField type="date" fullWidth value={d} onChange={(e) => setD(e.target.value)} label={t("tex_c_since")} InputLabelProps={{ shrink: true }}
          inputProps={{ max: todayLocal() }} id="idle-date" />
      </DialogContent>
      <DialogActions>
        {row.idle?.manual && <Button color="error" onClick={() => onSave(null)}>{t("tex_idle_clear")}</Button>}
        <Box sx={{ flex: 1 }} />
        <Button onClick={onClose}>{t("cancel")}</Button>
        <Button variant="contained" disableElevation disabled={!d} onClick={() => onSave(d)}>{t("save")}</Button>
      </DialogActions>
    </Dialog>
  );
}
