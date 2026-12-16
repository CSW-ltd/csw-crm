/** «Haydovchilar» (dispatch, qaror 2026-12-16): GPS xodimi haydovchini kiritadi — F.I.Sh., telefon, guvohnoma, bitta texnika va mahallalar
 * (ro'yxatdan sudrab tashlash, bosish yoki «+»), to'rtta majburiy PDF (Explorer / Finder'dan sudrab tashlash ham). Server: services/gps/drivers.py. */
import { useCallback, useEffect, useMemo, useState, type DragEvent, type ReactNode } from "react";
import { Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Link, List, ListItemButton,
  ListItemText, Paper, Popover, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField, ToggleButton,
  ToggleButtonGroup, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import PersonAddIcon from "@mui/icons-material/PersonAdd";
import { driversApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { DropZone } from "@/components/DropZone";
import { SearchBox, SortLabel, useList } from "@/components/ListTools";
import { todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { searchKey } from "@/lib/searchKey";
import type { Driver, DriverBody, DriverDetail, DriverFileKind, DriverOptions } from "@/types";

const KINDS: DriverFileKind[] = ["license", "vehicle_doc", "hire_order", "application"];
const PDF = { exts: [".pdf"], mimes: ["application/pdf"] };
const REASON_MIN = 10;
const mono = { fontFamily: "ui-monospace, monospace" } as const;
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join(".") : "—");
const when = (iso: string) => new Date(iso + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", year: "numeric",
  hour: "2-digit", minute: "2-digit" });
const LIC_COLOR = { ok: undefined, soon: "warning.main", expired: "error.main" } as const;
const words = (s: string) => s.trim().replace(/\s+/g, " ");

/** Yangi oynani darhol ochadi (bloklanmasligi uchun), PDF kelgach ko'rsatadi. */
async function openFile(id: number) {
  const w = window.open("", "_blank");
  try {
    const url = URL.createObjectURL(await driversApi.file(id));
    if (w) w.location.href = url; else window.location.assign(url);
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (e) { w?.close(); throw e; }
}

export function Drivers({ districts, sel, canEdit }: { districts: { id: number; name: string }[]; sel: number | "all"; canEdit: (district: number) => boolean }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [data, setData] = useState<Driver[] | null>(null);
  const [view, setView] = useState<"active" | "archive">("active");
  const [form, setForm] = useState<{ district: number; id: number | null } | null>(null);
  const [bye, setBye] = useState<{ d: Driver; reason: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => driversApi.list(sel === "all" ? { all_districts: true } : { district_id: sel }).then(setData).catch(fail), [sel, fail]);
  useEffect(() => { setData(null); load(); }, [load]);
  const many = sel === "all" && districts.length > 1;
  const rows = useMemo(() => data?.filter((d) => d.is_active === (view === "active")), [data, view]);
  const active = (data ?? []).filter((d) => d.is_active);
  const nDocs = active.filter((d) => d.missing.length || !d.has_card).length;
  const lic = active.filter((d) => d.license_state === "soon" || d.license_state === "expired");
  const pg = useList(rows, { searchId: "drv-search", reset: view,
    cols: { name: (d) => d.full_name, district: (d) => d.district, phone: (d) => d.phone, license: (d) => d.license_expires_on, vehicle: (d) => d.vehicle?.plate,
      mahallas: (d) => d.mahallas.length, docs: (d) => d.missing.length },
    text: (d) => [d.full_name, d.phone, d.license_no, d.vehicle?.plate, d.vehicle?.plate.replace(/\s/g, ""), d.district, ...d.mahallas.map((m) => m.name)] });
  const run = async (f: () => Promise<unknown>) => {
    setBusy(true);
    try { await f(); toast(t("saved")); await load(); return true; } catch (e) { fail(e); return false; } finally { setBusy(false); }
  };
  const one = sel === "all" ? (districts.length === 1 ? districts[0].id : null) : sel;

  return <Paper variant="outlined" sx={{ p: 2 }} id="drivers">
    <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
      <ToggleButtonGroup size="small" exclusive value={view} onChange={(_, v) => v && setView(v)}>
        <ToggleButton value="active" id="drv-active">{t("drv_active")} · {active.length}</ToggleButton>
        <ToggleButton value="archive" id="drv-archive">{t("drv_archive")} · {(data?.length ?? 0) - active.length}</ToggleButton>
      </ToggleButtonGroup>
      {pg.search}
      <Box sx={{ flex: 1 }} />
      {one != null && canEdit(one) && <Button variant="contained" disableElevation startIcon={<PersonAddIcon />} id="drv-new"
        onClick={() => setForm({ district: one, id: null })}>{t("drv_new")}</Button>}
    </Stack>
    {one == null && <Alert severity="info" sx={{ mb: 1.5 }}>{t("drv_pick_district")}</Alert>}
    {nDocs > 0 && <Alert severity="warning" sx={{ mb: 1.5 }} id="drv-warn-docs">{t("drv_warn_docs", { n: nDocs })}</Alert>}
    {lic.length > 0 && <Alert severity={lic.some((d) => d.license_state === "expired") ? "error" : "warning"} sx={{ mb: 1.5 }} id="drv-warn-license">
      {t("drv_warn_license")} {lic.map((d) => `${d.full_name} (${dmy(d.license_expires_on)})`).join(", ")}</Alert>}
    {!data ? <CircularProgress size={24} /> : !pg.rows.length ? <Typography color="text.secondary">{t(pg.q ? "drv_not_found" : "drv_empty")}</Typography> :
      <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
        <Table size="small" sx={{ minWidth: 1000, "& th": { fontWeight: 700, bgcolor: "action.hover", whiteSpace: "nowrap" } }}>
          <TableHead><TableRow>
            <TableCell><SortLabel s={pg.s} k="name">{t("drv_fio")}</SortLabel></TableCell>
            {many && <TableCell><SortLabel s={pg.s} k="district">{t("district")}</SortLabel></TableCell>}
            <TableCell><SortLabel s={pg.s} k="phone">{t("drv_phone")}</SortLabel></TableCell><TableCell><SortLabel s={pg.s} k="license">{t("drv_license")}</SortLabel></TableCell>
            <TableCell><SortLabel s={pg.s} k="vehicle">{t("al_vehicle")}</SortLabel></TableCell><TableCell><SortLabel s={pg.s} k="mahallas">{t("sch_col_mahallas")}</SortLabel></TableCell>
            <TableCell><SortLabel s={pg.s} k="docs">{t("drv_docs")}</SortLabel></TableCell><TableCell />
          </TableRow></TableHead>
          <TableBody>{pg.rows.map((d) => <TableRow key={d.id} data-driver={d.full_name} sx={{ "& td": { verticalAlign: "top" } }}>
            <TableCell sx={{ fontWeight: 600 }}><Link component="button" underline="hover" sx={{ fontWeight: 600, textAlign: "left" }}
              onClick={() => setForm({ district: d.district_id, id: d.id })}>{d.full_name}</Link>
              {!d.is_active && <Typography variant="caption" color="text.secondary" display="block">{d.archived_at ? `${dmy(d.archived_at)} — ${d.archive_reason}` : t("drv_blocked")}</Typography>}</TableCell>
            {many && <TableCell>{d.district}</TableCell>}
            <TableCell sx={{ ...mono, whiteSpace: "nowrap" }}>{d.phone ?? "—"}</TableCell>
            <TableCell sx={{ whiteSpace: "nowrap" }}>{d.license_no ? <><Box component="span" sx={mono}>{d.license_no}</Box> · {d.license_categories.join(", ")}
              <Typography variant="caption" display="block" sx={{ color: d.license_state ? LIC_COLOR[d.license_state] ?? "text.secondary" : undefined }}>
                {t("drv_until", { d: dmy(d.license_expires_on) })}</Typography></> : "—"}</TableCell>
            <TableCell sx={{ ...mono, fontWeight: 700, whiteSpace: "nowrap" }}>{d.vehicle?.plate ?? "—"}</TableCell>
            <TableCell sx={{ maxWidth: 280 }}>{d.mahallas.map((m) => m.name).join(", ") || "—"}</TableCell>
            <TableCell>{!d.is_active ? "—" : d.missing.length || !d.has_card
              ? <Chip size="small" color="warning" label={t("drv_docs_missing")} title={d.missing.map((k) => t(`drv_f_${k}` as MessageKey)).join(", ")} />
              : <Chip size="small" color="success" variant="outlined" label={t("drv_docs_ok")} />}</TableCell>
            <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>
              {canEdit(d.district_id) && d.is_active && d.has_card && <Button size="small" color="inherit" onClick={() => setBye({ d, reason: "" })}>{t("drv_to_archive")}</Button>}
              {canEdit(d.district_id) && !d.is_active && d.archived_at && <Button size="small" disabled={busy} onClick={() => run(() => driversApi.restore(d.id))}>{t("drv_restore")}</Button>}
            </TableCell>
          </TableRow>)}</TableBody>
        </Table>
      </TableContainer>}
    {pg.pager}
    {form && <DriverForm key={`${form.district}-${form.id}`} district={form.district} id={form.id} canEdit={canEdit(form.district)} fail={fail}
      onClose={() => setForm(null)} onSaved={() => { setForm(null); toast(t("saved")); load(); }} />}
    <Dialog open={!!bye} onClose={() => !busy && setBye(null)} fullWidth maxWidth="sm">
      {bye && <><DialogTitle>{t("drv_archive_title", { name: bye.d.full_name })}</DialogTitle>
        <DialogContent><Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("drv_archive_hint")}</Typography>
          <TextField autoFocus fullWidth multiline minRows={2} id="drv-archive-reason" label={t("drv_archive_reason")} value={bye.reason}
            onChange={(e) => setBye({ ...bye, reason: e.target.value })} inputProps={{ maxLength: 300 }}
            helperText={t("gr_reason_min", { n: Math.max(0, REASON_MIN - bye.reason.trim().length) })} /></DialogContent>
        <DialogActions><Button onClick={() => setBye(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" color="warning" disableElevation id="drv-archive-ok" disabled={busy || bye.reason.trim().length < REASON_MIN}
            onClick={async () => { if (await run(() => driversApi.archive(bye.d.id, bye.reason.trim()))) setBye(null); }}>{t("drv_to_archive")}</Button></DialogActions></>}
    </Dialog>
  </Paper>;
}

type Pick = { id: number; label: string; sub?: string; off?: boolean };
type Uploaded = { id: number; name: string };

/** Biriktirish maydoni: tepada tanlanganlar (sudrab tashlash joyi) va «+» ro'yxati, pastda — sudraladigan ro'yxat. */
function Assign({ id, items, value, onChange, single, ro, empty, dropText }: { id: string; items: Pick[]; value: number[]; onChange: (v: number[]) => void;
  single?: boolean; ro: boolean; empty: string; dropText: string }) {
  const { t } = useI18n();
  const [el, setEl] = useState<HTMLElement | null>(null);
  const [q, setQ] = useState("");
  const [over, setOver] = useState(false);
  const [drag, setDrag] = useState<number | null>(null);
  const by = useMemo(() => new Map(items.map((x) => [x.id, x])), [items]);
  const add = (i: number) => { const x = by.get(i); if (!x || x.off || value.includes(i)) return; onChange(single ? [i] : [...value, i]); };
  const toggle = (i: number) => (value.includes(i) ? onChange(value.filter((x) => x !== i)) : add(i));
  const k = searchKey(q), compact = k.replace(/\s/g, "");
  const found = items.filter((x) => !k || searchKey(x.label).includes(k) || searchKey(x.label).replace(/\s/g, "").includes(compact));
  const pool = items.filter((x) => !value.includes(x.id) && !x.off);
  const font = single ? { ...mono, fontWeight: 700 } : {};
  const zone = ro ? {} : { onDragOver: (e: DragEvent) => { if (drag != null) { e.preventDefault(); setOver(true); } }, onDragLeave: () => setOver(false),
    onDrop: (e: DragEvent) => { e.preventDefault(); setOver(false); if (drag != null) add(drag); setDrag(null); } };
  return <Box id={id}>
    <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" alignItems="center" {...zone} data-drop={id}
      sx={{ border: 2, borderStyle: "dashed", borderColor: over ? "primary.main" : value.length ? "success.main" : "divider", borderRadius: 1.5, p: 1.25, minHeight: 56,
        bgcolor: over ? "action.hover" : undefined }}>
      {value.map((i) => <Chip key={i} label={by.get(i)?.label ?? `#${i}`} color="primary" sx={font} data-picked={i}
        onDelete={ro ? undefined : () => onChange(value.filter((x) => x !== i))} />)}
      {!value.length && <Typography variant="body2" color="text.secondary">{dropText}</Typography>}
      {!ro && <Button size="small" startIcon={<AddIcon />} onClick={(e) => { setQ(""); setEl(e.currentTarget); }} id={`${id}-add`}>{t("drv_pick")}</Button>}
    </Stack>
    {!ro && <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" sx={{ mt: 1, maxHeight: 132, overflow: "auto" }} data-pool={id}>
      {!items.length ? <Typography variant="body2" color="text.secondary">{empty}</Typography>
        : !pool.length ? <Typography variant="caption" color="text.secondary">{t("drv_pool_empty")}</Typography>
        : pool.map((x) => <Chip key={x.id} size="small" variant="outlined" label={x.label} clickable onClick={() => add(x.id)} draggable data-pool-item={x.id}
          onDragStart={(e) => { e.dataTransfer.setData("text/plain", String(x.id)); e.dataTransfer.effectAllowed = "move"; setDrag(x.id); }}
          onDragEnd={() => { setDrag(null); setOver(false); }} sx={{ ...font, cursor: "grab" }} />)}
    </Stack>}
    <Popover open={!!el} anchorEl={el} onClose={() => setEl(null)} anchorOrigin={{ vertical: "bottom", horizontal: "left" }}>
      <Box sx={{ p: 1.25, width: 320 }}>
        <SearchBox value={q} onChange={setQ} id={`${id}-search`} sx={{ width: "100%" }} />
        <List dense sx={{ maxHeight: 300, overflow: "auto", mt: 0.5 }}>
          {found.map((x) => <ListItemButton key={x.id} disabled={x.off} selected={value.includes(x.id)} data-option={x.id}
            onClick={() => { if (single) { add(x.id); setEl(null); } else toggle(x.id); }}>
            {!single && <Checkbox size="small" edge="start" checked={value.includes(x.id)} tabIndex={-1} disableRipple sx={{ py: 0 }} />}
            <ListItemText primary={x.label} secondary={x.sub} primaryTypographyProps={{ sx: font }} /></ListItemButton>)}
          {!found.length && <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>{items.length ? t("drv_not_found") : empty}</Typography>}
        </List>
      </Box>
    </Popover>
  </Box>;
}

const EMPTY = { last_name: "", first_name: "", middle_name: "", phone: "", license_no: "", license_issued_on: "", license_expires_on: "" };

function DriverForm({ district, id, canEdit, fail, onClose, onSaved }: { district: number; id: number | null; canEdit: boolean; fail: (e: unknown) => void;
  onClose: () => void; onSaved: () => void }) {
  const { t } = useI18n();
  const [opt, setOpt] = useState<DriverOptions | null>(null);
  const [old, setOld] = useState<DriverDetail | null>(null);
  const [f, setF] = useState(EMPTY);
  const [cats, setCats] = useState<string[]>([]);
  const [vehicle, setVehicle] = useState<number[]>([]);
  const [mahallas, setMahallas] = useState<number[]>([]);
  const [files, setFiles] = useState<Partial<Record<DriverFileKind, Uploaded>>>({});
  const [loading, setLoading] = useState<DriverFileKind | null>(null);
  const [busy, setBusy] = useState(false);
  const [hist, setHist] = useState(false);
  useEffect(() => {
    let on = true;
    Promise.all([driversApi.options(district), id ? driversApi.detail(id) : null]).then(([o, d]) => {
      if (!on) return;
      setOpt(o);
      if (!d) return;
      setOld(d);
      setF({ last_name: d.last_name, first_name: d.first_name, middle_name: d.middle_name, phone: d.phone ?? "", license_no: d.license_no ?? "",
        license_issued_on: d.license_issued_on ?? "", license_expires_on: d.license_expires_on ?? "" });
      setCats(d.license_categories);
      setVehicle(d.vehicle ? [d.vehicle.id] : []);
      const ok = new Set(o.mahallas.map((m) => m.id));
      setMahallas(d.mahallas.map((m) => m.id).filter((i) => ok.has(i)));
    }).catch((e) => { if (on) { fail(e); onClose(); } });
    return () => { on = false; };
  }, [district, id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {  // fayl maydondan tashqariga tushsa — brauzer uni ochib, oynani yopib yubormasin
    const stop = (e: globalThis.DragEvent) => { if (e.dataTransfer?.types.includes("Files")) e.preventDefault(); };
    window.addEventListener("dragover", stop); window.addEventListener("drop", stop);
    return () => { window.removeEventListener("dragover", stop); window.removeEventListener("drop", stop); };
  }, []);
  const ro = !canEdit || (!!old && !old.is_active);
  const put = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const saved = (k: DriverFileKind) => { const x = old?.files[k]; return x && (k !== "vehicle_doc" || x.vehicle_id === vehicle[0]) ? x : undefined; };
  const upload = async (k: DriverFileKind, file: File) => {
    if (opt && file.size > opt.max_mb * 1024 * 1024) { toast(t("drv_file_big", { n: opt.max_mb }), "error"); return; }
    setLoading(k);
    try { const r = await driversApi.upload(k, file, district); setFiles((x) => ({ ...x, [k]: r })); } catch (e) { fail(e); } finally { setLoading(null); }
  };
  const digits = f.phone.replace(/\D/g, "").length;
  const bad: string[] = [];
  if ([f.last_name, f.first_name, f.middle_name].some((x) => words(x).length < 2)) bad.push(t("drv_fio"));
  if (digits !== 9 && digits !== 12) bad.push(t("drv_phone"));
  if (f.license_no.replace(/[\s-]/g, "").length < 5 || !/\d/.test(f.license_no)) bad.push(t("drv_lic_no"));
  if (!cats.length) bad.push(t("drv_lic_cat"));
  if (!f.license_issued_on || !f.license_expires_on || f.license_issued_on > todayIso() || f.license_expires_on <= f.license_issued_on) bad.push(t("drv_lic_dates"));
  if (!id && !vehicle.length) bad.push(t("al_vehicle"));
  KINDS.forEach((k) => { if (!files[k] && !saved(k) && (k !== "vehicle_doc" || vehicle.length || !id)) bad.push(t(`drv_f_${k}` as MessageKey)); });
  const save = async () => {
    setBusy(true);
    const body: DriverBody = { ...f, last_name: words(f.last_name), first_name: words(f.first_name), middle_name: words(f.middle_name), license_categories: cats,
      vehicle_id: vehicle[0] ?? null, mahalla_ids: mahallas,
      files: Object.fromEntries(KINDS.filter((k) => files[k] && (k !== "vehicle_doc" || vehicle.length)).map((k) => [k, files[k]!.id])) };
    try { await (id ? driversApi.update(id, body) : driversApi.create(body, district)); onSaved(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const title = (n: number, text: string, hint?: string) => <Box sx={{ mb: 1 }}><Typography sx={{ fontWeight: 700 }}>{n}. {text}</Typography>
    {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}</Box>;
  const sec = (children: ReactNode) => <Paper variant="outlined" sx={{ p: 1.75 }}>{children}</Paper>;
  const doc = (k: DriverFileKind, disabled?: boolean) => {
    const was = saved(k), now = files[k];
    return <Box data-doc={k}>
      {!ro && <DropZone id={`drv-file-${k}`} {...PDF} label={t(`drv_f_${k}` as MessageKey)} disabled={disabled || loading != null} tone={was ? "primary" : "warning"}
        hint={was ? t("drv_replace") : t("drv_pdf", { n: opt?.max_mb ?? 10 })} file={now ? ({ name: now.name } as File) : null} onFile={(x) => upload(k, x)}
        onClear={() => setFiles((x) => ({ ...x, [k]: undefined }))}>{loading === k && <CircularProgress size={20} />}</DropZone>}
      {(now ?? was) ? <Link component="button" variant="body2" sx={{ mt: 0.5 }} onClick={() => openFile((now ?? was)!.id).catch(fail)} data-open-doc={k}>
        {ro ? `${t(`drv_f_${k}` as MessageKey)}: ` : ""}{t("drv_open", { name: (now ?? was)!.name })}</Link>
        : ro && <Typography variant="body2" color="warning.main">{t(`drv_f_${k}` as MessageKey)}: {t("drv_no_file")}</Typography>}
    </Box>;
  };
  const grid = (n: number) => ({ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", sm: `repeat(${n}, minmax(0, 1fr))` } });

  return <Dialog open onClose={() => !busy && onClose()} fullWidth maxWidth="md" id="driver-form">
    <DialogTitle>{old ? old.full_name : t("drv_new")}</DialogTitle>
    <DialogContent dividers sx={{ bgcolor: "background.default" }}>
      {!opt || (id && !old) ? <CircularProgress size={24} /> : <Stack spacing={1.5}>
        {old && !old.has_card && <Alert severity="warning">{t("drv_no_card")}</Alert>}
        {sec(<>{title(1, t("drv_s_name"))}<Box sx={grid(3)}>
          <TextField size="small" id="drv-last" label={t("drv_last")} value={f.last_name} onChange={put("last_name")} disabled={ro} inputProps={{ maxLength: 60 }} />
          <TextField size="small" id="drv-first" label={t("drv_first")} value={f.first_name} onChange={put("first_name")} disabled={ro} inputProps={{ maxLength: 60 }} />
          <TextField size="small" id="drv-middle" label={t("drv_middle")} value={f.middle_name} onChange={put("middle_name")} disabled={ro} inputProps={{ maxLength: 60 }} />
        </Box></>)}
        {sec(<>{title(2, t("drv_phone"))}<TextField size="small" id="drv-phone" value={f.phone} onChange={put("phone")} disabled={ro} placeholder="+998 90 123 45 67"
          inputProps={{ maxLength: 30, inputMode: "tel", "aria-label": t("drv_phone") }} sx={{ width: { xs: "100%", sm: 260 } }} /></>)}
        {sec(<>{title(3, t("drv_license"))}<Box sx={{ ...grid(3), mb: 1.5 }}>
          <TextField size="small" id="drv-lic" label={t("drv_lic_no")} value={f.license_no} onChange={put("license_no")} disabled={ro} placeholder="AA 1234567" inputProps={{ maxLength: 20 }} />
          <TextField size="small" id="drv-lic-from" type="date" label={t("drv_lic_from")} value={f.license_issued_on} onChange={put("license_issued_on")} disabled={ro}
            InputLabelProps={{ shrink: true }} inputProps={{ max: todayIso() }} />
          <TextField size="small" id="drv-lic-to" type="date" label={t("drv_lic_to")} value={f.license_expires_on} onChange={put("license_expires_on")} disabled={ro} InputLabelProps={{ shrink: true }} />
        </Box>
          <Stack direction="row" spacing={0.75} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}><Typography variant="body2" color="text.secondary">{t("drv_lic_cat")}:</Typography>
            {opt.categories.map((c) => <Chip key={c} label={c} size="small" data-cat={c} disabled={ro} color={cats.includes(c) ? "primary" : "default"} variant={cats.includes(c) ? "filled" : "outlined"}
              onClick={() => setCats((x) => (x.includes(c) ? x.filter((y) => y !== c) : [...x, c]))} />)}</Stack>
          {doc("license")}</>)}
        {sec(<>{title(4, t("al_vehicle"), ro ? undefined : t("drv_vehicle_hint"))}
          <Assign id="drv-vehicle" single ro={ro} value={vehicle} onChange={setVehicle} empty={t("sch_no_vehicles")} dropText={t(ro ? "drv_no_vehicle" : "drv_drop_vehicle")}
            items={opt.vehicles.map((v) => ({ id: v.id, label: v.plate, off: v.driver_id != null && v.driver_id !== id,
              sub: v.driver_id != null && v.driver_id !== id ? t("drv_busy", { name: v.driver ?? "" }) : v.model ?? undefined }))} /></>)}
        {sec(<>{title(5, t("drv_f_vehicle_doc"), !ro && !vehicle.length ? t("drv_vehicle_first") : undefined)}{doc("vehicle_doc", !vehicle.length)}</>)}
        {sec(<>{title(6, t("sch_col_mahallas"), ro ? undefined : t("drv_mahalla_hint"))}
          <Assign id="drv-mahallas" ro={ro} value={mahallas} onChange={setMahallas} empty={t("drv_no_mahalla_list")} dropText={t(ro ? "drv_no_mahalla" : "drv_drop_mahalla")}
            items={opt.mahallas.map((m) => ({ id: m.id, label: m.name, sub: m.drivers ? t("drv_n_drivers", { n: m.drivers }) : t("sch_free") }))} /></>)}
        {sec(<>{title(7, t("drv_s_hire"))}<Box sx={grid(2)}>{doc("hire_order")}{doc("application")}</Box></>)}
        {old && <Typography variant="body2" color="text.secondary">{t(old.has_login ? "drv_login_on" : "drv_login_off", { login: old.username })}</Typography>}
        {!!old?.events.length && <Box id="drv-history"><Button size="small" sx={{ fontWeight: 700 }} onClick={() => setHist(!hist)}>{hist ? "▾" : "▸"} {t("drv_history", { n: old.events.length })}</Button>
          {hist && old.events.map((e, i) => <Paper key={i} variant="outlined" sx={{ p: 1.25, mt: 0.75 }}><Typography variant="caption" color="text.secondary">{when(e.at)} · {e.by ?? "—"}</Typography>
            <Typography variant="body2" sx={{ whiteSpace: "pre-wrap" }}>{e.summary}</Typography></Paper>)}</Box>}
      </Stack>}
    </DialogContent>
    <DialogActions sx={{ px: 3, py: 1.5 }}>
      {!ro && opt && bad.length > 0 && <Typography variant="body2" color="warning.main" sx={{ flex: 1 }} id="drv-left">{t("drv_left", { list: bad.join(", ") })}</Typography>}
      <Button onClick={onClose} disabled={busy}>{t(ro ? "close" : "cancel")}</Button>
      {!ro && <Button variant="contained" disableElevation id="drv-save" disabled={busy || loading != null || !opt || bad.length > 0} onClick={save}>{t("save")}</Button>}
    </DialogActions>
  </Dialog>;
}
