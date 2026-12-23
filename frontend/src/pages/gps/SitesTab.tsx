/** D3b: bozorlar (umumiy nuqtalar) — GPS xodimi yaratadi va joylashuvini belgilaydi; legal korxonani shartnomada bog'laydi.
 * Nuqta ko'chirilsa — bog'langan korxonalar joylashuvi ham yangilanadi. Hajm korxonalarga taqsimlanmaydi (faqat jami — ma'lumot uchun). */
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Alert, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, Table, TableBody, TableCell,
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

export function SitesTab({ districtId, districts, canEdit, legal }: { districtId?: number; districts: { id: number; name: string }[]; canEdit: boolean;
  /** 2026-12-21: legal — bozor kartasida korxonani biriktiradi / chiqaradi (shartnoma o'zgarmaydi, izoh ≥10) */ legal?: boolean }) {
  const { t, tErr } = useI18n();
  const [items, setItems] = useState<Site[] | null>(null);
  const [open, setOpen] = useState<Site | "new" | null>(null);
  const pg = useList(items, { cols: {}, text: (s) => [s.name, districts.find((d) => d.id === s.district_id)?.name], searchId: "site-search" });
  const load = useCallback(() => sitesApi.list(districtId).then(setItems).catch((e) => { setItems([]); toast(tErr(errorCode(e), errorMessage(e)), "error"); }),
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
          borderLeftColor: "info.main", borderRadius: 1, p: 1.5, "&:hover": { bgcolor: "action.hover" } }}>
          <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
            <Typography fontWeight={700}>{s.name}</Typography>
            {!districtId && <Typography color="text.secondary">· {dName(s.district_id)}</Typography>}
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

function SiteDialog({ site, districtId, districts, canEdit, legal, onClose, onSaved }: { site: Site | null; districtId?: number;
  districts: { id: number; name: string }[]; canEdit: boolean; legal?: boolean; onClose: () => void; onSaved: () => void }) {
  const { t, tErr } = useI18n();
  const [district, setDistrict] = useState<number | "">(site?.district_id ?? districtId ?? (districts.length === 1 ? districts[0].id : ""));
  const [name, setName] = useState(site?.name ?? "");
  const [val, setVal] = useState<MapValue>({ lat: site?.lat ?? null, lng: site?.lng ?? null, geofence: site?.geofence ?? null });
  const [detail, setDetail] = useState<SiteDetail | null>(null);
  const [busy, setBusy] = useState(false);
  const reloadDetail = useCallback(() => { if (site) sitesApi.get(site.id).then(setDetail).catch(() => undefined); }, [site]);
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
  const ready = district !== "" && name.trim().length >= 2 && val.lat != null && val.lng != null && !!val.geofence;
  const moved = !!site && (val.lat !== site.lat || val.lng !== site.lng || JSON.stringify(val.geofence) !== JSON.stringify(site.geofence));
  const save = async () => {
    if (!ready) return;
    setBusy(true);
    try {
      const body = { district_id: district as number, name: name.trim(), lat: val.lat!, lng: val.lng!, geofence: val.geofence as Geofence };
      if (site) await sitesApi.update(site.id, body); else await sitesApi.create(body);
      toast(t("site_saved"), "success"); onSaved();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return (
    <Dialog open onClose={() => !busy && onClose()} fullWidth maxWidth="md" id="site-dialog">
      <DialogTitle sx={{ fontWeight: 700 }}>{site ? site.name : t("site_new")}</DialogTitle>
      <DialogContent dividers>
        <Stack spacing={1.5}>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            <TextField id="site-district" select size="small" label={t("district")} value={district} disabled={!!site || !canEdit}
              onChange={(e) => setDistrict(Number(e.target.value))} sx={{ minWidth: 200 }}>
              {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
            </TextField>
            <TextField id="site-name" size="small" label={t("site_name")} value={name} onChange={(e) => setName(e.target.value)} disabled={!canEdit}
              placeholder={t("site_name_ph")} sx={{ flex: 1 }} inputProps={{ maxLength: 200 }} />
          </Stack>
          <Suspense fallback={<Typography color="text.secondary">…</Typography>}>
            <MapEditor value={val} onChange={canEdit ? setVal : undefined} height={400} districts={district === "" ? undefined : [district]} />
          </Suspense>
          {canEdit && !val.geofence && <Alert severity="info">{t("loc_need_geofence")}</Alert>}
          {moved && !!detail?.customers_list.length && <Alert severity="warning" id="site-moved-warn">{t("site_moved_warn", { n: detail.customers_list.length })}</Alert>}
          {linker && <TextField size="small" id="site-link-note" required label={t("lnk_note")} value={note}
            helperText={t("lnk_note_min", { n: LINK_NOTE_MIN })} onChange={(e) => setNote(e.target.value)} inputProps={{ maxLength: 500 }} />}
          {linker && site && <Candidates siteId={site.id} busy={busy || !noteOk} key={detail?.customers_list.length ?? 0}
            onAdd={(id) => link(id, site.id)} />}
          {detail && <Box>
            <Typography variant="subtitle2" gutterBottom>{t("site_customers_title", { n: detail.customers_list.length })}</Typography>
            {detail.customers_list.length ? <Table size="small">
              <TableHead><TableRow><TableCell>{t("customer_name")}</TableCell><TableCell>№</TableCell><TableCell>{t("contract_no")}</TableCell>
                {linker && <TableCell />}</TableRow></TableHead>
              <TableBody>{detail.customers_list.map((c) => <TableRow key={c.id} data-site-customer={c.id}>
                <TableCell>{c.name}{c.brand ? ` («${c.brand}»)` : ""}</TableCell>
                <TableCell sx={{ fontFamily: "monospace" }}>{c.code ?? "—"}</TableCell>
                <TableCell>{c.contract ? <>{c.contract.number} <Chip size="small" color={c.contract.active ? "success" : "default"}
                  label={t(c.contract.active ? "in_force" : `cs_${c.contract.status}`)} /></> : "—"}</TableCell>
                {linker && <TableCell align="right"><Button size="small" color="warning" disabled={busy || !noteOk} data-site-out={c.id}
                  onClick={() => link(c.id, null)}>{t("lnk_site_out")}</Button></TableCell>}
              </TableRow>)}</TableBody>
            </Table> : <Typography variant="body2" color="text.secondary">{t("site_no_customers")}</Typography>}
          </Box>}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={busy}>{t(canEdit ? "cancel" : "close")}</Button>
        {canEdit && <Button id="site-save" variant="contained" disableElevation disabled={busy || !ready} onClick={save}>{t("save")}</Button>}
      </DialogActions>
    </Dialog>
  );
}

const LINK_NOTE_MIN = 10;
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
