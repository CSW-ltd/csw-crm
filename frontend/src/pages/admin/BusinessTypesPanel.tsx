import { useCallback, useEffect, useState } from "react";
import { Box, Button, Checkbox, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Paper, Stack, TextField, Tooltip, Typography } from "@mui/material";
import UpIcon from "@mui/icons-material/ArrowUpward";
import DownIcon from "@mui/icons-material/ArrowDownward";
import EditIcon from "@mui/icons-material/EditOutlined";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import { businessTypesApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { confirmDialog, toast } from "@/lib/alerts";
import type { BusinessType, BusinessTypesData } from "@/types";

/**
 * Admin › Sozlamalar › «Korxona turlari» (qaror 2026-12-12): tushunarli turlar (bozor, dorixona, maktab…) ↔ OKED prefikslari.
 * Statistika › Shartnomalar qamrovi shu turlar va tartib bo'yicha; OKED eng uzun mos prefiks bilan turga tushadi, qolgani — «Boshqalar».
 */
type Form = { id?: number; name_uz: string; name_ru: string; name_en: string; prefixes: string; visible: boolean; is_other?: boolean };
const n = (v: number) => v.toLocaleString("ru-RU");

export function BusinessTypesPanel() {
  const { t, tErr, lang } = useI18n();
  const [data, setData] = useState<BusinessTypesData | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = useCallback((e: unknown) => {
    const err = (e as { response?: { data?: { error?: { details?: { prefix?: string; type?: string } } } } }).response?.data?.error;
    const d = err?.details;
    toast(errorCode(e) === "btype_prefix_dup" && d ? t("err_btype_prefix_dup_x", { prefix: d.prefix ?? "", type: d.type ?? "" })
      : tErr(errorCode(e), errorMessage(e)), "error");
  }, [t, tErr]);
  useEffect(() => { businessTypesApi.list().then(setData).catch(fail); }, [fail]);

  const run = async (fn: () => Promise<BusinessTypesData>, ok = true) => {
    setBusy(true);
    try { setData(await fn()); if (ok) toast(t("saved")); return true; } catch (e) { fail(e); return false; } finally { setBusy(false); }
  };
  const name = (x: BusinessType) => (lang === "ru" ? x.name_ru : lang === "en" ? x.name_en : null) || x.name_uz;
  const move = (i: number, d: -1 | 1) => {
    if (!data) return;
    const ids = data.items.map((x) => x.id);
    [ids[i], ids[i + d]] = [ids[i + d], ids[i]];
    void run(() => businessTypesApi.order(ids), false);
  };
  const save = async () => {
    if (!form) return;
    const body = { name_uz: form.name_uz, name_ru: form.name_ru || null, name_en: form.name_en || null, prefixes: form.prefixes, visible: form.visible };
    if (await run(() => (form.id ? businessTypesApi.update(form.id, body) : businessTypesApi.create(body)))) setForm(null);
  };
  const edit = (x: BusinessType) => setForm({ id: x.id, name_uz: x.name_uz, name_ru: x.name_ru ?? "", name_en: x.name_en ?? "",
    prefixes: x.prefixes_text, visible: x.visible, is_other: x.is_other });
  const remove = async (x: BusinessType) => {
    if (await confirmDialog(t("bt_delete_q", { name: x.name_uz }), t("delete"), t("cancel"), t("bt_delete_hint"))) void run(() => businessTypesApi.remove(x.id));
  };
  const reset = async () => {
    if (await confirmDialog(t("bt_reset_q"), t("bt_reset"), t("cancel"), t("bt_reset_hint"))) void run(() => businessTypesApi.reset());
  };

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="business-types">
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.5 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{t("bt_title")}</Typography>
        <Button onClick={reset} disabled={busy} id="bt-reset">{t("bt_reset")}</Button>
        <Button variant="contained" disableElevation disabled={busy} id="bt-add"
          onClick={() => setForm({ name_uz: "", name_ru: "", name_en: "", prefixes: "", visible: true })}>{t("bt_add")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("bt_hint")}</Typography>
      {data && <XTable id="bt-table">
        <thead><tr><XTh w={72}>{t("bt_order")}</XTh><XTh>{t("bt_name")}</XTh><XTh>{t("bt_prefixes")}</XTh><XTh num>{t("bt_count")}</XTh>
          <XTh center>{t("bt_visible")}</XTh><XTh w={80} /></tr></thead>
        <tbody>
          {data.items.map((x, i) => <tr key={x.id} data-btype={x.name_uz}>
            <XTd><IconButton size="small" disabled={busy || i === 0} onClick={() => move(i, -1)} aria-label="up"><UpIcon fontSize="small" /></IconButton>
              <IconButton size="small" disabled={busy || i === data.items.length - 1} onClick={() => move(i, 1)} aria-label="down"><DownIcon fontSize="small" /></IconButton></XTd>
            <XTd><Box sx={{ fontWeight: 600 }}>{name(x)}</Box>
              {lang !== "uz" && <Box sx={{ fontSize: 11, color: "text.secondary" }}>{x.name_uz}</Box>}</XTd>
            <XTd>{x.is_other ? <Box component="i" sx={{ color: "text.secondary" }}>{t("bt_other_hint")}</Box>
              : <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}>{x.prefixes_text.split(", ").map((p) =>
                <Box key={p} component="code" sx={{ fontFamily: "monospace", fontSize: 12, bgcolor: "action.hover", px: 0.5, borderRadius: 0.5 }}>{p}</Box>)}</Box>}</XTd>
            <XTd num>{n(x.count ?? 0)}</XTd>
            <XTd center><Checkbox size="small" checked={x.visible} disabled={busy}
              onChange={(e) => void run(() => businessTypesApi.update(x.id, { name_uz: x.name_uz, name_ru: x.name_ru, name_en: x.name_en,
                prefixes: x.is_other ? undefined : x.prefixes_text, visible: e.target.checked }), false)} /></XTd>
            <XTd><Stack direction="row">
              <Tooltip title={t("edit")}><IconButton size="small" onClick={() => edit(x)} disabled={busy}><EditIcon fontSize="small" /></IconButton></Tooltip>
              {!x.is_other && <Tooltip title={t("delete")}><IconButton size="small" onClick={() => remove(x)} disabled={busy}><DeleteIcon fontSize="small" /></IconButton></Tooltip>}
            </Stack></XTd>
          </tr>)}
          <tr className="xt-total"><XTd /><XTd cs={2}>{t("bt_no_oked")}</XTd><XTd num>{n(data.no_oked)}</XTd><XTd cs={2} /></tr>
        </tbody>
      </XTable>}

      <Dialog open={!!form} onClose={() => setForm(null)} maxWidth="sm" fullWidth>
        <DialogTitle>{form?.id ? t("bt_edit") : t("bt_add")}</DialogTitle>
        {form && <DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
          <TextField label={t("bt_name_uz")} value={form.name_uz} onChange={(e) => setForm({ ...form, name_uz: e.target.value })} required autoFocus name="name_uz" />
          <TextField label={t("bt_name_ru")} value={form.name_ru} onChange={(e) => setForm({ ...form, name_ru: e.target.value })} name="name_ru" />
          <TextField label={t("bt_name_en")} value={form.name_en} onChange={(e) => setForm({ ...form, name_en: e.target.value })} name="name_en" />
          {!form.is_other && <TextField label={t("bt_prefixes")} value={form.prefixes} onChange={(e) => setForm({ ...form, prefixes: e.target.value })}
            helperText={t("bt_prefixes_help")} required name="prefixes" />}
        </Stack></DialogContent>}
        <DialogActions>
          <Button onClick={() => setForm(null)}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation onClick={save} disabled={busy || !form?.name_uz.trim() || (!form?.is_other && !form?.prefixes.trim())}
            id="bt-save">{t("save")}</Button>
        </DialogActions>
      </Dialog>
    </Paper>
  );
}
