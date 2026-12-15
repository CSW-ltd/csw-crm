/** R2a: rol rahbari «Boshqaruv» — «Xodimlar» (o'z roli, barcha tumanlar: yaratish darhol faol, tahrir, bloklash, parol,
 * huquqlar faqat rol shabloni ichida) va «O'zgarishlar jurnali». gps / legal / operator / accountant portallarida bir xil. */
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Paper, Radio, RadioGroup, Stack,
  Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/PersonAdd";
import { headApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pager, usePageSize } from "@/components/Pager";
import { SearchBox, useList, SortLabel, sortQuery, useSort } from "@/components/ListTools";
import { useI18n } from "@/i18n/I18nContext";
import { MESSAGES, type MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { useAppSelector } from "@/store";
import type { AdminUser, HeadCleanup, HeadFunction, HeadJournal } from "@/types";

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
  const [form, setForm] = useState<Form | null>(null);
  const [pwd, setPwd] = useState<{ u: AdminUser; p: string } | null>(null);
  const [acc, setAcc] = useState<{ u: AdminUser; tpl: string[]; on: string[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => headApi.staff().then(setRows).catch(fail), [fail]);
  useEffect(() => { load(); headApi.districts().then(setDistricts).catch(fail); }, [load, fail]);
  const dName = (id: number) => districts.find((d) => d.id === id)?.name ?? `#${id}`;
  const dNames = (u: AdminUser) => u.district_ids.map(dName).join(", ");
  const pg = useList(rows, { cols: { name: (u) => u.full_name, login: (u) => u.username, districts: dNames,
    state: (u) => (u.approval_status === "pending" ? 0 : u.is_active ? 1 : 2) }, text: (u) => [u.full_name, u.username, u.phone, dNames(u)], searchId: "head-search" });
  const { shown, s: srt } = pg;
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
        {pg.search}
        <Button variant="contained" disableElevation startIcon={<AddIcon />} onClick={() => setForm(EMPTY)} id="head-new">{t("hd_new")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("hd_staff_hint")}</Typography>
      {!rows ? <Typography color="text.secondary">…</Typography> : !shown.length ? <Alert severity="info">{t("hd_empty")}</Alert> :
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover", whiteSpace: "nowrap" } }}>
            <TableHead><TableRow>
              <TableCell><SortLabel s={srt} k="name">{t("hd_col_name")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="login">{t("hd_col_login")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="districts">{t("hd_col_districts")}</SortLabel></TableCell>
              <TableCell><SortLabel s={srt} k="state">{t("hd_col_state")}</SortLabel></TableCell><TableCell align="right" />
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
  const size = usePageSize();
  const srt = useSort();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => { const h = window.setTimeout(() => setQuery(q.trim()), 300); return () => window.clearTimeout(h); }, [q]);
  useEffect(() => setPage(0), [srt.sort, query]);
  const [data, setData] = useState<HeadJournal | null>(null);
  useEffect(() => { headApi.journal({ page, limit: size, q: query || undefined, ...sortQuery(srt.sort) }).then(setData).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error")); }, [page, size, query, srt.sort, tErr]);
  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="head-journal">
      <Typography variant="h6" sx={{ mb: 0.5 }}>{t("hd_journal")}</Typography>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("hd_journal_hint")}</Typography>
      <SearchBox id="head-journal-search" value={q} onChange={setQ} sx={{ mb: 1 }} />
      {!data ? <Typography color="text.secondary">…</Typography> : !data.items.length ? <Alert severity="info">{t("hd_journal_empty")}</Alert> : <>
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
            <TableHead><TableRow><TableCell sx={{ width: 170 }}><SortLabel s={srt} k="at">{t("date")}</SortLabel></TableCell><TableCell sx={{ width: 200 }}><SortLabel s={srt} k="who">{t("hd_who")}</SortLabel></TableCell>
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

/** R2b: «Funksiyalar» — bo'lim / amalni butun rolda yoki tanlangan tumanlarda yopish (izoh majburiy). */
export function HeadFunctions() {
  const { t, tErr } = useI18n();
  const role = useAppSelector((s) => s.auth.user?.role) ?? "";
  const [rows, setRows] = useState<HeadFunction[] | null>(null);
  const [districts, setDistricts] = useState<{ id: number; name: string }[]>([]);
  const [staff, setStaff] = useState<AdminUser[]>([]);
  const [dlg, setDlg] = useState<{ f: HeadFunction; mode: "close" | "open"; all: boolean; ids: number[]; reason: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => {
    headApi.functions().then(setRows).catch(fail);
    headApi.districts().then(setDistricts).catch(fail);
    headApi.staff().then(setStaff).catch(() => undefined);
  }, [fail]);
  const dName = (id: number) => districts.find((d) => d.id === id)?.name ?? `#${id}`;
  const fnName = (k: string) => t(`fn_${k}` as MessageKey);
  const n = { open: 0, part: 0, closed: 0 };
  (rows ?? []).forEach((f) => { if (f.all) n.closed++; else if (f.district_ids.length) n.part++; else n.open++; });
  const impact = dlg?.mode === "close"
    ? staff.filter((u) => u.is_active && (dlg.all || u.district_ids.some((d) => dlg.ids.includes(d)))).length : 0;
  const submit = async () => {
    if (!dlg) return;
    setBusy(true);
    try {
      setRows(dlg.mode === "open" ? await headApi.openFn(dlg.f.key, dlg.reason.trim())
        : await headApi.closeFn(dlg.f.key, dlg.all ? [] : dlg.ids, dlg.reason.trim()));
      toast(t("saved"), "success");
      setDlg(null);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  let lastGroup = "";
  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="head-functions">
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6" sx={{ flex: 1 }}>{t("fn_title", { role: t(`r_${role}` as MessageKey) })}</Typography>
        <Chip size="small" color="success" variant="outlined" label={t("fn_n_open", { n: n.open })} />
        <Chip size="small" color="warning" variant="outlined" label={t("fn_n_part", { n: n.part })} />
        <Chip size="small" color="error" variant="outlined" label={t("fn_n_closed", { n: n.closed })} />
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("fn_hint")}</Typography>
      {!rows ? <Typography color="text.secondary">…</Typography> :
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
            <TableHead><TableRow><TableCell>{t("fn_col_fn")}</TableCell><TableCell sx={{ width: 220 }}>{t("hd_col_state")}</TableCell>
              <TableCell>{t("fn_col_reason")}</TableCell><TableCell align="right" /></TableRow></TableHead>
            <TableBody>{rows.flatMap((f) => {
              const out = [];
              if (f.group !== lastGroup) {
                lastGroup = f.group;
                out.push(<TableRow key={`g-${f.group}`}><TableCell colSpan={4} sx={{ bgcolor: "action.hover", fontSize: 12, fontWeight: 800,
                  textTransform: "uppercase", color: "text.secondary" }}>{t(f.group as MessageKey)}</TableCell></TableRow>);
              }
              const closed = f.all || f.district_ids.length > 0;
              out.push(<TableRow key={f.key} data-fn={f.key}>
                <TableCell sx={{ pl: f.parent ? 4 : 2 }}>{f.parent ? "↳ " : ""}<b>{fnName(f.key)}</b>
                  <Typography component="span" variant="caption" color="text.secondary" sx={{ ml: 1 }}>{t(f.kind === "section" ? "fn_section" : "fn_action")}</Typography></TableCell>
                <TableCell>{f.all ? <Chip size="small" color="error" label={t("fn_closed_all")} />
                  : f.district_ids.length ? <Chip size="small" color="warning" label={t("fn_closed_n", { n: f.district_ids.length })}
                    title={f.district_ids.map(dName).join(", ")} />
                  : <Chip size="small" color="success" variant="outlined" label={t("fn_open")} />}</TableCell>
                <TableCell sx={{ fontSize: 13 }}>{closed ? <>{!f.all && <b>{f.district_ids.map(dName).join(", ")} — </b>}{f.reason}
                  <Typography variant="caption" display="block" color="text.secondary">{f.by}{f.at ? ` · ${dt(f.at)}` : ""}</Typography></> : "—"}</TableCell>
                <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
                  {closed && <Button size="small" onClick={() => setDlg({ f, mode: "close", all: f.all, ids: f.district_ids, reason: "" })}>{t("fn_change")}</Button>}
                  {closed ? <Button size="small" color="success" data-fn-open={f.key} onClick={() => setDlg({ f, mode: "open", all: true, ids: [], reason: "" })}>{t("fn_do_open")}</Button>
                    : <Button size="small" color="error" data-fn-close={f.key} onClick={() => setDlg({ f, mode: "close", all: true, ids: [], reason: "" })}>{t("fn_do_close")}</Button>}
                </TableCell>
              </TableRow>);
              return out;
            })}</TableBody>
          </Table>
        </TableContainer>}

      {dlg && <Dialog open onClose={() => !busy && setDlg(null)} fullWidth maxWidth="sm" id="fn-dialog">
        <DialogTitle>{t(dlg.mode === "open" ? "fn_open_title" : "fn_close_title", { name: fnName(dlg.f.key) })}</DialogTitle>
        <DialogContent dividers><Stack spacing={1.5}>
          {dlg.mode === "close" && <>
            {dlg.f.kind === "section" && <Typography variant="body2" color="text.secondary">{t("fn_section_note")}</Typography>}
            <RadioGroup value={dlg.all ? "all" : "some"} onChange={(e) => setDlg({ ...dlg, all: e.target.value === "all" })}>
              <FormControlLabel value="all" control={<Radio size="small" />} label={t("fn_scope_all")} />
              <FormControlLabel value="some" control={<Radio size="small" />} label={t("fn_scope_some")} />
            </RadioGroup>
            {!dlg.all && <TextField select size="small" label={t("hd_col_districts")} required
              SelectProps={{ multiple: true, renderValue: (v) => (v as number[]).map(dName).join(", ") }} value={dlg.ids}
              onChange={(e) => setDlg({ ...dlg, ids: e.target.value as unknown as number[] })}>
              {districts.map((d) => <MenuItem key={d.id} value={d.id}><Checkbox size="small" checked={dlg.ids.includes(d.id)} sx={{ p: 0.25, mr: 1 }} />{d.name}</MenuItem>)}
            </TextField>}
          </>}
          <TextField size="small" multiline minRows={2} label={t("fn_reason")} value={dlg.reason} required id="fn-reason"
            helperText={t("fn_reason_hint")} onChange={(e) => setDlg({ ...dlg, reason: e.target.value })} />
          {dlg.mode === "close" && <Alert severity="warning">{t("fn_impact", { n: impact })}</Alert>}
        </Stack></DialogContent>
        <DialogActions><Button onClick={() => setDlg(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation color={dlg.mode === "open" ? "success" : "error"} onClick={submit} id="fn-submit"
            disabled={busy || dlg.reason.trim().length < 10 || (dlg.mode === "close" && !dlg.all && !dlg.ids.length)}>
            {t(dlg.mode === "open" ? "fn_do_open" : "fn_do_close")}</Button></DialogActions>
      </Dialog>}
    </Paper>
  );
}

/** T: yuridik bo'lim rahbari — «Tozalash»: tanlangan tumanlarda Excel'dan kiritilgan tasdiqlanmagan shartnomalar va shu import
 * yaratgan korxonalar bazadan o'chiriladi (STIR bo'shaydi, qayta import). Avval sinov; izoh va tuman nomi bilan tasdiq. Admin xabardor. */
export function HeadCleanupView() {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [districts, setDistricts] = useState<{ id: number; name: string }[]>([]);
  const [sel, setSel] = useState<number[]>([]);
  const [res, setRes] = useState<HeadCleanup | null>(null);
  const [reason, setReason] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { headApi.districts().then(setDistricts).catch(fail); }, [fail]);
  const want = districts.filter((d) => sel.includes(d.id)).sort((a, b) => a.id - b.id).map((d) => d.name).join(", ");
  const run = async (dry: boolean) => {
    setBusy(true);
    try {
      const r = await headApi.cleanup({ district_ids: sel, dry_run: dry, ...(dry ? {} : { reason: reason.trim(), confirm: confirm.trim() }) });
      setRes(r);
      if (!dry) { toast(t("hc_done", { n: r.contracts, c: r.customers }), "success"); setReason(""); setConfirm(""); setRes(null); }
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const n = (v: number) => v.toLocaleString("ru-RU");
  return (
    <Paper variant="outlined" sx={{ p: 2 }} id="head-cleanup">
      <Typography variant="h6" sx={{ mb: 0.5 }}>{t("hc_title")}</Typography>
      <Alert severity="warning" sx={{ mb: 1.5 }}>{t("hc_hint")}</Alert>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1} alignItems={{ sm: "center" }}>
        <TextField select size="small" label={t("district")} sx={{ minWidth: 320 }} id="hc-districts"
          SelectProps={{ multiple: true, renderValue: () => want || "—" }} value={sel}
          onChange={(e) => { setSel((e.target.value as unknown as number[]).map(Number)); setRes(null); }}>
          {districts.map((d) => <MenuItem key={d.id} value={d.id}><Checkbox size="small" checked={sel.includes(d.id)} />{d.name}</MenuItem>)}
        </TextField>
        <Button variant="contained" disableElevation disabled={!sel.length || busy} onClick={() => run(true)} id="hc-dry">{t("ex_dry")}</Button>
      </Stack>
      {res && <Box sx={{ mt: 2 }}>
        <Typography sx={{ fontWeight: 700 }} data-hc-summary>{t("hc_summary", { n: n(res.contracts), c: n(res.customers) })}</Typography>
        {res.by_district.map((d) => <Typography key={d.district_id} variant="body2">• {d.name}: {n(d.contracts)}</Typography>)}
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          {t("hc_kept", { a: n(res.kept.approved), o: n(res.kept.other_source), p: n(res.kept.in_process), l: n(res.kept.linked), c: n(res.kept_customers) })}</Typography>
        {res.contracts > 0 && <Stack spacing={1} sx={{ mt: 2, maxWidth: 560 }}>
          <TextField size="small" label={t("fx_reason")} value={reason} onChange={(e) => setReason(e.target.value)} helperText={t("fx_reason_hint")} id="hc-reason" />
          <TextField size="small" label={t("hc_confirm", { name: want })} value={confirm} onChange={(e) => setConfirm(e.target.value)} id="hc-confirm" />
          <Box><Button variant="contained" color="error" disableElevation id="hc-run"
            disabled={busy || reason.trim().length < 10 || confirm.trim().toLowerCase() !== want.toLowerCase()}
            onClick={() => run(false)}>{t("hc_run", { n: n(res.contracts) })}</Button></Box>
        </Stack>}
      </Box>}
    </Paper>
  );
}
