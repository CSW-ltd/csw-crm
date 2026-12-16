import { useEffect, useState } from "react";
import { Button, FormControlLabel, Paper, Stack, Switch, TextField, Typography } from "@mui/material";
import { dispatchApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CoverageSettings } from "@/types";

type Form = Omit<CoverageSettings, "checkpoints" | "special_prefixes"> & { checkpoints: string; special_prefixes: string };
/** Windows agentidagi qiymatlar (backend cov_settings.DEFAULTS bilan bir xil). */
const DEFAULTS: CoverageSettings = { vmax: 15, checkpoints: ["09:00", "10:00", "12:00", "15:00", "18:00"], workday: "07:00-18:00",
  gap_s: 600, visit_min_s: 120, visit_day: "05:00", final_at: "10:05", tex_min_km: 1, tex_hours: "06:05-18:05",
  alert_out_min: 60, alert_nogps_min: 30, alert_entry: "09:00", alert_same: true, year_from: "2027-01",
  special_prefixes: ["НАРЯ", "ТУНГИ", "ЮРИДИК", "ЗАХИРА", "РЕМОНТ", "ТАМИР", "ШАРТНОМА", "ХИЗМАТ"] };

/** Qamrov sozlamalari (GPS PR-E): standart qiymatlar — Windows agentidagidek. O'zgarish keyingi 5 daqiqalik hisobdan amal qiladi. */
export function CoverageSettingsCard() {
  const { t, tErr } = useI18n();
  const [f, setF] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const fill = (s: CoverageSettings) => setF({ ...s, checkpoints: s.checkpoints.join(", "),
    special_prefixes: (s.special_prefixes ?? DEFAULTS.special_prefixes ?? []).join(", ") });
  useEffect(() => { dispatchApi.coverageSettings().then(fill).catch(fail); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);
  if (!f) return null;
  const save = async () => {
    setBusy(true);
    try {
      fill(await dispatchApi.saveCoverageSettings({ ...f, vmax: Number(f.vmax), gap_s: Number(f.gap_s),
        visit_min_s: Number(f.visit_min_s), tex_min_km: Number(f.tex_min_km), alert_out_min: Number(f.alert_out_min),
        alert_nogps_min: Number(f.alert_nogps_min), checkpoints: f.checkpoints.split(",").map((x) => x.trim()).filter(Boolean),
        special_prefixes: f.special_prefixes.split(",").map((x) => x.trim()).filter(Boolean) }));
      toast(t("saved"));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  // Maydon nomi to'liq sig'adi; birligi va standart qiymati ostida izohda
  const field = (k: keyof Form, label: string, hint: string, w: number, number = true) => <TextField size="small" label={label}
    type={number ? "number" : "text"} value={f[k]} sx={{ width: w }} helperText={hint} id={`cov-${k}`}
    onChange={(e) => setF({ ...f, [k]: e.target.value } as Form)} />;
  const d = DEFAULTS;
  return (
    <Paper variant="outlined" sx={{ p: 2 }} data-cov-settings>
      <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{t("covs_title")}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("covs_hint")}</Typography>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="flex-start">
        {field("vmax", t("covs_vmax"), t("covs_h_kmh", { d: d.vmax }), 190)}
        {field("checkpoints", t("covs_checkpoints"), t("covs_h_std", { d: d.checkpoints.join(", ") }), 320, false)}
        {field("workday", t("covs_workday"), t("covs_h_std", { d: d.workday }), 170, false)}
        {field("gap_s", t("covs_gap"), t("covs_h_s", { d: d.gap_s }), 170)}
        {field("visit_min_s", t("covs_visit_min"), t("covs_h_s", { d: d.visit_min_s }), 190)}
        {field("visit_day", t("covs_visit_day"), t("covs_h_std", { d: d.visit_day }), 190, false)}
        {field("final_at", t("covs_final"), t("covs_h_std", { d: d.final_at }), 190, false)}
        {field("tex_min_km", t("covs_tex_min_km"), t("covs_h_km", { d: d.tex_min_km }), 190)}
        {field("tex_hours", t("covs_tex_hours"), t("covs_h_std", { d: d.tex_hours }), 190, false)}
        {field("year_from", t("covs_year_from"), t("covs_h_std", { d: d.year_from }), 220, false)}
      </Stack>
      <Typography variant="subtitle2" sx={{ mt: 2, mb: 1 }}>{t("covs_alerts_title")}</Typography>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="flex-start" data-cov-alerts>
        {field("alert_out_min", t("covs_alert_out"), t("covs_h_min", { d: d.alert_out_min }), 200)}
        {field("alert_nogps_min", t("covs_alert_nogps"), t("covs_h_min", { d: d.alert_nogps_min }), 200)}
        {field("alert_entry", t("covs_alert_entry"), t("covs_h_std", { d: d.alert_entry }), 190, false)}
        <FormControlLabel sx={{ mt: 0.5 }} label={t("covs_alert_same")} control={<Switch id="cov-alert_same" checked={!!f.alert_same}
          onChange={(e) => setF({ ...f, alert_same: e.target.checked })} />} />
      </Stack>
      <Typography variant="subtitle2" sx={{ mt: 2, mb: 1 }}>{t("covs_special_title")}</Typography>
      {field("special_prefixes", t("covs_special"), t("covs_special_hint"), 640, false)}
      <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
        <Button variant="contained" disableElevation onClick={save} disabled={busy} id="cov-save">{t("save")}</Button>
        <Button onClick={() => fill(DEFAULTS)} disabled={busy} id="cov-defaults">{t("covs_defaults")}</Button>
      </Stack>
    </Paper>
  );
}
