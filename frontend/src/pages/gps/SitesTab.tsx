/** D3b: bozorlar (umumiy nuqtalar). T1c (2026-12-25): legal bozor shartnomasidan ochadi va tashkilotlarni biriktiradi; GPS xodimi
 * («Joylashuvni tasdiqlash» › «Bozorlar») chegarani chizadi, tarkibini ko'radi va ularning ham shu yerda ekanini ikkinchi marta tasdiqlaydi.
 * Nuqta ko'chirilsa — bog'langan korxonalar joylashuvi ham yangilanadi. Hajm korxonalarga taqsimlanmaydi (faqat jami — ma'lumot uchun). */
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel, MenuItem, Stack, Table, TableBody, TableCell,
  TableHead, TableRow, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import { contractsApi, sitesApi } from "@/api/endpoints";
import { useClosed } from "@/hooks/useClosed";
import { errorCode, errorMessage } from "@/api/client";
import { useList } from "@/components/ListTools";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { Geofence, Site, SiteCandidate, SiteDetail } from "@/types";
import type { MapValue } from "@/components/MapEditor";

const MapEditor = lazy(() => import("@/components/MapEditor"));

export function SitesTab({ districtId, districts, canEdit, legal, onLoaded }: { districtId?: number; districts: { id: number; name: string }[]; canEdit: boolean;
  onLoaded?: (sites: Site[]) => void;
  /** 2026-12-21: legal — bozor kartasida korxonani biriktiradi / chiqaradi (shartnoma o'zgarmaydi, izoh ≥10) */ legal?: boolean }) {
  const { t, tErr } = useI18n();
  const [items, setItems] = useState<Site[] | null>(null);
  const [open, setOpen] = useState<Site | "new" | null>(null);
  const pg = useList(items, { cols: {}, text: (s) => [s.name, districts.find((d) => d.id === s.district_id)?.name], searchId: "site-search" });
  const cb = useRef(onLoaded); cb.current = onLoaded;
  const load = useCallback(() => sitesApi.list(districtId).then((r) => { setItems(r); cb.current?.(r); }).catch((e) => { setItems([]); toast(tErr(errorCode(e), errorMessage(e)), "error"); }),
    [districtId, tErr]);
  useEffect(() => { load(); }, [load]);
  if (!items) return <Typography color="text.secondary">…</Typography>;
  const dName = (id: number) => districts.find((d) => d.id === id)?.name ?? "";
  return (
    <Stack spacing={1.5} id="gps-sites">
      <Stack direction="row" alignItems="center" spacing={1}>
        <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>{t(legal ? "site_hint_legal" : "site_hint")}</Typography>
        {canEdit && <Button id="site-new" variant="contained" disableElevation startIcon={<AddIcon />} onClick={() => setOpen("new")}>{t("site_new")}</Button>}
      </Stack>
      {items.length > 0 && <Box>{pg.search}</Box>}
      {!pg.shown.length && <Typography color="text.secondary" sx={{ py: 3, textAlign: "center" }}>{t("site_empty")}</Typography>}
      {pg.rows.map((s) => (
        <Box key={s.id} data-site={s.id} onClick={() => setOpen(s)} sx={{ cursor: "pointer", border: 1, borderColor: "divider", borderLeft: 6,
          borderLeftColor: s.status === "pending" ? "warning.main" : "info.main", borderRadius: 1, p: 1.5, "&:hover": { bgcolor: "action.hover" } }}>
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <Typography fontWeight={700}>{s.name}</Typography>
            {!districtId && <Typography color="text.secondary">· {dName(s.district_id)}</Typography>}
            {s.status === "pending" && <Chip size="small" color="warning" label={t("mk_pending")} />}
            {s.owner && <Typography variant="body2" color="text.secondary">{s.owner.contract?.number ?? "—"} · {s.owner.name}</Typography>}
            <Chip size="small" label={t("site_customers_n", { n: s.customers })} />
            <Chip size="small" color="success" variant="outlined" label={t("site_active_n", { n: s.active_contracts })} />
            <Chip size="small" variant="outlined" label={t("site_month_m3", { v: s.month_m3.toLocaleString() })} />
          </Stack>
        </Box>
      ))}
      {pg.pager}
      {open && <SiteDialog site={open === "new" ? null : open} districtId={districtId} districts={districts} canEdit={canEdit} legal={legal}
        onClose={() => { setOpen(null); if (legal) load(); }} onSaved={() => { setOpen(null); load(); }} />}
    </Stack>
  );
}

export function SiteDialog({ site, districtId, districts, canEdit, legal, onClose, onSaved }: { site: Site | null; districtId?: number;
  districts: { id: number; name: string }[]; canEdit: boolean; legal?: boolean; onClose: () => void; onSaved: () => void }) {
  const { t, tErr } = useI18n();
  const [district, setDistrict] = useState<number | "">(site?.district_id ?? districtId ?? (districts.length === 1 ? districts[0].id : ""));
  const [name, setName] = useState(site?.name ?? "");
  const [val, setVal] = useState<MapValue>({ lat: site?.lat ?? null, lng: site?.lng ?? null, geofence: site?.geofence ?? null });
  const [detail, setDetail] = useState<SiteDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const [out, setOut] = useState<Set<number>>(new Set());  // GPS: bu bozorda emas — chiqariladi
  const [comment, setComment] = useState("");
  const [toGps, setToGps] = useState(true);
  const [ask, setAsk] = useState(false);  // ikkinchi tasdiq oynasi
  const reloadDetail = useCallback(() => { if (site) sitesApi.get(site.id).then((d) => { setDetail(d); setOut(new Set()); })
    .catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error")); }, [site, tErr]);
  useEffect(() => { reloadDetail(); }, [reloadDetail]);
  const closed = useClosed();
  const linker = !!legal && !!site && !closed("legal_links", site.district_id);
  const [note, setNote] = useState("");
  const noteOk = note.trim().length >= LINK_NOTE_MIN;
  const link = async (customerId: number, siteId: number | null) => {
    setBusy(true);
    try {
      await contractsApi.linkSite(customerId, siteId, note.trim());
      toast(t(siteId ? "lnk_done_site" : "lnk_done_site_out"), "success"); reloadDetail();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  const pending = site?.status === "pending";
  const members = useMemo(() => detail?.customers_list ?? [], [detail]);
  const staying = members.filter((c) => !out.has(c.id));
  const moved = !!site && (val.lat !== site.lat || val.lng !== site.lng || JSON.stringify(val.geofence) !== JSON.stringify(site.geofence));
  const apply = !!site && (pending || moved || out.size > 0);  // joylashuv tasdiqlanadi — tarkibi bilan
  const shifted = !!pending && site?.lat != null && site.lng != null && val.lat != null && val.lng != null && meters([site.lat, site.lng], [val.lat, val.lng]) > 1;
  const need = canEdit ? (out.size ? 10 : shifted ? 3 : 0) : 0;
  const ready = district !== "" && name.trim().length >= 2 && val.lat != null && val.lng != null && !!val.geofence
    && (!site || !!detail) && comment.trim().length >= need;
  // Tashkilotning o'z nuqtasi (legal kiritgan / GPS tasdiqlagan) bozordan qancha uzoqda — tekshirish uchun
  const far = (c: SiteDetail["customers_list"][number]) => c.location_source !== "site" && c.lat != null && c.lng != null && val.lat != null && val.lng != null
    ? Math.round(meters([c.lat, c.lng], [val.lat, val.lng])) : null;
  const pins = useMemo(() => members.filter((c) => c.location_source !== "site" && c.lat != null && c.lng != null)
    .map((c) => ({ id: c.id, lat: c.lat!, lng: c.lng!, label: c.name })), [members]);
  const save = async () => {
    if (!ready) return;
    setBusy(true);
    try {
      const body = { district_id: district as number, name: name.trim(), lat: val.lat!, lng: val.lng!, geofence: val.geofence as Geofence };
      if (site) await sitesApi.update(site.id, { ...body, member_ids: staying.map((c) => c.id), members_ok: ask, exclude: [...out],
        comment: comment.trim() || null, smartgps: toGps });
      else await sitesApi.create(body);
      toast(pending ? t("mk_confirmed", { n: staying.length }) : t("site_saved"), "success"); onSaved();
    } catch (e) {
      toast(tErr(errorCode(e), errorMessage(e)), "error"); setAsk(false);
      if (errorCode(e) === "site_members_changed") reloadDetail();
    } finally { setBusy(false); }
  };
  const undo = async () => {
    if (!site?.customer_id) return;
    setBusy(true);
    try { await contractsApi.closeMarket(site.customer_id, note.trim()); toast(t("mk_undone"), "success"); onClose(); }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return (
    <Dialog open onClose={() => !busy && onClose()} fullWidth maxWidth="md" id="site-dialog">
      <DialogTitle sx={{ fontWeight: 700 }}>{site ? site.name : t("site_new")}</DialogTitle>
      <DialogContent dividers>
        <Stack spacing={1.5}>
          {site?.owner && <Typography variant="body2" id="mk-owner"><Box component="span" color="text.secondary">{t("mk_owner")}: </Box>
            <b>{site.owner.contract?.number ?? "—"}</b> · {site.owner.name}</Typography>}
          {pending && <Alert severity="warning" id="mk-pending">{t(canEdit ? "mk_gps_hint" : "mk_state_pending")}</Alert>}
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            <TextField id="site-district" select size="small" label={t("district")} value={district} disabled={!!site || !canEdit}
              onChange={(e) => setDistrict(Number(e.target.value))} sx={{ minWidth: 200 }}>
              {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
            </TextField>
            <TextField id="site-name" size="small" label={t("site_name")} value={name} onChange={(e) => setName(e.target.value)} disabled={!canEdit}
              placeholder={t("site_name_ph")} sx={{ flex: 1 }} inputProps={{ maxLength: 200 }} />
          </Stack>
          <Suspense fallback={<Typography color="text.secondary">…</Typography>}>
            <MapEditor value={val} onChange={canEdit ? setVal : undefined} height={400} others={canEdit ? pins : undefined} districts={district === "" ? undefined : [district]} />
          </Suspense>
          {canEdit && !val.geofence && <Alert severity="info">{t("loc_need_geofence")}</Alert>}
          {moved && !pending && !!detail?.customers_list.length && <Alert severity="warning" id="site-moved-warn">{t("site_moved_warn", { n: detail.customers_list.length })}</Alert>}
          {need > 0 && <TextField size="small" required multiline minRows={2} id="mk-comment" label={t(out.size ? "mk_out_note" : "loc_comment_req")} value={comment}
            error={comment.trim().length < need} helperText={t("lnk_note_min", { n: need })} onChange={(e) => setComment(e.target.value)} inputProps={{ maxLength: 500 }} />}
          {canEdit && apply && !!site?.owner && <FormControlLabel control={<Checkbox size="small" checked={toGps} onChange={(e) => setToGps(e.target.checked)} />}
            label={<Typography variant="body2">{t("loc_to_smartgps")}</Typography>} />}
          {linker && <TextField size="small" id="site-link-note" required label={t("lnk_note")} value={note}
            helperText={t("lnk_note_min", { n: LINK_NOTE_MIN })} onChange={(e) => setNote(e.target.value)} inputProps={{ maxLength: 500 }} />}
          {linker && site && <Candidates siteId={site.id} busy={busy || !noteOk} key={detail?.customers_list.length ?? 0}
            onAdd={(id) => link(id, site.id)} />}
          {linker && site && <NewMember siteId={site.id} note={note.trim()} disabled={busy || !noteOk} onDone={reloadDetail} />}
          {detail && <Box>
            <Typography variant="subtitle2" gutterBottom>{t("site_customers_title", { n: detail.customers_list.length })}</Typography>
            {canEdit && detail.customers_list.length > 0 && <Typography variant="body2" color="text.secondary" gutterBottom>{t("mk_check_hint")}</Typography>}
            {detail.customers_list.length ? <Table size="small">
              <TableHead><TableRow>{canEdit && <TableCell padding="checkbox">{t("mk_here")}</TableCell>}<TableCell>{t("customer_name")}</TableCell><TableCell>№</TableCell><TableCell>{t("contract_no")}</TableCell>
                <TableCell>{t("mk_own_point")}</TableCell>{linker && <TableCell />}</TableRow></TableHead>
              <TableBody>{detail.customers_list.map((c) => <TableRow key={c.id} data-site-customer={c.id} sx={out.has(c.id) ? { "& td": { textDecoration: "line-through", color: "text.disabled" } } : undefined}>
                {canEdit && <TableCell padding="checkbox"><Checkbox size="small" checked={!out.has(c.id)} inputProps={{ "aria-label": c.name }}
                  onChange={() => setOut((o) => { const n = new Set(o); if (!n.delete(c.id)) n.add(c.id); return n; })} /></TableCell>}
                <TableCell>{c.name}{c.brand ? ` («${c.brand}»)` : ""}</TableCell>
                <TableCell sx={{ fontFamily: "monospace" }}>{c.code ?? "—"}</TableCell>
                <TableCell>{c.contract ? <>{c.contract.number} <Chip size="small" color={c.contract.active ? "success" : "default"}
                  label={t(c.contract.active ? "in_force" : `cs_${c.contract.status}`)} /></>
                  : <Typography variant="body2" color="text.secondary">{t(site?.owner ? "mk_inside" : "mk_no_contract")}</Typography>}</TableCell>
                <TableCell sx={{ whiteSpace: "nowrap" }}>{far(c) == null ? "—" : <Typography variant="body2" color={far(c)! > FAR_M ? "error" : undefined}>
                  {t("mk_far", { m: far(c)! < 1000 ? `${far(c)} m` : `${(far(c)! / 1000).toFixed(1)} km` })}</Typography>}</TableCell>
                {linker && <TableCell align="right"><Button size="small" color="warning" disabled={busy || !noteOk} data-site-out={c.id}
                  onClick={() => link(c.id, null)}>{t("lnk_site_out")}</Button></TableCell>}
              </TableRow>)}</TableBody>
            </Table> : <Typography variant="body2" color="text.secondary">{t("site_no_customers")}</Typography>}
          </Box>}
        </Stack>
      </DialogContent>
      <DialogActions>
        {linker && !!site?.customer_id && !!detail && !members.length && <Button color="warning" id="mk-undo" disabled={busy || !noteOk} onClick={undo} sx={{ mr: "auto" }}>{t("mk_undo")}</Button>}
        <Button onClick={onClose} disabled={busy}>{t(canEdit ? "cancel" : "close")}</Button>
        {canEdit && <Button id="site-save" variant="contained" disableElevation disabled={busy || !ready}
          onClick={() => (apply && members.length ? setAsk(true) : save())}>{t(pending ? "mk_confirm" : "save")}</Button>}
      </DialogActions>
      {ask && <Dialog open onClose={() => !busy && setAsk(false)} fullWidth maxWidth="sm" id="mk-ask">
        <DialogTitle sx={{ fontWeight: 700 }}>{t("mk_ask_title", { name: name.trim() })}</DialogTitle>
        <DialogContent dividers>
          <Typography gutterBottom>{t("mk_ask_text", { n: staying.length })}</Typography>
          <Box component="ol" sx={{ m: 0, pl: 3, maxHeight: 280, overflow: "auto" }}>{staying.map((c) => <li key={c.id}><Typography variant="body2">{c.name}
            {(far(c) ?? 0) > FAR_M && <Typography component="span" variant="body2" color="error"> — {t("mk_far", { m: `${(far(c)! / 1000).toFixed(1)} km` })}</Typography>}
          </Typography></li>)}</Box>
          {out.size > 0 && <Alert severity="warning" sx={{ mt: 1.5 }}>{t("mk_ask_out", { n: out.size })}: {members.filter((c) => out.has(c.id)).map((c) => c.name).join(", ")}</Alert>}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAsk(false)} disabled={busy}>{t("mk_ask_back")}</Button>
          <Button variant="contained" disableElevation id="mk-ask-yes" disabled={busy} onClick={save}>{t("mk_ask_yes")}</Button>
        </DialogActions>
      </Dialog>}
    </Dialog>
  );
}

const LINK_NOTE_MIN = 10;
const FAR_M = 500;  // tashkilotning o'z nuqtasi bozordan shundan uzoq — qizil
const meters = (a: [number, number], b: [number, number]) => {
  const k = 111_320;
  return Math.hypot((a[1] - b[1]) * k * Math.cos((a[0] * Math.PI) / 180), (a[0] - b[0]) * k);
};

/** Legal: bozordagi, CRM'da hali yo'q tashkilot (o'z shartnomasi yo'q — bozor shartnomasi ichida). */
function NewMember({ siteId, note, disabled, onDone }: { siteId: number; note: string; disabled: boolean; onDone: () => void }) {
  const { t, tErr } = useI18n();
  const [f, setF] = useState({ name: "", stir: "", phone: "" });
  const [busy, setBusy] = useState(false);
  const ok = f.name.trim().length >= 2 && (!f.stir || f.stir.length === 9);
  const add = async () => {
    setBusy(true);
    try {
      await contractsApi.addMarketMember({ site_id: siteId, name: f.name.trim(), stir: f.stir || null, phone: f.phone.trim() || null, note });
      toast(t("lnk_done_site"), "success"); setF({ name: "", stir: "", phone: "" }); onDone();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return (
    <Box id="mk-new-member" sx={{ p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }}>
      <Typography variant="subtitle2" gutterBottom>{t("mk_new_member")}</Typography>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
        <TextField size="small" required label={t("customer_name")} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} inputProps={{ maxLength: 200 }} sx={{ flex: 1 }} />
        <TextField size="small" label={t("mk_stir_opt")} value={f.stir} onChange={(e) => setF({ ...f, stir: e.target.value.replace(/\D/g, "").slice(0, 9) })} sx={{ width: 170 }} />
        <TextField size="small" label={t("phone")} value={f.phone} onChange={(e) => setF({ ...f, phone: e.target.value })} inputProps={{ maxLength: 30 }} sx={{ width: 160 }} />
        <Button disabled={disabled || busy || !ok} onClick={add} id="mk-new-member-add">{t("site_add")}</Button>
      </Stack>
    </Box>
  );
}
/** Legal: bozorga biriktirish uchun shu tumandagi korxonalarni qidirish (nomi / STIR / kod). Boshqa bozordagisi — ko'chiriladi. */
function Candidates({ siteId, busy, onAdd }: { siteId: number; busy: boolean; onAdd: (customerId: number) => void }) {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<SiteCandidate[]>([]);
  useEffect(() => {
    const h = setTimeout(() => { contractsApi.siteCandidates(siteId, q.trim()).then(setRows).catch(() => setRows([])); }, 300);
    return () => clearTimeout(h);
  }, [siteId, q]);
  return (
    <Box id="site-candidates" sx={{ p: 1.5, border: 1, borderColor: "divider", borderRadius: 1 }}>
      <Typography variant="subtitle2" gutterBottom>{t("site_add_title")}</Typography>
      <TextField size="small" fullWidth id="site-cand-q" placeholder={t("site_add_search")} value={q} onChange={(e) => setQ(e.target.value)} />
      <Stack spacing={0.5} sx={{ mt: 1, maxHeight: 240, overflow: "auto" }}>
        {rows.map((c) => <Stack key={c.id} direction="row" spacing={1} alignItems="center" data-cand={c.id}>
          <Typography variant="body2" sx={{ flex: 1 }}>{c.name} <Typography component="span" variant="caption" color="text.secondary">
            {[c.code, c.stir].filter(Boolean).join(" · ")}{c.site ? ` · ${t("site_now_in", { name: c.site })}` : ""}</Typography></Typography>
          <Button size="small" disabled={busy} onClick={() => onAdd(c.id)}>{t("site_add")}</Button>
        </Stack>)}
        {!rows.length && <Typography variant="body2" color="text.secondary">{t("site_add_none")}</Typography>}
      </Stack>
    </Box>
  );
}
