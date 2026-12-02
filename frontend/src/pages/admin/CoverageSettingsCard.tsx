import { useEffect, useState } from "react";
import { Button, Paper, Stack, TextField, Typography } from "@mui/material";
import { dispatchApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { CoverageSettings } from "@/types";

type Form = Omit<CoverageSettings, "checkpoints"> & { checkpoints: string };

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
        obj_min_s: Number(f.obj_min_s), checkpoints: f.checkpoints.split(",").map((x) => x.trim()).filter(Boolean) }));
      toast(t("saved"));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const num = (k: keyof Form, label: string, w = 150) => <TextField size="small" type="number" label={label} value={f[k]} sx={{ width: w }}
    onChange={(e) => setF({ ...f, [k]: e.target.value } as Form)} id={`cov-${k}`} />;
  const txt = (k: keyof Form, label: string, w = 150) => <TextField size="small" label={label} value={f[k]} sx={{ width: w }}
    onChange={(e) => setF({ ...f, [k]: e.target.value } as Form)} id={`cov-${k}`} />;
  return (
    <Paper variant="outlined" sx={{ p: 2 }} data-cov-settings>
      <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>{t("covs_title")}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("covs_hint")}</Typography>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center">
        {num("vmax", t("covs_vmax"))}
        {txt("checkpoints", t("covs_checkpoints"), 300)}
        {txt("workday", t("covs_workday"))}
        {num("gap_s", t("covs_gap"))}
        {num("obj_vmax", t("covs_obj_vmax"))}
        {num("obj_min_s", t("covs_obj_min"))}
        {txt("final_at", t("covs_final"), 120)}
        <Button variant="contained" disableElevation onClick={save} disabled={busy}>{t("save")}</Button>
      </Stack>
    </Paper>
  );
}
