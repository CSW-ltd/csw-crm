import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Autocomplete, Box, Button, Checkbox, Chip, CircularProgress, Collapse, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, IconButton, MenuItem, Paper, Select, Stack, Table, TableBody, TableCell, TableHead, TableRow, TextField,
  Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import UploadIcon from "@mui/icons-material/UploadFile";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { ScheduleDay, ScheduleRow, SvodkaPreview } from "@/types";

const localDay = (offset = 0) => { const d = new Date(Date.now() + 5 * 3600_000 + offset * 86_400_000); return d.toISOString().slice(0, 10); };

/**
 * Kunlik ish jadvali (bitta tuman): mashina → haydovchi → xizmat turi → mahallalar (ro'yxatdan, faqat jismoniy xizmatda).
 * Mahalla bir nechta mashinaga biriktirilishi mumkin. Izoh — ro'yxatda topilmagan nomlar (ТЕХ СВОДКА importi / eski matn).
 */
export function ScheduleSection({ district, title }: { district: number; title?: string }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(localDay());
  const [data, setData] = useState<ScheduleDay | null>(null);
  const [rows, setRows] = useState<ScheduleRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [showFree, setShowFree] = useState(false);
  const [importing, setImporting] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const load = useCallback(async () => {
    try { const d = await gpsApi.schedule(day, district); setData(d); setRows(d.rows); } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { load(); }, [load]);

  const mahallas = data?.mahallas ?? [];
  const mName = useMemo(() => new Map(mahallas.map((m) => [m.id, m.name])), [mahallas]);
  const set = (i: number, patch: Partial<ScheduleRow>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const used = new Set(rows.map((r) => r.vehicle_id));
  const free = data?.vehicles.filter((v) => !used.has(v.id)) ?? [];
  const covered = new Set(rows.filter((r) => r.service === "individual").flatMap((r) => r.mahalla_ids));
  const unassigned = mahallas.filter((m) => !covered.has(m.id));
  const add = () => free[0] && setRows((rs) => [...rs, { vehicle_id: free[0].id, driver_id: null, service: "individual", mahallas: null, mahalla_ids: [] }]);
  const save = async () => {
    setBusy(true);
    try { setRows(await gpsApi.saveSchedule(rows, day, district)); toast(t("saved")); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const copy = async () => {
    setBusy(true);
    try { setRows(await gpsApi.copySchedule(localDay(-1), district)); toast(t("sch_copied")); } catch (e) { fail(e); } finally { setBusy(false); }
  };

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id={`schedule-${district}`} data-schedule>
      {title && <Typography variant="h6" sx={{ mb: 1.5 }}>{title}</Typography>}
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5} alignItems={{ sm: "center" }} sx={{ mb: 2 }}>
        <TextField size="small" type="date" label={t("sch_day")} value={day} onChange={(e) => setDay(e.target.value)} InputLabelProps={{ shrink: true }} />
        <Typography variant="body2" color="text.secondary" sx={{ flex: 1 }}>{t("sch_hint")}</Typography>
        <Button startIcon={<UploadIcon />} onClick={() => setImporting(true)} data-svodka-import>{t("svk_import")}</Button>
        {day === localDay() && <Button id={`sch-copy-${district}`} onClick={copy} disabled={busy}>{t("sch_copy_yesterday")}</Button>}
      </Stack>
      {data && mahallas.length > 0 && <Box sx={{ mb: 1.5 }}>
        <Chip size="small" clickable data-unassigned={unassigned.length} onClick={() => setShowFree((v) => !v)}
          color={unassigned.length ? "warning" : "success"} variant="outlined"
          label={unassigned.length ? t("sch_unassigned", { n: unassigned.length, total: mahallas.length }) : t("sch_all_assigned")} />
        <Collapse in={showFree && unassigned.length > 0}>
          <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>{unassigned.map((m) => m.name).join(", ")}</Typography>
        </Collapse>
      </Box>}
      {data && mahallas.length === 0 && <Alert severity="info" sx={{ mb: 1.5 }}>{t("sch_no_mahalla_list")}</Alert>}
      {!data ? <CircularProgress size={24} /> : <Stack spacing={1}>
        {rows.length === 0 && <Alert severity="info">{t("sch_empty")}</Alert>}
        {rows.map((r, i) => (
          <Box key={i} data-sch-row={i} sx={{ display: "grid", gap: 1, alignItems: "start",
            gridTemplateColumns: { xs: "1fr 1fr", md: "150px 200px 130px 1fr 40px" } }}>
            <Select size="small" value={r.vehicle_id} onChange={(e) => set(i, { vehicle_id: Number(e.target.value) })}>
              {data.vehicles.filter((v) => v.id === r.vehicle_id || !used.has(v.id)).map((v) =>
                <MenuItem key={v.id} value={v.id}>{v.plate}</MenuItem>)}
            </Select>
            <Select size="small" displayEmpty value={r.driver_id ?? ""} onChange={(e) => set(i, { driver_id: e.target.value === "" ? null : Number(e.target.value) })}>
              <MenuItem value="">{t("sch_no_driver")}</MenuItem>
              {data.drivers.map((d) => <MenuItem key={d.id} value={d.id}
                disabled={rows.some((x, j) => j !== i && x.driver_id === d.id)}>{d.full_name}</MenuItem>)}
            </Select>
            <Select size="small" value={r.service} onChange={(e) => {
              const service = e.target.value as ScheduleRow["service"];
              set(i, service === "legal" ? { service, mahalla_ids: [] } : { service });  // yuridik mashinaga mahalla biriktirilmaydi
            }}>
              <MenuItem value="legal">{t("svc_legal")}</MenuItem>
              <MenuItem value="individual">{t("svc_individual")}</MenuItem>
            </Select>
            <Box sx={{ gridColumn: { xs: "1 / -1", md: "auto" }, minWidth: 0 }}>
              {r.service === "individual" ? <Autocomplete multiple size="small" disableCloseOnSelect options={mahallas.map((m) => m.id)}
                value={r.mahalla_ids} onChange={(_, v) => set(i, { mahalla_ids: v })} getOptionLabel={(id) => mName.get(id) ?? `#${id}`}
                noOptionsText={t("sch_no_mahalla_list")} data-mahallas
                renderOption={(props, id, { selected }) => { const { key, ...rest } = props as typeof props & { key: string };
                  return <li key={key} {...rest}><Checkbox size="small" checked={selected} sx={{ mr: 1 }} />{mName.get(id)}
                    {!covered.has(id) || r.mahalla_ids.includes(id) ? null
                      : <Typography variant="caption" color="text.secondary" sx={{ ml: 1 }}>{t("sch_also_other")}</Typography>}</li>; }}
                renderInput={(p) => <TextField {...p} placeholder={r.mahalla_ids.length ? "" : t("sch_pick_mahallas")} />} />
                : <Typography variant="body2" color="text.secondary" sx={{ pt: 1 }}>{t("sch_legal_no_mahalla")}</Typography>}
              {r.mahallas && <Chip size="small" color="warning" variant="outlined" sx={{ mt: 0.5, maxWidth: "100%" }} data-note
                label={t("sch_note", { text: r.mahallas })} onDelete={() => set(i, { mahallas: null })} />}
            </Box>
            <IconButton aria-label={t("delete")} onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}><DeleteIcon /></IconButton>
          </Box>
        ))}
        <Stack direction="row" spacing={1} sx={{ pt: 1 }}>
          <Button startIcon={<AddIcon />} onClick={add} disabled={!free.length}>{t("sch_add")}</Button>
          <Box sx={{ flex: 1 }} />
          <Button id={`sch-save-${district}`} variant="contained" disableElevation onClick={save} disabled={busy}>{t("save")}</Button>
        </Stack>
      </Stack>}
      {importing && <SvodkaDialog district={district} title={title} onClose={() => setImporting(false)}
        onDone={(days) => { setImporting(false); if (days.includes(day)) load(); }} />}
    </Paper>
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
                    {r.mahallas && <span style={{ color: "#ed6c02" }}> · {t("sch_note", { text: r.mahallas })}</span>}</Typography>)}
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
