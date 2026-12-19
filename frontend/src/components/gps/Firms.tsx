/** «Firmalar» (4-bosqich, qaror 2026-12-16): texnika balansida turgan MChJ'lar — faqat GPS rol rahbari va admin. Chapda firmalar (qo'shish,
 * tahrirlash), o'ngda mashinalar: belgilab, tanlangan firmaga biriktiriladi. Tanlov sahifalar orasida saqlanadi. */
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Checkbox, Dialog, FormControlLabel, DialogActions, DialogContent, DialogTitle, IconButton, List, ListItemButton, ListItemText, MenuItem, Paper, Stack,
  Switch, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, Tooltip, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import EditIcon from "@mui/icons-material/Edit";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import { firmsApi, gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SearchBox, SortLabel, sortQuery, useSort } from "@/components/ListTools";
import { Pager, usePageSize } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import { confirmDialog, toast } from "@/lib/alerts";
import type { FirmList, FleetList, VehicleFirm } from "@/types";

export function Firms({ district }: { district?: number }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [firms, setFirms] = useState<FirmList | null>(null);
  const [view, setView] = useState<number | "all">(0);  // 0 — firma belgilanmagan
  const [data, setData] = useState<FleetList | null>(null);
  const [region, setRegion] = useState<number | "">("");
  const [dist, setDist] = useState<number | "">(district ?? "");
  const [q, setQ] = useState("");
  const [inactive, setInactive] = useState(false);
  const [account, setAccount] = useState("");  // SmartGPS akkaunti ("-" — bog'lanmagan)  // sukut — faqat faol mashinalar
  const [page, setPage] = useState(0);
  const size = usePageSize();
  const srt = useSort();
  const [marked, setMarked] = useState<Set<number>>(new Set());
  const [target, setTarget] = useState<number | "">("");  // 0 — firmasini olib tashlash
  const [form, setForm] = useState<{ id?: number; name: string; stir: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [bump, setBump] = useState(0);

  useEffect(() => { firmsApi.list().then(setFirms).catch(fail); }, [bump, fail]);
  useEffect(() => { setDist(district ?? ""); setRegion(""); }, [district]);  // yuqoridagi tuman tanlovi
  useEffect(() => {
    let live = true;
    const h = setTimeout(() => gpsApi.vehicles({ firm: view === "all" ? undefined : view, region_id: region || undefined, district_id: dist || undefined,
      q: q.trim() || undefined, active: inactive ? undefined : true, account: account || undefined, page: page + 1, page_size: size, ...sortQuery(srt.sort) }).then((d) => live && setData(d)).catch((e) => live && fail(e)), q ? 300 : 0);
    return () => { live = false; clearTimeout(h); };
  }, [view, region, dist, q, inactive, account, page, size, srt.sort, bump, fail]);
  useEffect(() => { setPage(0); setMarked(new Set()); }, [view, region, dist, q, inactive, account]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); toast(t("saved")); setBump((x) => x + 1); return true; } catch (e) { fail(e); return false; } finally { setBusy(false); }
  };
  const saveFirm = async () => { if (form && await run(() => firmsApi.save({ name: form.name, stir: form.stir }, form.id))) setForm(null); };
  const remove = async (f: VehicleFirm) => {
    if (!(await confirmDialog(t("fm_delete_q"), t("delete"), t("cancel"), f.name))) return;
    if (await run(() => firmsApi.remove(f.id)) && view === f.id) setView(0);
  };
  const assign = async () => {
    if (target === "" || !marked.size) return;
    if (await run(() => firmsApi.assign([...marked], target || null))) { setMarked(new Set()); setPage(0); }
  };
  const ids = (data?.items ?? []).map((v) => v.id);
  const markAll = async () => {  // joriy filtrdagi barcha sahifalar
    try {
      const d = await gpsApi.vehicles({ firm: view === "all" ? undefined : view, region_id: region || undefined, district_id: dist || undefined,
        q: q.trim() || undefined, active: inactive ? undefined : true, account: account || undefined, ids: true, page: 1, page_size: 1 });
      flip(d.ids ?? [], true);
    } catch (e) { fail(e); }
  };
  const accName = (a: string) => (a === "-" ? t("fm_no_account") : a);
  const allOn = ids.length > 0 && ids.every((i) => marked.has(i));
  const flip = (list: number[], on: boolean) => setMarked((s) => { const n = new Set(s); list.forEach((i) => (on ? n.add(i) : n.delete(i))); return n; });
  const districts = (data?.districts ?? []).filter((d) => !region || d.region_id === region);
  // chap ro'yxat sonlari — jadval filtrlari (viloyat, tuman, qidiruv, faol) bilan bir xil
  const fc = data?.firm_counts;
  const cnt = (id: number) => (fc ? fc[String(id)] ?? 0 : undefined);
  const total = fc ? Object.values(fc).reduce((s, n) => s + n, 0) : undefined;

  return <Box id="firms" sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "320px minmax(0, 1fr)" }, alignItems: "start" }}>
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
        <Typography fontWeight={700} sx={{ flex: 1 }}>{t("fm_title")}</Typography>
        <Button size="small" id="fm-new" startIcon={<AddIcon />} onClick={() => setForm({ name: "", stir: "" })}>{t("fm_new")}</Button>
      </Stack>
      <List dense disablePadding>
        <ListItemButton id="fm-all" selected={view === "all"} onClick={() => setView("all")}><ListItemText primary={t("fm_all")} /><b>{total ?? "—"}</b></ListItemButton>
        <ListItemButton id="fm-none" selected={view === 0} onClick={() => setView(0)}>
          <ListItemText primary={t("fm_none")} primaryTypographyProps={{ color: cnt(0) ? "warning.main" : undefined }} /><b>{cnt(0) ?? "—"}</b></ListItemButton>
        {firms?.items.map((f) => <Stack key={f.id} direction="row" alignItems="center">
          <ListItemButton data-firm={f.id} selected={view === f.id} onClick={() => setView(f.id)}>
            <ListItemText primary={f.name} secondary={`${t("stir")}: ${f.stir}`} /><b>{cnt(f.id) ?? "—"}</b></ListItemButton>
          <Tooltip title={t("edit")}><IconButton size="small" aria-label={t("edit")} onClick={() => setForm({ id: f.id, name: f.name, stir: f.stir })}><EditIcon fontSize="small" /></IconButton></Tooltip>
          {f.vehicles === 0 && <Tooltip title={t("delete")}><IconButton size="small" aria-label={t("delete")} disabled={busy} onClick={() => remove(f)}><DeleteIcon fontSize="small" /></IconButton></Tooltip>}
        </Stack>)}
      </List>
      {firms && !firms.items.length && <Alert severity="info" sx={{ mt: 1 }}>{t("fm_empty")}</Alert>}
    </Paper>
    <Paper variant="outlined" sx={{ p: 2, minWidth: 0 }}>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("fm_hint")}</Typography>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
        {(data?.regions.length ?? 0) > 1 && <TextField size="small" select id="fm-region" label={t("region")} value={region} sx={{ minWidth: 180 }}
          onChange={(e) => { setRegion(e.target.value === "" ? "" : Number(e.target.value)); setDist(""); }}>
          <MenuItem value="">{t("all")}</MenuItem>{data!.regions.map((r) => <MenuItem key={r.id} value={r.id}>{r.name}</MenuItem>)}</TextField>}
        <TextField size="small" select id="fm-district" label={t("district")} value={dist} sx={{ minWidth: 180 }} onChange={(e) => setDist(e.target.value === "" ? "" : Number(e.target.value))}>
          <MenuItem value="">{t("all")}</MenuItem>{districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}</TextField>
        <TextField size="small" select id="fm-account" label={t("fm_account")} value={account} sx={{ minWidth: 200 }} onChange={(e) => setAccount(e.target.value)}>
          <MenuItem value="">{t("all")}</MenuItem>
          {account && !data?.accounts?.some((a) => a.name === account) && <MenuItem value={account}>{accName(account)}</MenuItem>}
          {data?.accounts?.map((a) => <MenuItem key={a.name} value={a.name}>{accName(a.name)} ({a.n})</MenuItem>)}</TextField>
        <SearchBox id="fm-q" value={q} onChange={setQ} placeholder={t("mv_search")} />
        <FormControlLabel control={<Switch size="small" id="fm-inactive" checked={inactive} onChange={(e) => setInactive(e.target.checked)} />}
          label={<Typography variant="body2">{t("fm_show_inactive")}</Typography>} />
      </Stack>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center" sx={{ mb: 1.5 }}>
        <Typography variant="body2" fontWeight={700} id="fm-marked">{t("fm_marked", { n: marked.size })}</Typography>
        <Button size="small" id="fm-mark-all" disabled={!data?.total} onClick={markAll}>{t("fm_mark_all", { n: data?.total ?? 0 })}</Button>
        {marked.size > 0 && <Button size="small" id="fm-unmark" color="inherit" onClick={() => setMarked(new Set())}>{t("fm_unmark")}</Button>}
        <TextField size="small" select id="fm-target" label={t("fm_target")} value={target} sx={{ minWidth: 240 }} onChange={(e) => setTarget(e.target.value === "" ? "" : Number(e.target.value))}>
          {firms?.items.map((f) => <MenuItem key={f.id} value={f.id}>{f.name}</MenuItem>)}<MenuItem value={0}>{t("fm_unset")}</MenuItem></TextField>
        <Button variant="contained" disableElevation id="fm-assign" disabled={busy || !marked.size || target === ""} onClick={assign}>{t("fm_assign")}</Button>
      </Stack>
      <TableContainer><Table size="small">
        <TableHead><TableRow>
          <TableCell padding="checkbox"><Checkbox size="small" id="fm-page" checked={allOn} indeterminate={!allOn && ids.some((i) => marked.has(i))} disabled={!ids.length}
            onChange={(e) => flip(ids, e.target.checked)} inputProps={{ "aria-label": t("fm_mark_page") }} /></TableCell>
          <TableCell><SortLabel s={srt} k="plate">{t("plate")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="gps_name">{t("mv_gps_name")}</SortLabel></TableCell>
          <TableCell><SortLabel s={srt} k="account">{t("fm_account")}</SortLabel></TableCell>
          <TableCell><SortLabel s={srt} k="district">{t("district")}</SortLabel></TableCell><TableCell><SortLabel s={srt} k="firm">{t("fm_firm")}</SortLabel></TableCell>
        </TableRow></TableHead>
        <TableBody>{(data?.items ?? []).map((v) => <TableRow key={v.id} hover data-fm-vehicle={v.id} sx={{ cursor: "pointer", opacity: v.is_active ? 1 : 0.55 }}
          onClick={() => flip([v.id], !marked.has(v.id))}>
          <TableCell padding="checkbox"><Checkbox size="small" checked={marked.has(v.id)} inputProps={{ "aria-label": v.plate }} /></TableCell>
          <TableCell sx={{ fontFamily: "monospace", whiteSpace: "nowrap" }}>{v.plate}</TableCell><TableCell>{v.gps_name ?? "—"}</TableCell>
          <TableCell sx={{ whiteSpace: "nowrap" }}>{v.account ?? "—"}</TableCell>
          <TableCell>{v.district}</TableCell><TableCell>{v.firm ?? "—"}</TableCell>
        </TableRow>)}</TableBody>
      </Table></TableContainer>
      {data && !data.total && <Alert severity="info" sx={{ mt: 1 }}>{t("fm_no_vehicles")}</Alert>}
      {data && <Pager id="fm-pager" total={data.total} page={page} onPage={setPage} />}
    </Paper>
    <Dialog open={!!form} onClose={() => setForm(null)} fullWidth maxWidth="xs">
      <DialogTitle>{t(form?.id ? "edit" : "fm_new")}</DialogTitle>
      {form && <DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
        <TextField id="fm-name" autoFocus label={t("fm_name")} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} inputProps={{ maxLength: 150 }} />
        <TextField id="fm-stir" label={t("stir")} value={form.stir} onChange={(e) => setForm({ ...form, stir: e.target.value.replace(/\D/g, "").slice(0, 9) })} inputProps={{ inputMode: "numeric" }} />
      </Stack></DialogContent>}
      <DialogActions><Button onClick={() => setForm(null)}>{t("cancel")}</Button>
        <Button variant="contained" id="fm-save" onClick={saveFirm} disabled={busy || !form || form.name.trim().length < 3 || form.stir.length !== 9}>{t("save")}</Button></DialogActions>
    </Dialog>
  </Box>;
}
