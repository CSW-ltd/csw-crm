/** Admin › GPS geozonalar › «Arxiv» (A bosqich, 2026-12-16): SmartGPS ma'lumotini S3'ga yig'ish — yoqish / to'xtatish, tumanlar, holat,
 * geozona o'zgarishlari. Xodimlarga ko'rinmaydi. Server: services/gps/archive_view.py, worker: app/gps/archive.py. */
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, FormControlLabel, Paper, Stack, Switch, TextField, Typography } from "@mui/material";
import { dispatchApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { formatDateTime } from "@/lib/format";
import type { ArchiveStatus, ZoneChange } from "@/types";

const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const at = (s: string) => formatDateTime(new Date(s + "Z"));
const size = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(2)} GB` : b >= 1e6 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`);

export function ArchiveCard() {
  const { t, tErr } = useI18n();
  const [d, setD] = useState<ArchiveStatus | null>(null);
  const [days, setDays] = useState("");
  const [win, setWin] = useState("");
  const [busy, setBusy] = useState(false);
  const [zones, setZones] = useState<ZoneChange[] | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const fill = (x: ArchiveStatus) => { setD(x); setDays(String(x.settings.days_back)); setWin(x.settings.window); };
  useEffect(() => {
    dispatchApi.archive().then(fill).catch(fail);
    const h = setInterval(() => dispatchApi.archive().then(setD).catch(() => undefined), 30_000);  // worker ishlayotganda sonlar o'sib boradi
    return () => clearInterval(h);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const l = useList(d?.rows, { cols: { district: (r) => r.district, ok: (r) => r.ok, empty: (r) => r.empty, error: (r) => r.error, bytes: (r) => r.bytes,
    oldest: (r) => r.oldest, imei: (r) => r.ref?.imei }, text: (r) => [r.district ?? ""] });
  const z = useList(zones, { cols: { at: (r) => r.at, name: (r) => r.name, district: (r) => r.district, action: (r) => r.action }, text: (r) => [r.name ?? "", r.district ?? ""] });
  if (!d) return null;
  const s = d.settings;
  const save = async (body: Partial<ArchiveStatus["settings"]>) => {
    setBusy(true);
    try { fill(await dispatchApi.saveArchive(body)); toast(t("saved")); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const retry = async () => {
    setBusy(true);
    try { const r = await dispatchApi.retryArchive(); toast(t("arc_retry_done", { n: r.n }), "success"); setD(await dispatchApi.archive()); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const toggle = (id: number, on: boolean) => save({ districts: on ? [...s.districts, id] : s.districts.filter((x) => x !== id) });
  const sum = (k: "ok" | "empty" | "error" | "bytes") => d.rows.reduce((a, r) => a + r[k], 0);
  const errors = sum("error");

  return <Paper variant="outlined" sx={{ p: 2 }} id="gps-archive">
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      <Typography variant="subtitle1" fontWeight={600}>{t("arc_title")}</Typography>
      <Chip size="small" color={s.enabled && s.districts.length ? "success" : "default"} label={t(s.enabled ? (s.districts.length ? "arc_on" : "arc_no_district") : "arc_off")} />
      <Box sx={{ flex: 1 }} />
      <FormControlLabel label={t("arc_switch")} control={<Switch id="arc-enabled" checked={s.enabled} disabled={busy} onChange={(e) => save({ enabled: e.target.checked })} />} />
    </Stack>
    <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("arc_hint")}</Typography>
    {d.halted_until && <Alert severity="warning" sx={{ mb: 1.5 }}>{t("arc_halted", { at: at(d.halted_until.slice(0, 19)), e: d.halt_error ?? "" })}</Alert>}
    <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="flex-start" sx={{ mb: 1.5 }}>
      <TextField size="small" id="arc-window" label={t("arc_window")} value={win} onChange={(e) => setWin(e.target.value)} sx={{ width: 190 }} helperText={t("covs_h_std", { d: "20:00-05:00" })} />
      <TextField size="small" id="arc-days" type="number" label={t("arc_days")} value={days} onChange={(e) => setDays(e.target.value)} sx={{ width: 190 }} helperText={`1–${d.max_back}`} />
      <Button variant="contained" disableElevation id="arc-save" disabled={busy || !days} onClick={() => save({ window: win.trim(), days_back: Number(days) })}>{t("save")}</Button>
      {errors > 0 && <Button variant="outlined" id="arc-retry" disabled={busy} onClick={retry}>{t("arc_retry", { n: errors })}</Button>}
    </Stack>
    {d.rows.length > 5 && <Box sx={{ mb: 1 }}>{l.search}</Box>}
    <XTable id="arc-table">
      <thead><tr><XTh w={60}>{t("arc_col_on")}</XTh><XTh><SortLabel s={l.s} k="district">{t("district")}</SortLabel></XTh><XTh>{t("arc_col_days")}</XTh>
        <XTh num><SortLabel s={l.s} k="ok">{t("arc_col_ok")}</SortLabel></XTh><XTh num><SortLabel s={l.s} k="empty">{t("arc_col_empty")}</SortLabel></XTh>
        <XTh num><SortLabel s={l.s} k="error">{t("arc_col_error")}</SortLabel></XTh><XTh num><SortLabel s={l.s} k="bytes">{t("arc_col_size")}</SortLabel></XTh>
        <XTh><SortLabel s={l.s} k="oldest">{t("arc_col_oldest")}</SortLabel></XTh><XTh><SortLabel s={l.s} k="imei">{t("arc_col_units")}</SortLabel></XTh></tr></thead>
      <tbody>
        {l.rows.map((r) => <tr key={r.source_id} data-arc={r.district_id}>
          <XTd><Checkbox size="small" checked={r.on} disabled={busy} onChange={(e) => toggle(r.district_id, e.target.checked)} inputProps={{ "aria-label": r.district ?? "" }} /></XTd>
          <XTd>{r.district ?? "—"}</XTd><XTd>{r.from && r.to ? `${dmy(r.from)} – ${dmy(r.to)}` : "—"}</XTd><XTd num>{r.ok}</XTd><XTd num>{r.empty}</XTd>
          <XTd num title={r.last_error ?? undefined} sx={r.error ? { color: "error.main", fontWeight: 700 } : undefined}>{r.error}</XTd><XTd num>{size(r.bytes)}</XTd>
          <XTd>{r.oldest ? dmy(r.oldest) : r.depth_known ? t("arc_no_history") : "—"}</XTd>
          <XTd title={r.ref ? Object.entries(r.ref.hw).map(([k, n]) => `${k}: ${n}`).join(", ") || undefined : undefined}>
            {r.ref ? t("arc_units", { n: r.ref.units, i: r.ref.imei, s: r.ref.sim }) : "—"}</XTd></tr>)}
        {d.rows.length > 1 && <tr className="xt-total"><XTd /><XTd>{t("st3_total")}</XTd><XTd /><XTd num>{sum("ok")}</XTd><XTd num>{sum("empty")}</XTd><XTd num>{errors}</XTd><XTd num>{size(sum("bytes"))}</XTd><XTd /><XTd /></tr>}
      </tbody>
    </XTable>
    {l.pager}
    {!d.rows.length && <Typography color="text.secondary" sx={{ mt: 1 }}>{t("arc_empty")}</Typography>}
    <Button size="small" id="arc-zones" sx={{ mt: 1 }} onClick={() => (zones ? setZones(null) : dispatchApi.archiveZoneChanges().then(setZones).catch(fail))}>{t(zones ? "arc_zones_hide" : "arc_zones")}</Button>
    {zones && (zones.length ? <Box sx={{ mt: 1 }}>{z.search}<Box sx={{ mt: 1 }} /><XTable id="arc-zone-table">
      <thead><tr><XTh w={150}><SortLabel s={z.s} k="at">{t("arc_z_at")}</SortLabel></XTh><XTh><SortLabel s={z.s} k="name">{t("arc_z_name")}</SortLabel></XTh>
        <XTh><SortLabel s={z.s} k="district">{t("district")}</SortLabel></XTh><XTh><SortLabel s={z.s} k="action">{t("arc_z_action")}</SortLabel></XTh></tr></thead>
      <tbody>{z.rows.map((r) => <tr key={r.id}><XTd>{at(r.at)}</XTd><XTd>{r.name ?? "—"}</XTd><XTd>{r.district ?? "—"}</XTd>
        <XTd><Chip size="small" variant="outlined" color={r.action === "gone" ? "error" : r.action === "new" ? "success" : "warning"} label={t(`arc_z_${r.action}` as MessageKey)} /></XTd></tr>)}</tbody>
    </XTable>{z.pager}</Box> : <Typography color="text.secondary">{t("arc_zones_empty")}</Typography>)}
  </Paper>;
}
