import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { usePaged } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { GpsObjectKind, ObjectStatus, ObjectsStatusData } from "@/types";

const todayLocal = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
const dmy = (iso: string) => iso.split("-").reverse().join(".");
/** Agent (msp_qamrov.py) ranglari: fon va shrift. */
const COLOR: Record<ObjectStatus, [string, string]> = {
  bordi: ["#C6EFCE", "#006100"], boshqa: ["#FFE699", "#7F6000"], bormadi: ["#FFC7CE", "#9C0006"],
  qoshimcha: ["#E2EFDA", "#375623"], yoq: ["#EDEDED", "#808080"] };
const ORDER: ObjectStatus[] = ["bormadi", "boshqa", "bordi", "qoshimcha", "yoq"];
const HOURS = Array.from({ length: 12 }, (_, i) => i + 7); // 07..18
const hms = (s: number) => `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
const hourOf = (hm: string | null) => (hm ? Number(hm.slice(0, 2)) : null);

/**
 * «МСП va konteynerlar» (GPS H3, Windows agentidagidek): SmartGPS tashrif shablonidan tumandagi barcha mashinalar tashriflari,
 * geozonada ≥2 daqiqa — xizmat. Reja — «Kunlik ish jadvali». 5 holat, har tashrif alohida, soat chizig'i 07–18.
 */
export function ObjectsTab({ district, title }: { district: number; title?: string }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(todayLocal());
  const [kind, setKind] = useState<GpsObjectKind>("msp");
  const [data, setData] = useState<ObjectsStatusData | null>(null);
  const [filter, setFilter] = useState<ObjectStatus | "all">("all");
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const load = useCallback(async () => {
    try { setData(await gpsApi.objectsStatus(day, district)); } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => {
    if (day !== todayLocal()) return;
    const h = window.setInterval(load, 120_000);
    return () => window.clearInterval(h);
  }, [day, load]);
  const xlsx = async () => {
    setBusy(true);
    try { await gpsApi.objectsExport(kind, day, district); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const st = (s: ObjectStatus) => t(`obj_st_${s}`);
  const kd = data?.kinds[kind];
  const items = (kd?.items ?? []).filter((i) => filter === "all" || i.status === filter);
  const pg = usePaged(items);
  const k = kd?.kpi;
  const tiles: [string, number | string, string][] = k ? [
    [t("obj_k_plan"), k.plan, "#DDEBF7"], [st("bordi"), k.done, COLOR.bordi[0]], [st("boshqa"), k.other, COLOR.boshqa[0]],
    [st("bormadi"), k.missed, COLOR.bormadi[0]], [st("qoshimcha"), k.extra, COLOR.qoshimcha[0]],
    [t("obj_k_pct"), k.pct == null ? "—" : `${Math.round(k.pct)}%`, "transparent"]] : [];

  return (
    <Paper variant="outlined" sx={{ p: 2 }} data-objects-tab={district}>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("obj_title")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />
        <ToggleButtonGroup size="small" exclusive value={kind} onChange={(_, v) => v && (setKind(v), setFilter("all"))}>
          <ToggleButton value="msp" data-obj-kind="msp">МСП</ToggleButton>
          <ToggleButton value="kon" data-obj-kind="kon">{t("obj_kind_kon")}</ToggleButton>
        </ToggleButtonGroup>
        <Button size="small" variant="outlined" startIcon={<DownloadIcon />} disabled={busy} onClick={xlsx} data-obj-xlsx>
          {t("obj_xlsx")}</Button>
        {data && <Chip size="small" label={data.computed_at ? `${data.final ? t("obj_final") : t("obj_not_final")} · ${t("obj_updated",
          { t: new Date(data.computed_at + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit",
            day: "2-digit", month: "2-digit" }) })}` : t("obj_never")} color={data.final ? "success" : "default"} variant="outlined" />}
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
        {t("obj_hint", { m: Math.round((data?.rule.min_s ?? 120) / 60), s: data?.rule.day_start ?? "05:00" })}</Typography>
      {data?.error && <Alert severity="warning" sx={{ mb: 1.5 }}>{data.error}</Alert>}
      {!data || !kd ? <CircularProgress size={24} /> : !kd.items.length ? <Alert severity="info">{t("sch_no_objects")}</Alert> : <>
        <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }} data-obj-kpi>
          {tiles.map(([l, v, bg], i) => <Paper key={l} variant="outlined" sx={{ px: 1.5, py: 1, minWidth: 120, flex: "1 1 120px",
            bgcolor: bg, color: i === 5 ? (k!.pct != null && k!.pct >= 90 ? COLOR.bordi[1] : COLOR.bormadi[1]) : "#000" }}>
            <Typography variant="caption" sx={{ fontWeight: 700 }}>{l}</Typography>
            <Typography variant="h5" sx={{ fontWeight: 700 }}>{v}</Typography></Paper>)}
        </Stack>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
          {(["all", ...ORDER] as const).map((f) => <Chip key={f} clickable data-obj-filter={f}
            label={f === "all" ? t("obj_f_all") : `${st(f)} · ${kd.items.filter((i) => i.status === f).length}`}
            color={filter === f ? "primary" : "default"} variant={filter === f ? "filled" : "outlined"} onClick={() => setFilter(f)} />)}
        </Stack>
        <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 3fr) minmax(0, 1fr)" } }}>
          <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
            <Table size="small" sx={{ minWidth: 900 }}>
              <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "#DDEBF7" } }}>
                <TableCell>№</TableCell><TableCell>{t("obj_col_name")}</TableCell><TableCell>{t("sch_col_status")}</TableCell>
                <TableCell>{t("obj_col_plan")}</TableCell><TableCell>{t("obj_col_visits")}</TableCell>
                <TableCell>{t("obj_col_hours")}</TableCell><TableCell>{t("obj_col_group")}</TableCell><TableCell>MFY</TableCell>
              </TableRow></TableHead>
              <TableBody>{pg.rows.map((i, k) => { const n = pg.page * 10 + k;
                const [bg, fg] = COLOR[i.status];
                const hit = new Set(i.visits.flatMap((v) => {
                  const a = hourOf(v.in), b = hourOf(v.out ?? v.in);
                  return a == null || b == null ? [] : HOURS.filter((h) => a <= h && h <= b);
                }));
                return <TableRow key={`${i.name}-${n}`} hover data-obj={i.name} data-status={i.status}
                  sx={i.status === "yoq" ? { "& td": { color: "text.disabled" } } : undefined}>
                  <TableCell>{n + 1}</TableCell>
                  <TableCell sx={{ fontWeight: 700 }}>{i.name}</TableCell>
                  <TableCell><Chip size="small" label={i.status === "boshqa" && i.other.length ? `${st(i.status)}: ${i.other.join(", ")}` : st(i.status)}
                    sx={{ bgcolor: bg, color: fg, fontWeight: 700, maxWidth: 280 }} /></TableCell>
                  <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>{i.plan.join(", ")}</TableCell>
                  <TableCell>{i.visits.map((v, j) => <Typography key={j} variant="body2" sx={{ whiteSpace: "nowrap" }}>
                    <b>{v.unit}</b> {v.in}–{v.out ?? ""} · {hms(v.dur_s)}</Typography>)}
                    {i.short > 0 && <Typography variant="caption" color="text.secondary">{t("obj_short", { n: i.short })}</Typography>}
                  </TableCell>
                  <TableCell><Stack direction="row" spacing={0.25}>{HOURS.map((h) => <Box key={h} title={`${String(h).padStart(2, "0")}`}
                    sx={{ width: 10, height: 16, borderRadius: 0.5, border: 1, borderColor: "divider",
                      bgcolor: hit.has(h) ? "#63BE7B" : i.status === "bormadi" ? "#FDE9EA" : "transparent" }} />)}</Stack></TableCell>
                  <TableCell><Typography variant="caption">{i.groups.join(", ")}</Typography></TableCell>
                  <TableCell>{i.mahalla ?? ""}</TableCell>
                </TableRow>;
              })}</TableBody>
            </Table>
          </TableContainer>{pg.pager}
          <Paper variant="outlined" sx={{ p: 1.5 }} data-obj-groups>
            <Typography variant="subtitle2" sx={{ mb: 1 }}>{t("obj_groups")}</Typography>
            {kd.groups.map((g) => <Box key={g.group} sx={{ mb: 1.25 }}>
              <Stack direction="row" justifyContent="space-between"><Typography variant="body2" sx={{ fontWeight: 600 }}>{g.group}</Typography>
                <Typography variant="caption" color="text.secondary">{g.done} / {g.total}</Typography></Stack>
              <Box sx={{ height: 8, borderRadius: 4, overflow: "hidden", bgcolor: "action.hover" }}>
                <Box sx={{ height: "100%", width: `${g.total ? (100 * g.done) / g.total : 0}%`, bgcolor: "#63BE7B" }} /></Box>
            </Box>)}
          </Paper>
        </Box>
      </>}
    </Paper>
  );
}
