/** R2a: rol rahbari «Boshqaruv» — «Xodimlar» (o'z roli, barcha tumanlar: yaratish darhol faol, tahrir, bloklash, parol,
 * huquqlar faqat rol shabloni ichida) va «O'zgarishlar jurnali». gps / legal / operator / accountant portallarida bir xil. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Paper, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/PersonAdd";
import { headApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pager, usePaged } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import { MESSAGES, type MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { useAppSelector } from "@/store";
import type { AdminUser, HeadJournal } from "@/types";

const SINGLE = new Set(["gps"]);  // GPS xodimi — asosiy tuman + qo'shimcha; qolganlari — bir nechta tuman
const dt = (iso: string) => new Date(iso + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit",
  year: "numeric", hour: "2-digit", minute: "2-digit" });

type Form = { id?: number; username: string; full_name: string; phone: string; district_id: number | ""; district_ids: number[]; password: string };
const EMPTY: Form = { username: "", full_name: "", phone: "", district_id: "", district_ids: [], password: "" };

export function HeadStaff() {
  const { t, tErr } = useI18n();
  const role = useAppSelector((s) => s.auth.user?.role) ?? "";
  const single = SINGLE.has(role);
  const [rows, setRows] = useState<AdminUser[] | null>(null);
  const [districts, setDistricts] = useState<{ id: number; name: string }[]>([]);
  const [q, setQ] = useState("");
  const [form, setForm] = useState<Form | null>(null);
  const [pwd, setPwd] = useState<{ u: AdminUser; p: string } | null>(null);
  const [acc, setAcc] = useState<{ u: AdminUser; tpl: string[]; on: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => headApi.staff().then(setRows).catch(fail), [fail]);
  useEffect(() => { load(); headApi.districts().then(setDistricts).catch(fail); }, [load, fail]);
  const dName = (id: number) => districts.find((d) => d.id === id)?.name ?? `#${id}`;
  const shown = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (rows ?? []).filter((u) => !s || [u.full_name, u.username, u.phone].some((v) => (v ?? "").toLowerCase().includes(s)));
  }, [rows, q]);
  const pg = usePaged(shown, q);
  const run = async (f: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    try { await f(); toast(ok, "success"); await load(); return true; } catch (e) { fail(e); return false; } finally { setBusy(false); }
  };
  const save = async () => {
    if (!form) return;
    const extra = form.district_ids.filter((d) => d !== form.district_id);
    const districtsBody = single ? { district_id: form.district_id || null, district_ids: extra } : { district_ids: form.district_ids };
    const ok = await run(() => form.id
      ? headApi.update(form.id, { full_name: form.full_name.trim(), phone: form.phone.trim() || null, ...districtsBody })
      : headApi.create({ username: form.username.trim(), full_name: form.full_name.trim(), phone: form.phone.trim() || null,
        password: form.password, ...districtsBody }), t("saved"));
    if (ok) setForm(null);
  };
  const permLabel = (code: string) => {
    const [m, a] = code.split(".");
    const ak = (`a_${m}_${a}` in MESSAGES ? `a_${m}_${a}` : `a_${a}`) as MessageKey;
    return `${t(`m_${m}` as MessageKey)}: ${a && ak in MESSAGES ? t(ak) : a}`;
  };

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="head-staff">
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{t("hd_staff_title", { role: t(`r_${role}` as MessageKey) })}</Typography>
        <TextField size="small" label={t("hd_search")} value={q} onChange={(e) => setQ(e.target.value)} sx={{ minWidth: 240 }} />
        <Button variant="contained" disableElevation startIcon={<AddIcon />} onClick={() => setForm(EMPTY)} id="head-new">{t("hd_new")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("hd_staff_hint")}</Typography>
      {!rows ? <Typography color="text.secondary">…</Typography> : !shown.length ? <Alert severity="info">{t("hd_empty")}</Alert> :
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover", whiteSpace: "nowrap" } }}>
            <TableHead><TableRow>
              <TableCell>{t("hd_col_name")}</TableCell><TableCell>{t("hd_col_login")}</TableCell><TableCell>{t("hd_col_districts")}</TableCell>
              <TableCell>{t("hd_col_state")}</TableCell><TableCell align="right" />
            </TableRow></TableHead>
            <TableBody>{pg.rows.map((u) => (
              <TableRow key={u.id} data-head-user={u.username} sx={{ opacity: u.is_active ? 1 : 0.6 }}>
                <TableCell sx={{ fontWeight: 600 }}>{u.full_name}<Typography variant="caption" display="block" color="text.secondary">{u.phone ?? ""}</Typography></TableCell>
                <TableCell sx={{ fontFamily: "ui-monospace, monospace" }}>{u.username}</TableCell>
                <TableCell>{u.district_ids.map(dName).join(", ") || "—"}</TableCell>
                <TableCell>{u.approval_status === "pending" ? <Chip size="small" color="warning" label={t("hd_pending")} />
                  : u.is_active ? <Chip size="small" color="success" variant="outlined" label={t("hd_active")} />
                  : <Chip size="small" label={t("hd_blocked")} />}</TableCell>
                <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                  <Button size="small" onClick={() => setForm({ id: u.id, username: u.username, full_name: u.full_name, phone: u.phone ?? "",
                    district_id: u.district_id ?? "", district_ids: u.district_ids, password: "" })}>{t("edit")}</Button>
                  <Button size="small" onClick={() => headApi.access(u.id).then((a) => setAcc({ u, tpl: a.template, on: a.permissions })).catch(fail)}>
                    {t("hd_access")}</Button>
                  <Button size="small" onClick={() => setPwd({ u, p: "" })}>{t("hd_password")}</Button>
                  {u.approval_status !== "pending" && <Button size="small" color={u.is_active ? "error" : "success"} disabled={busy}
                    onClick={() => run(() => headApi.update(u.id, { is_active: !u.is_active }), t(u.is_active ? "hd_blocked_ok" : "hd_unblocked_ok"))}
                    data-head-toggle={u.username}>{t(u.is_active ? "hd_block" : "hd_unblock")}</Button>}
                </TableCell>
              </TableRow>))}</TableBody>
          </Table>
        </TableContainer>}
      {pg.pager}

      {form && <Dialog open onClose={() => !busy && setForm(null)} fullWidth maxWidth="sm" id="head-form">
        <DialogTitle>{form.id ? t("hd_edit_title") : t("hd_new_title", { role: t(`r_${role}` as MessageKey) })}</DialogTitle>
        <DialogContent dividers><Stack spacing={1.5}>
          {!form.id && <TextField size="small" label={t("hd_col_login")} value={form.username} required
            onChange={(e) => setForm({ ...form, username: e.target.value })} />}
          <TextField size="small" label={t("hd_col_name")} value={form.full_name} required onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          <TextField size="small" label={t("phone")} value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          {single && <TextField select size="small" label={t("hd_main_district")} value={form.district_id} required
            onChange={(e) => setForm({ ...form, district_id: Number(e.target.value) })}>
            {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}</TextField>}
          <TextField select size="small" label={t(single ? "hd_extra_districts" : "hd_col_districts")} required={!single}
            SelectProps={{ multiple: true, renderValue: (v) => (v as number[]).map(dName).join(", ") }}
            value={form.district_ids.filter((d) => d !== form.district_id)}
            onChange={(e) => setForm({ ...form, district_ids: (e.target.value as unknown as number[]) })}>
            {districts.filter((d) => d.id !== form.district_id).map((d) => <MenuItem key={d.id} value={d.id}>
              <Checkbox size="small" checked={form.district_ids.includes(d.id)} sx={{ p: 0.25, mr: 1 }} />{d.name}</MenuItem>)}
          </TextField>
          {!form.id && <TextField size="small" type="password" label={t("hd_temp_password")} value={form.password} required
            helperText={t("hd_temp_password_hint")} onChange={(e) => setForm({ ...form, password: e.target.value })} />}
        </Stack></DialogContent>
        <DialogActions><Button onClick={() => setForm(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation onClick={save} id="head-save"
            disabled={busy || form.full_name.trim().length < 2 || (!form.id && (!form.username.trim() || !form.password))}>{t("save")}</Button></DialogActions>
      </Dialog>}

      {pwd && <Dialog open onClose={() => !busy && setPwd(null)} fullWidth maxWidth="xs">
        <DialogTitle>{t("hd_password")} — {pwd.u.full_name}</DialogTitle>
        <DialogContent dividers><TextField fullWidth size="small" type="password" label={t("hd_temp_password")} value={pwd.p}
          helperText={t("hd_temp_password_hint")} onChange={(e) => setPwd({ ...pwd, p: e.target.value })} /></DialogContent>
        <DialogActions><Button onClick={() => setPwd(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation disabled={busy || !pwd.p}
            onClick={async () => { if (await run(() => headApi.resetPassword(pwd.u.id, pwd.p), t("saved"))) setPwd(null); }}>{t("save")}</Button></DialogActions>
      </Dialog>}

      {acc && <Dialog open onClose={() => !busy && setAcc(null)} fullWidth maxWidth="sm" id="head-access">
        <DialogTitle>{t("hd_access")} — {acc.u.full_name}</DialogTitle>
        <DialogContent dividers>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t("hd_access_hint")}</Typography>
          <Stack>{acc.tpl.map((c) => <FormControlLabel key={c} label={permLabel(c)} control={<Checkbox size="small" checked={acc.on.includes(c)}
            onChange={(e) => setAcc({ ...acc, on: e.target.checked ? [...acc.on, c] : acc.on.filter((x) => x !== c) })} />} />)}</Stack>
        </DialogContent>
        <DialogActions><Button onClick={() => setAcc(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation disabled={busy} id="head-access-save"
            onClick={async () => { if (await run(() => headApi.setAccess(acc.u.id, acc.on.filter((c) => acc.tpl.includes(c))), t("saved"))) setAcc(null); }}>
            {t("save")}</Button></DialogActions>
      </Dialog>}
    </Paper>
  );
}

/** Rol bo'yicha o'zgarishlar jurnali — kim, qachon, nima (yangisi yuqorida, 10 tadan). */
export function HeadJournalView() {
  const { t, tErr } = useI18n();
  const [page, setPage] = useState(0);
  const [data, setData] = useState<HeadJournal | null>(null);
  useEffect(() => { headApi.journal(page).then(setData).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error")); }, [page, tErr]);
  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="head-journal">
      <Typography variant="h6" sx={{ mb: 0.5 }}>{t("hd_journal")}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("hd_journal_hint")}</Typography>
      {!data ? <Typography color="text.secondary">…</Typography> : !data.items.length ? <Alert severity="info">{t("hd_journal_empty")}</Alert> : <>
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
            <TableHead><TableRow><TableCell sx={{ width: 170 }}>{t("date")}</TableCell><TableCell sx={{ width: 200 }}>{t("hd_who")}</TableCell>
              <TableCell>{t("hd_what")}</TableCell></TableRow></TableHead>
            <TableBody>{data.items.map((j) => <TableRow key={j.id} data-journal={j.kind}>
              <TableCell sx={{ whiteSpace: "nowrap" }}>{dt(j.at)}</TableCell><TableCell>{j.who}</TableCell><TableCell>{j.text}</TableCell>
            </TableRow>)}</TableBody>
          </Table>
        </TableContainer>
        <Box><Pager total={data.total} page={page} onPage={setPage} /></Box>
      </>}
    </Paper>
  );
}
