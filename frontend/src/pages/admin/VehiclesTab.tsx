import { useState } from "react";
import { Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, Tab, Tabs, TextField } from "@mui/material";
import { adminApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useCan } from "@/hooks/useCan";
import { useAppSelector } from "@/store";
import { Firms } from "@/components/gps/Firms";
import { MyVehicles } from "@/components/gps/MyVehicles";
import { useI18n } from "@/i18n/I18nContext";
import { confirmDialog, toast } from "@/lib/alerts";
import type { AdminVehicle } from "@/types";
import type { RefData } from "./AdminHome";

type Form = { id?: number; plate: string; model: string; district_id: number | "" };

/** Admin / manager «Mashinalar»: «Mening mashinalarim» ko'rinishi (SmartGPS «Мониторинг» ro'yxatidan) + qo'lda tahrir — zaxira. */
export function VehiclesTab({ districts }: RefData) {
  const { t, tErr } = useI18n();
  const can = useCan();
  const role = useAppSelector((s) => s.auth.user?.role);
  const canCreate = can("vehicles.create"), canEdit = can("vehicles.edit"), canDeactivate = can("vehicles.deactivate");
  const [view, setView] = useState<"list" | "firms">("list");
  const [reload, setReload] = useState(0);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); toast(t("saved")); setReload((x) => x + 1); return true; }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); return false; }
    finally { setBusy(false); }
  };
  const save = async () => {
    if (!form || form.district_id === "") return;
    const body = { plate: form.plate, model: form.model || null, district_id: form.district_id as number };
    if (await run(() => form.id ? adminApi.updateVehicle(form.id, body) : adminApi.createVehicle(body))) setForm(null);
  };
  const toggle = async (v: AdminVehicle) => {
    if (v.is_active && !(await confirmDialog(t("confirm_deactivate"), t("deactivate"), t("cancel"), v.plate))) return;
    await run(() => adminApi.updateVehicle(v.id, { is_active: !v.is_active }));
  };

  return (
    <>
      {role === "admin" && <Tabs value={view} onChange={(_, v) => setView(v)} sx={{ mb: 1.5 }}>
        <Tab id="v-tab-list" value="list" label={t("mv_nav_all")} /><Tab id="v-tab-firms" value="firms" label={t("fm_title")} /></Tabs>}
      {view === "firms" && role === "admin" ? <Firms /> : <MyVehicles reload={reload} canNoGps={role === "admin"}
        toolbar={canCreate && <Button variant="outlined" id="v-new" onClick={() => setForm({ plate: "", model: "", district_id: "" })}>{t("mv_manual_add")}</Button>}
        actions={canEdit || canDeactivate ? (v) => <>
          {canEdit && <Button size="small" onClick={() => setForm({ id: v.id, plate: v.plate, model: v.model ?? "", district_id: v.district_id })}>{t("edit")}</Button>}
          {canDeactivate && <Button size="small" color={v.is_active ? "error" : "success"} disabled={busy} onClick={() => toggle(v)}>{t(v.is_active ? "deactivate" : "activate")}</Button>}
        </> : undefined} />}

      <Dialog open={!!form} onClose={() => setForm(null)} fullWidth maxWidth="xs">
        <DialogTitle>{form?.id ? t("edit") : t("new_vehicle")}</DialogTitle>
        {form && <DialogContent>
          <Stack spacing={2} sx={{ pt: 1 }}>
            <TextField id="v-plate" label={t("plate")} value={form.plate} placeholder="60 A123BC" onChange={(e) => setForm({ ...form, plate: e.target.value })} />
            <TextField id="v-model" label={t("model")} value={form.model} placeholder="ISUZU NQR" onChange={(e) => setForm({ ...form, model: e.target.value })} />
            <TextField id="v-district" select label={t("district")} value={form.district_id} onChange={(e) => setForm({ ...form, district_id: Number(e.target.value) })}>
              {districts.filter((d) => d.is_active || d.id === form.district_id).map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
            </TextField>
          </Stack>
        </DialogContent>}
        <DialogActions>
          <Button onClick={() => setForm(null)}>{t("cancel")}</Button>
          <Button variant="contained" onClick={save} disabled={busy || !form || form.plate.trim().length < 4 || form.district_id === ""}>{t("save")}</Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
