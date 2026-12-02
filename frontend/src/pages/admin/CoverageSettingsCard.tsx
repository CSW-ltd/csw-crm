import { useEffect, useState } from "react";
import { Button, Paper, Stack, TextField, Typography } from "@mui/material";
import { dispatchApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CoverageSettings } from "@/types";

type Form = Omit<CoverageSettings, "checkpoints"> & { checkpoints: string };
/** Windows agentidagi qiymatlar (backend cov_settings.DEFAULTS bilan bir xil). */
const DEFAULTS: CoverageSettings = { vmax: 15, checkpoints: ["09:00", "10:00", "12:00", "15:00", "18:00"], workday: "07:00-18:00",
  gap_s: 600, obj_vmax: 5, obj_min_s: 60, final_at: "10:05", tex_min_km: 1, tex_hours: "06:05-18:05" };

/** Qamrov sozlamalari (GPS PR-E): standart qiymatlar — Windows agentidagidek. O'zgarish keyingi 5 daqiqalik hisobdan amal qiladi. */
export function CoverageSettingsCard() {
  const { t, tErr } = useI18n();
  const [f, setF] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const fill = (s: CoverageSettings) => setF({ ...s, checkpoints: s.checkpoints.join(", ") });
  useEffect(() => { dispatchApi.coverageSettings().then(fill).catch(fail); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);
  if (!f) return null;
  const save = async () => {
    setBusy(true);
    try {
      fill(await dispatchApi.saveCoverageSettings({ ...f, vmax: Number(f.vmax), gap_s: Number(f.gap_s), obj_vmax: Number(f.obj_vmax),
        obj_min_s: Number(f.obj_min_s), tex_min_km: Number(f.tex_min_km), checkpoints: f.checkpoints.split(",").map((x) => x.trim()).filter(Boolean) }));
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
        {field("obj_vmax", t("covs_obj_vmax"), t("covs_h_kmh_min", { d: d.obj_vmax }), 190)}
        {field("obj_min_s", t("covs_obj_min"), t("covs_h_s", { d: d.obj_min_s }), 170)}
        {field("final_at", t("covs_final"), t("covs_h_std", { d: d.final_at }), 190, false)}
        {field("tex_min_km", t("covs_tex_min_km"), t("covs_h_km", { d: d.tex_min_km }), 190)}
        {field("tex_hours", t("covs_tex_hours"), t("covs_h_std", { d: d.tex_hours }), 190, false)}
      </Stack>
      <Stack direction="row" spacing={1} sx={{ mt: 1.5 }}>
        <Button variant="contained" disableElevation onClick={save} disabled={busy} id="cov-save">{t("save")}</Button>
        <Button onClick={() => fill(DEFAULTS)} disabled={busy} id="cov-defaults">{t("covs_defaults")}</Button>
      </Stack>
    </Paper>
  );
}
