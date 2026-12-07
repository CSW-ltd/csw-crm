import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Paper, Stack, Switch, FormControlLabel, Table,
  TableBody, TableCell, TableHead, TableRow, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import { didoxApi, providersApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { formatDateTime } from "@/lib/format";
import type { DidoxAccountItem, DidoxList, ProviderReq } from "@/types";

/** Didox ulanishlari (B2): har ijrochi uchun STIR + parol (shifrlangan, qaytarilmaydi). CRM faqat hujjat holatini o'qiydi. */
const dt = (s?: string | null) => (s ? formatDateTime(new Date(s + "Z")) : "—");
const COLOR = { ok: "success", invalid: "error", down: "warning", pending: "default" } as const;

export function DidoxPanel() {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [data, setData] = useState<DidoxList | null>(null);
  const [providers, setProviders] = useState<ProviderReq[]>([]);
  const [edit, setEdit] = useState<Partial<DidoxAccountItem> | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => didoxApi.list().then(setData).catch(fail), [fail]);
  useEffect(() => { load(); providersApi.list().then(setProviders).catch(() => undefined); }, [load]);
  const poll = async () => {
    setBusy(true);
    try { const r = await didoxApi.poll(); toast(t("dx_polled", { n: r.changed }), "success"); load(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const remove = async (a: DidoxAccountItem) => {
    if (!window.confirm(t("dx_remove_q"))) return;
    try { await didoxApi.remove(a.id); load(); } catch (e) { fail(e); }
  };
  return (
    <Paper variant="outlined" sx={{ p: 3 }} id="didox-panel">
      <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 1 }}>
        <Typography variant="subtitle1" fontWeight={600} sx={{ flex: 1 }}>{t("dx_title")}</Typography>
        <Button onClick={poll} disabled={busy || !data?.items.length || data?.mode === "off"} id="dx-poll">{t("dx_poll")}</Button>
        <Button startIcon={<AddIcon />} onClick={() => setEdit({ is_active: true })} disabled={data?.mode === "off"} id="dx-add">{t("dx_add")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("dx_hint")}</Typography>
      {data?.mode === "mock" && <Alert severity="info" variant="outlined" sx={{ mb: 1.5 }} id="dx-mock">{t("dx_mode_mock")}</Alert>}
      {data?.mode === "off" && <Alert severity="warning" variant="outlined" sx={{ mb: 1.5 }}>{t("dx_mode_off")}</Alert>}
      {data && data.items.length > 0 && <Table size="small">
        <TableHead><TableRow>
          <TableCell>{t("tpl_provider")}</TableCell><TableCell>{t("dx_inn")}</TableCell><TableCell>{t("status")}</TableCell>
          <TableCell>{t("dx_last_ok")}</TableCell><TableCell />
        </TableRow></TableHead>
        <TableBody>{data.items.map((a) => <TableRow key={a.id} data-didox={a.provider_id}>
          <TableCell>{a.provider}{!a.is_active && <Chip size="small" sx={{ ml: 1 }} label="off" />}</TableCell>
          <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>{a.inn}</TableCell>
          <TableCell><Chip size="small" color={COLOR[a.status]} label={t(`dx_st_${a.status}` as MessageKey)} data-st={a.status} />
            {a.last_error && <Typography variant="caption" color="text.secondary" display="block">{a.last_error}</Typography>}</TableCell>
          <TableCell sx={{ whiteSpace: "nowrap" }}>{dt(a.last_ok_at)}</TableCell>
          <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
            <Button size="small" onClick={() => setEdit(a)}>{t("tpl_edit")}</Button>
            <Button size="small" color="error" onClick={() => remove(a)}>{t("delete")}</Button>
          </TableCell>
        </TableRow>)}</TableBody>
      </Table>}
      {edit && <EditDialog a={edit} providers={providers} taken={(data?.items ?? []).map((x) => x.provider_id)}
        onClose={() => setEdit(null)} onSaved={() => { setEdit(null); load(); }} />}
    </Paper>
  );
}

function EditDialog({ a, providers, taken, onClose, onSaved }: { a: Partial<DidoxAccountItem>; providers: ProviderReq[]; taken: number[];
  onClose: () => void; onSaved: () => void }) {
  const { t, tErr } = useI18n();
  const isNew = !a.id;
  const [pid, setPid] = useState(a.provider_id ? String(a.provider_id) : "");
  const [inn, setInn] = useState(a.inn ?? "");
  const [pw, setPw] = useState("");
  const [active, setActive] = useState(a.is_active ?? true);
  const [busy, setBusy] = useState(false);
  const save = async () => {
    setBusy(true);
    try {
      const r = await didoxApi.save({ provider_id: Number(pid), inn: inn.trim(), password: pw || undefined, is_active: active });
      setPw("");
      toast(t(`dx_st_${r.status}` as MessageKey), r.status === "ok" ? "success" : "warning");
      onSaved();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
    <DialogTitle>{t("dx_title")}</DialogTitle>
    <DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
      <TextField select label={t("tpl_provider")} value={pid} disabled={!isNew} onChange={(e) => setPid(e.target.value)} id="dx-provider">
        {providers.filter((p) => !isNew || !taken.includes(p.id)).map((p) => <MenuItem key={p.id} value={String(p.id)}>{p.name}</MenuItem>)}
      </TextField>
      <TextField label={t("dx_inn")} value={inn} onChange={(e) => setInn(e.target.value.replace(/\D/g, ""))} inputProps={{ maxLength: 14 }} id="dx-inn" />
      <TextField label={t("dx_password")} type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} id="dx-password"
        helperText={isNew ? undefined : t("dx_password_keep")} />
      <FormControlLabel control={<Switch checked={active} onChange={(e) => setActive(e.target.checked)} />} label={t("active")} />
    </Stack></DialogContent>
    <DialogActions>
      <Button onClick={onClose}>{t("cancel")}</Button>
      <Button variant="contained" disabled={busy || !pid || inn.length < 9 || (isNew && !pw)} onClick={save} id="dx-save">{t("save")}</Button>
    </DialogActions>
  </Dialog>;
}
