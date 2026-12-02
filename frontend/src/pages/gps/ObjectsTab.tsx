import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Chip, CircularProgress, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField,
  Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { ObjectStatus, ObjectsStatusData } from "@/types";

const todayLocal = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
const dmy = (iso: string) => iso.split("-").reverse().join(".");
/** v3 rang ma'nolari: yashil — xizmat ko'rsatildi, sariq — kutilmoqda, binafsha — qisqa, qizil — ko'rsatilmadi, kulrang — biriktirilmagan. */
const COLOR: Record<ObjectStatus, string> = { ok: "#2e7d32", wait: "#f9a825", short: "#8e24aa", miss: "#d32f2f", none: "#9e9e9e" };
const ORDER: ObjectStatus[] = ["ok", "wait", "short", "miss", "none"];
type Filter = "all" | "msp" | "kon" | "miss" | "none";
const mmss = (s: number | null) => (s == null ? "" : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`);

/**
 * «МСП va konteynerlar» (GPS PR-E): SmartGPS doira geozonalari. Biriktirilgan mashina doiraga kirib, kamida 1 daqiqa
 * (≤5 km/soat) turgan bo'lsa — xizmat ko'rsatildi. Biriktirish «Kunlik ish jadvali»da. Hisob har 5 daqiqada (gps-worker).
 */
export function ObjectsTab({ district, title }: { district: number; title?: string }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(todayLocal());
  const [data, setData] = useState<ObjectsStatusData | null>(null);
  const [filter, setFilter] = useState<Filter>("all");
  const load = useCallback(async () => {
    try { setData(await gpsApi.objectsStatus(day, district)); } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => {
    if (day !== todayLocal()) return;
    const h = window.setInterval(load, 60_000);
    return () => window.clearInterval(h);
  }, [day, load]);
  const st = (s: ObjectStatus) => t(`obj_st_${s}`);
  const items = (data?.items ?? []).filter((i) => filter === "all" || i.kind === filter || i.status === filter);
  const k = data?.kpi;

  return (
    <Paper variant="outlined" sx={{ p: 2 }} data-objects-tab={district}>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("obj_title")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
        {t("obj_hint", { v: data?.rule.vmax ?? 5, m: Math.round((data?.rule.min_s ?? 60) / 60) })}</Typography>
      {!data ? <CircularProgress size={24} /> : !data.items.length ? <Alert severity="info">{t("sch_no_objects")}</Alert> : <>
        <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }} data-obj-kpi>
          {[[t("obj_kpi_msp"), k!.msp.ok, k!.msp.total], [t("obj_kpi_kon"), k!.kon.ok, k!.kon.total]].map(([l, a, b]) =>
            <Paper key={l as string} variant="outlined" sx={{ px: 1.5, py: 1, minWidth: 180, flex: "1 1 180px" }}>
              <Typography variant="caption" color="text.secondary">{l}</Typography>
              <Typography variant="h6">{a}<Typography component="span" color="text.secondary"> / {b}</Typography></Typography>
              <Box sx={{ height: 6, borderRadius: 3, bgcolor: "action.hover", overflow: "hidden" }}>
                <Box sx={{ height: "100%", width: `${(b as number) ? (100 * (a as number)) / (b as number) : 0}%`, bgcolor: COLOR.ok }} /></Box>
            </Paper>)}
          {[[t("obj_st_miss"), k!.miss], [t("obj_st_none"), k!.none]].map(([l, v]) =>
            <Paper key={l as string} variant="outlined" sx={{ px: 1.5, py: 1, minWidth: 140, flex: "1 1 140px" }}>
              <Typography variant="caption" color="text.secondary">{l}</Typography><Typography variant="h6">{v}</Typography></Paper>)}
        </Stack>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
          {(["all", "msp", "kon", "miss", "none"] as Filter[]).map((f) => <Chip key={f} clickable data-obj-filter={f}
            label={t(`obj_f_${f}`)} color={filter === f ? "primary" : "default"} variant={filter === f ? "filled" : "outlined"}
            onClick={() => setFilter(f)} />)}
        </Stack>
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 2fr) minmax(0, 1fr)" } }}>
          <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
            <Table size="small" sx={{ minWidth: 720 }}>
              <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
                <TableCell>{t("obj_col_name")}</TableCell><TableCell>{t("obj_col_kind")}</TableCell><TableCell>{t("obj_col_group")}</TableCell>
                <TableCell>MFY</TableCell><TableCell>{t("cov_col_vehicle")}</TableCell><TableCell>{t("sch_col_status")}</TableCell>
                <TableCell>{t("obj_col_in")}</TableCell><TableCell>{t("obj_col_stay")}</TableCell>
              </TableRow></TableHead>
              <TableBody>{items.map((i) => <TableRow key={i.id} hover data-obj={i.name} data-status={i.status}>
                <TableCell sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{i.name}</TableCell>
                <TableCell>{i.kind === "msp" ? "МСП" : t("obj_kind_kon")}</TableCell>
                <TableCell><Typography variant="caption">{i.group}</Typography></TableCell>
                <TableCell>{i.mahalla ?? "—"}</TableCell>
                <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>{i.by ?? i.vehicles.join(", ") ?? ""}</TableCell>
                <TableCell><Chip size="small" label={st(i.status)}
                  sx={{ bgcolor: alpha(COLOR[i.status], 0.2), borderLeft: `4px solid ${COLOR[i.status]}`, fontWeight: 600 }} /></TableCell>
                <TableCell>{i.entered ?? ""}</TableCell><TableCell>{mmss(i.stay_s)}</TableCell>
              </TableRow>)}</TableBody>
            </Table>
          </TableContainer>
          <Paper variant="outlined" sx={{ p: 1.5 }} data-obj-groups>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>{t("obj_groups")}</Typography>
            {data.groups.map((g) => <Box key={`${g.kind}-${g.group}`} sx={{ mb: 1.25 }}>
              <Stack direction="row" justifyContent="space-between"><Typography variant="body2" sx={{ fontWeight: 600 }}>{g.group}</Typography>
                <Typography variant="caption" color="text.secondary">{g.ok} / {g.total}</Typography></Stack>
              <Stack direction="row" sx={{ height: 8, borderRadius: 4, overflow: "hidden", bgcolor: "action.hover" }}>
                {ORDER.map((s) => g[s] > 0 && <Box key={s} title={`${st(s)}: ${g[s]}`} sx={{ width: `${(100 * g[s]) / g.total}%`, bgcolor: COLOR[s] }} />)}
              </Stack>
            </Box>)}
            <Typography variant="caption" color="text.secondary">{t("obj_legend")}</Typography>
          </Paper>
        </Box>
      </>}
    </Paper>
  );
}
