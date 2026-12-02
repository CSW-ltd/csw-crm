import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, FormControlLabel,
  InputAdornment, MenuItem, Paper, Popover, Select, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField,
  Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import CopyIcon from "@mui/icons-material/ContentCopy";
import SearchIcon from "@mui/icons-material/Search";
import UploadIcon from "@mui/icons-material/UploadFile";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { ScheduleDay, ScheduleRow, Service, SvodkaPreview } from "@/types";

const localDay = (offset = 0, from?: string) => {
  const base = from ? Date.parse(from + "T12:00:00Z") : Date.now() + 5 * 3600_000;
  return new Date(base + offset * 86_400_000).toISOString().slice(0, 10);
};
const dmy = (iso: string) => iso.split("-").reverse().join(".");

/** Qator holati: jismoniy (mahallalar bilan) / yuridik (korxonalar) / bugun chiqmaydi. */
type Mode = Service | "off";
interface Line { vehicle_id: number; plate: string; driver_id: number | null; mode: Mode; mahalla_ids: number[]; note: string | null }
const snap = (l: Line) => JSON.stringify([l.driver_id, l.mode, [...l.mahalla_ids].sort(), l.note]);

/** Tumanning barcha faol mashinalari — qator; jadvalda yo'q mashina «Chiqmaydi». Ishlaydiganlar tepada (jadval tartibida). */
function toLines(d: ScheduleDay): Line[] {
  const by = new Map(d.rows.map((r) => [r.vehicle_id, r]));
  const on = d.rows.filter((r) => d.vehicles.some((v) => v.id === r.vehicle_id)).map((r) => r.vehicle_id);
  const order = [...on, ...d.vehicles.map((v) => v.id).filter((id) => !by.has(id))];
  return order.map((id) => {
    const r = by.get(id), v = d.vehicles.find((x) => x.id === id)!;
    return { vehicle_id: id, plate: v.plate, driver_id: r?.driver_id ?? null, mode: r ? r.service : "off",
      mahalla_ids: r?.mahalla_ids ?? [], note: r?.mahallas ?? null };
  });
}

// mavzu ranglari — yorug' va qorong'i mavzuda ham o'qiladi
const MODE_COLOR: Record<Mode, string> = { individual: "success.main", legal: "info.main", off: "text.disabled" };

/**
 * Kunlik ish jadvali (bitta tuman) — v3 wireframe «Jadval» ko'rinishida: T/r · Davlat raqami · Haydovchi · Mahallalar · Holat.
 * Mahallalar chip'lar va «+ MFY» qidiruvli oynasi bilan (bitta mahalla bir nechta mashinada bo'lishi mumkin); Holat — xizmat turi.
 * O'zgargan qator sariq; «Saqlash» faqat o'zgarish bo'lsa yonadi. МСП va konteyner ustunlari — PR-E'da.
 */
export function ScheduleSection({ district, title }: { district: number; title?: string }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(localDay());
  const [data, setData] = useState<ScheduleDay | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [orig, setOrig] = useState<Map<number, string>>(new Map());
  const [busy, setBusy] = useState(false);
  const [importing, setImporting] = useState(false);
  const [pop, setPop] = useState<{ el: HTMLElement; vid: number } | null>(null);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const reset = (d: ScheduleDay) => { const ls = toLines(d); setData(d); setLines(ls); setOrig(new Map(ls.map((l) => [l.vehicle_id, snap(l)]))); };
  const load = useCallback(async () => {
    try { reset(await gpsApi.schedule(day, district)); } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { load(); }, [load]);

  const mahallas = useMemo(() => data?.mahallas ?? [], [data]);
  const mName = useMemo(() => new Map(mahallas.map((m) => [m.id, m.name])), [mahallas]);
  const owners = useMemo(() => {  // mahalla → shu kuni biriktirilgan mashinalar
    const o = new Map<number, string[]>();
    lines.filter((l) => l.mode === "individual").forEach((l) => l.mahalla_ids.forEach((id) => o.set(id, [...(o.get(id) ?? []), l.plate])));
    return o;
  }, [lines]);
  const unassigned = mahallas.filter((m) => !owners.has(m.id));
  const changed = (l: Line) => orig.get(l.vehicle_id) !== snap(l);
  const dirty = lines.some(changed);
  const set = (vid: number, patch: Partial<Line>) => setLines((ls) => ls.map((l) => (l.vehicle_id === vid ? { ...l, ...patch } : l)));
  const setMode = (vid: number, mode: Mode) => set(vid, mode === "individual" ? { mode } : { mode, mahalla_ids: [] });
  const drivers = data?.drivers ?? [];
  const phone = (id: number | null) => drivers.find((d) => d.id === id)?.phone ?? null;

  const save = async () => {
    setBusy(true);
    try {
      const rows: ScheduleRow[] = lines.filter((l) => l.mode !== "off").map((l) => ({ vehicle_id: l.vehicle_id, driver_id: l.driver_id,
        service: l.mode as Service, mahalla_ids: l.mode === "individual" ? l.mahalla_ids : [], mahallas: l.note }));
      await gpsApi.saveSchedule(rows, day, district);
      await load(); toast(t("saved"));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  /** Kechagi biriktirishlar — saqlanmagan o'zgarish sifatida (keyin «Saqlash»). */
  const copy = async () => {
    setBusy(true);
    try {
      const y = await gpsApi.schedule(localDay(-1, day), district);
      if (!y.rows.length) { toast(t("sch_copy_none"), "warning"); return; }
      const prev = new Map(toLines(y).map((l) => [l.vehicle_id, l]));
      const ok = new Set(mahallas.map((m) => m.id));
      setLines((ls) => ls.map((l) => { const p = prev.get(l.vehicle_id);
        return p ? { ...l, driver_id: p.driver_id, mode: p.mode, mahalla_ids: p.mahalla_ids.filter((id) => ok.has(id)), note: p.note } : l; }));
      toast(t("sch_copied_unsaved", { d: dmy(localDay(-1, day)) }));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };

  const status = (l: Line) => l.mode === "off" ? { label: t("sch_st_off"), color: MODE_COLOR.off }
    : l.mode === "legal" ? { label: t("sch_st_legal"), color: MODE_COLOR.legal }
    : l.mahalla_ids.length ? { label: t("sch_st_assigned"), color: MODE_COLOR.individual } : { label: t("sch_st_unassigned"), color: "error.main" };
  const popLine = lines.find((l) => l.vehicle_id === pop?.vid) ?? null;

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id={`schedule-${district}`} data-schedule>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("gps_tab_schedule")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || localDay())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />
        <Box sx={{ flex: 1 }} />
        <Button variant="outlined" startIcon={<CopyIcon />} onClick={copy} disabled={busy} id={`sch-copy-${district}`}>{t("sch_copy_yesterday")}</Button>
        <Button variant="outlined" startIcon={<UploadIcon />} onClick={() => setImporting(true)} data-svodka-import>{t("svk_import_btn")}</Button>
        <Button variant="contained" disableElevation onClick={save} disabled={busy || !dirty} id={`sch-save-${district}`}>{t("save")}</Button>
      </Stack>
      <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("sch_hint_v3")}</Typography>
      {data && mahallas.length > 0 && unassigned.length > 0 && <Box data-unassigned={unassigned.length}
        sx={{ mb: 1.5, p: 1.25, borderRadius: 1, bgcolor: (th) => alpha(th.palette.warning.main, 0.12), border: 1, borderColor: "warning.main", fontSize: 14 }}>
        {t("sch_unassigned_lead")} <b>{unassigned.map((m) => m.name).join(", ")}</b>
      </Box>}
      {data && mahallas.length === 0 && <Alert severity="info" sx={{ mb: 1.5 }}>{t("sch_no_mahalla_list")}</Alert>}
      {!data ? <CircularProgress size={24} /> : lines.length === 0 ? <Alert severity="info">{t("sch_no_vehicles")}</Alert> : <>
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ minWidth: 860 }}>
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
              <TableCell sx={{ width: 44 }}>{t("sch_col_n")}</TableCell><TableCell sx={{ width: 130 }}>{t("sch_col_plate")}</TableCell>
              <TableCell sx={{ width: 210 }}>{t("live_driver")}</TableCell><TableCell>{t("sch_col_mahallas")}</TableCell>
              <TableCell sx={{ width: 190 }}>{t("sch_col_status")}</TableCell>
            </TableRow></TableHead>
            <TableBody>
              {lines.map((l, n) => {
                const st = status(l);
                return (
                  <TableRow key={l.vehicle_id} data-sch-row={l.plate} data-changed={changed(l) || undefined}
                    sx={{ "& td": { verticalAlign: "top", bgcolor: (th) => changed(l) ? alpha(th.palette.warning.main, 0.12) : undefined },
                      "& td:first-of-type": { boxShadow: (th) => changed(l) ? `inset 3px 0 0 ${th.palette.warning.main}` : undefined },
                      opacity: l.mode === "off" ? 0.7 : 1 }}>
                    <TableCell sx={{ color: "text.secondary" }}>{n + 1}</TableCell>
                    <TableCell sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, whiteSpace: "nowrap" }}>{l.plate}</TableCell>
                    <TableCell>
                      <Select size="small" fullWidth displayEmpty value={l.driver_id ?? ""} disabled={l.mode === "off"}
                        onChange={(e) => set(l.vehicle_id, { driver_id: e.target.value === "" ? null : Number(e.target.value) })}>
                        <MenuItem value="">{t("sch_no_driver")}</MenuItem>
                        {drivers.map((d) => <MenuItem key={d.id} value={d.id}
                          disabled={lines.some((x) => x.vehicle_id !== l.vehicle_id && x.mode !== "off" && x.driver_id === d.id)}>{d.full_name}</MenuItem>)}
                      </Select>
                      {phone(l.driver_id) && <Typography variant="caption" color="text.secondary" sx={{ fontFamily: "ui-monospace, monospace" }}>
                        {phone(l.driver_id)}</Typography>}
                    </TableCell>
                    <TableCell>
                      {l.mode === "individual" ? <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" alignItems="center" data-mahallas>
                        {l.mahalla_ids.map((id) => <Chip key={id} size="small" label={mName.get(id) ?? `#${id}`}
                          onDelete={() => set(l.vehicle_id, { mahalla_ids: l.mahalla_ids.filter((x) => x !== id) })}
                          sx={{ bgcolor: (th) => alpha(th.palette.primary.main, 0.12), color: "primary.main", fontWeight: 600,
                            "& .MuiChip-deleteIcon": { color: "primary.main" } }} />)}
                        <Chip size="small" variant="outlined" clickable label={t("sch_add_mfy")} data-add-mfy
                          onClick={(e) => setPop({ el: e.currentTarget, vid: l.vehicle_id })} disabled={!mahallas.length} />
                      </Stack>
                        : <Typography variant="body2" color="text.secondary" sx={{ pt: 0.5 }}>
                          {l.mode === "legal" ? t("sch_legal_no_mahalla") : "—"}</Typography>}
                      {l.note && <Chip size="small" color="warning" variant="outlined" sx={{ mt: 0.5, maxWidth: "100%" }} data-note
                        label={t("sch_note", { text: l.note })} onDelete={() => set(l.vehicle_id, { note: null })} />}
                    </TableCell>
                    <TableCell>
                      <Select size="small" fullWidth value={l.mode} onChange={(e) => setMode(l.vehicle_id, e.target.value as Mode)} data-mode={l.mode}
                        renderValue={() => <Stack direction="row" spacing={1} alignItems="center">
                          <Box sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: st.color, flexShrink: 0 }} />
                          <Typography variant="body2" sx={{ color: st.color, fontWeight: 600 }} noWrap>{st.label}</Typography></Stack>}>
                        <MenuItem value="individual">{t("sch_mode_individual")}</MenuItem>
                        <MenuItem value="legal">{t("sch_mode_legal")}</MenuItem>
                        <MenuItem value="off">{t("sch_mode_off")}</MenuItem>
                      </Select>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </TableContainer>
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1 }}>{t("sch_changed_note")}</Typography>
      </>}
      {pop && popLine && <MahallaPicker anchor={pop.el} line={popLine} mahallas={mahallas} owners={owners} onClose={() => setPop(null)}
        onToggle={(id, on) => set(popLine.vehicle_id, { mahalla_ids: on ? [...popLine.mahalla_ids, id] : popLine.mahalla_ids.filter((x) => x !== id) })} />}
      {importing && <SvodkaDialog district={district} title={title} onClose={() => setImporting(false)}
        onDone={(days) => { setImporting(false); if (days.includes(day)) load(); }} />}
    </Paper>
  );
}

/** «+ MFY» oynasi: qidiruv va belgilash; o'ngda — shu kuni nechta mashinada («N ta» / «bo'sh»). */
function MahallaPicker({ anchor, line, mahallas, owners, onToggle, onClose }: {
  anchor: HTMLElement; line: Line; mahallas: { id: number; name: string }[]; owners: Map<number, string[]>;
  onToggle: (id: number, on: boolean) => void; onClose: () => void;
}) {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const shown = mahallas.filter((m) => m.name.toLowerCase().includes(q.trim().toLowerCase()));
  return (
    <Popover open anchorEl={anchor} onClose={onClose} anchorOrigin={{ vertical: "bottom", horizontal: "left" }}
      slotProps={{ paper: { sx: { width: 300, p: 1 } } }}>
      <TextField size="small" fullWidth autoFocus placeholder={t("search")} value={q} onChange={(e) => setQ(e.target.value)}
        InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
      <Box sx={{ maxHeight: 280, overflow: "auto", mt: 0.5 }} id="mfy-picker">
        {shown.map((m) => {
          const on = line.mahalla_ids.includes(m.id);
          const n = (owners.get(m.id) ?? []).length;
          return (
            <Box key={m.id} component="label" data-mfy={m.name} sx={{ display: "flex", alignItems: "center", gap: 1, px: 0.5, borderRadius: 1, cursor: "pointer",
              fontSize: 14, "&:hover": { bgcolor: "action.hover" } }}>
              <Checkbox size="small" checked={on} onChange={(e) => onToggle(m.id, e.target.checked)} sx={{ p: 0.5 }} />
              <span>{m.name}</span>
              <Typography variant="caption" color="text.secondary" sx={{ ml: "auto" }}>{n ? t("sch_n_trucks", { n }) : t("sch_free")}</Typography>
            </Box>
          );
        })}
        {!shown.length && <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>—</Typography>}
      </Box>
    </Popover>
  );
}

/** ТЕХ СВОДКА importi: fayl → tekshirish (har kun: qatorlar, topilmaganlar) → kunlarni tanlash → import. */
function SvodkaDialog({ district, title, onClose, onDone }: { district: number; title?: string; onClose: () => void; onDone: (days: string[]) => void }) {
  const { t, tErr } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<SvodkaPreview | null>(null);
  const [pick, setPick] = useState<Set<string>>(new Set());
  const [replace, setReplace] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const check = async (f: File) => {
    setFile(f); setPreview(null); setBusy(true);
    try {
      const p = await gpsApi.svodkaPreview(f, district);
      setPreview(p); setPick(new Set(p.days.filter((d) => !d.exists).map((d) => d.day)));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const run = async () => {
    if (!file || !pick.size) return;
    setBusy(true);
    try {
      const r = await gpsApi.svodkaApply(file, [...pick], replace, district);
      toast(t("svk_done", { n: r.written.length, s: r.skipped_existing.length }));
      onDone(r.written.map((w) => w.day));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const anyExisting = preview?.days.some((d) => d.exists && pick.has(d.day));
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>{t("svk_import")}{title ? ` — ${title}` : ""}</DialogTitle>
      <DialogContent>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("svk_hint")}</Typography>
        <Button component="label" variant="outlined" startIcon={<UploadIcon />} disabled={busy}>
          {file ? file.name : t("svk_pick_file")}
          <input hidden type="file" accept=".xlsx,.xlsm" onChange={(e) => { const f = e.target.files?.[0]; if (f) check(f); e.target.value = ""; }} />
        </Button>
        {busy && !preview && <CircularProgress size={22} sx={{ ml: 2 }} />}
        {preview && <Table size="small" sx={{ mt: 2 }} id="svodka-preview">
          <TableHead><TableRow>
            <TableCell padding="checkbox" /><TableCell>{t("sch_day")}</TableCell><TableCell>{t("svk_rows")}</TableCell>
            <TableCell>{t("svk_problems")}</TableCell><TableCell />
          </TableRow></TableHead>
          <TableBody>
            {preview.days.map((d) => {
              const probs = d.unknown_vehicles.length + d.unmatched_mahallas.length + d.unknown_drivers.length;
              return [
                <TableRow key={d.day} hover data-day={d.day}>
                  <TableCell padding="checkbox"><Checkbox size="small" checked={pick.has(d.day)}
                    onChange={(e) => setPick((s) => { const n = new Set(s); if (e.target.checked) n.add(d.day); else n.delete(d.day); return n; })} /></TableCell>
                  <TableCell>{d.day.split("-").reverse().join(".")}{d.exists && <Chip size="small" sx={{ ml: 1 }} label={t("svk_exists")} />}</TableCell>
                  <TableCell>{d.rows.length}</TableCell>
                  <TableCell>{probs ? <Chip size="small" color="warning" label={t("svk_problems_n", { n: probs })} /> : <Chip size="small" color="success" label="OK" />}</TableCell>
                  <TableCell align="right"><Button size="small" onClick={() => setOpen(open === d.day ? null : d.day)}>{t("svk_details")}</Button></TableCell>
                </TableRow>,
                open === d.day && <TableRow key={`${d.day}-x`}><TableCell colSpan={5} sx={{ bgcolor: "action.hover" }}>
                  {d.rows.map((r) => <Typography key={r.vehicle_id} variant="body2">
                    <b style={{ fontFamily: "ui-monospace, monospace" }}>{r.plate}</b> · {t(`svc_${r.service}`)}
                    {r.driver_name ? ` · ${r.driver_name}` : ""}{r.mahalla_names.length ? ` · ${r.mahalla_names.join(", ")}` : ""}
                    {r.mahallas && <Box component="span" sx={{ color: "warning.main" }}> · {t("sch_note", { text: r.mahallas })}</Box>}</Typography>)}
                  {d.unknown_vehicles.length > 0 && <Alert severity="warning" sx={{ mt: 1 }}>{t("svk_unknown_vehicles")}: {d.unknown_vehicles.join(", ")}</Alert>}
                  {d.unmatched_mahallas.length > 0 && <Alert severity="warning" sx={{ mt: 1 }}>{t("svk_unmatched_mahallas")}: {d.unmatched_mahallas.join(", ")}</Alert>}
                  {d.unknown_drivers.length > 0 && <Alert severity="info" sx={{ mt: 1 }}>{t("svk_unknown_drivers")}: {d.unknown_drivers.join(", ")}</Alert>}
                </TableCell></TableRow>,
              ];
            })}
          </TableBody>
        </Table>}
        {preview && anyExisting && <FormControlLabel sx={{ mt: 1 }} control={<Checkbox checked={replace} onChange={(e) => setReplace(e.target.checked)} />}
          label={t("svk_replace")} />}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t("cancel")}</Button>
        <Button variant="contained" disableElevation onClick={run} disabled={busy || !preview || !pick.size} id="svodka-apply">
          {t("svk_apply", { n: pick.size })}</Button>
      </DialogActions>
    </Dialog>
  );
}
