/** To'xtagan texnikani kiritish (T1 / T1b, 2026-12-25): «Ro'yxatdan» — CRM'dagi mashina; «Yangi (GPS'da yo'q)» — SmartGPS / Wialon'da umuman
 * yo'q texnika: raqam, tuman va turgan joyi majburiy, sana noma'lum bo'lishi mumkin. Raqam CRM'da bo'lsa — o'sha mashinaga o'tkaziladi. */
import { useEffect, useState } from "react";
import { Alert, Autocomplete, Box, Button, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Stack, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { firmsApi, gpsApi } from "@/api/endpoints";
import { errorCode, errorDetails, errorMessage } from "@/api/client";
import { todayIso } from "@/components/PeriodFilter";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { FirmList, IdleList } from "@/types";

export type IdlePick = { id: number; plate: string; district: string | null; no_gps: boolean; date: string; place: string; had: boolean };
type Opt = IdleList["options"][number];

export function IdleAdd({ start, options, district, onClose, onSaved }: { start: IdlePick | null; options: Opt[]; district?: number; onClose: () => void; onSaved: () => Promise<unknown> }) {
  const { t, tErr } = useI18n();
  const [mode, setMode] = useState<"list" | "new">("list");
  const [pick, setPick] = useState<Opt | null>(start);
  const [date, setDate] = useState(start?.date ?? "");
  const [place, setPlace] = useState(start?.place ?? "");
  const [plate, setPlate] = useState("");
  const [model, setModel] = useState("");
  const [dist, setDist] = useState<number | "">(district ?? "");
  const [firm, setFirm] = useState<number | "">("");
  const [dists, setDists] = useState<{ id: number; name: string }[]>([]);
  const [firms, setFirms] = useState<FirmList["items"]>([]);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const isNew = mode === "new", noGps = isNew || !!start?.no_gps;
  useEffect(() => {
    if (start) return;
    gpsApi.districts().then(setDists).catch(() => setDists([]));
    firmsApi.list().then((r) => setFirms(r.items)).catch(() => setFirms([]));
  }, [start]);
  const ready = isNew ? plate.trim().length >= 4 && dist !== "" && !!place.trim() : !!pick && (noGps ? !!place.trim() : !!date);
  const save = async (next: boolean, clear = false) => {
    setBusy(true);
    try {
      if (isNew) await gpsApi.idleCreate({ plate: plate.trim(), district_id: Number(dist), model: model.trim() || null, firm_id: firm === "" ? null : firm, stopped: date || null, place: place.trim() });
      else await gpsApi.idleSave(pick!.id, clear ? null : date || null, clear ? null : place.trim() || null);
      toast(t("saved"));
      if (next) { setPlate(""); setModel(""); setDate(""); setPlace(""); setNote(""); }  // tuman va firma qoladi
      else onClose();
      await onSaved();
    } catch (e) {
      const x = errorCode(e) === "idle_plate_exists" ? errorDetails(e) : undefined;
      if (x?.active) {  // CRM'da bor — dublikat o'rniga o'sha mashinaga sana kiritiladi
        setPick({ id: Number(x.vehicle_id), plate: String(x.plate), district: x.district ? String(x.district) : null });
        setMode("list");
        setNote(t("iv_exists", { plate: String(x.plate), d: String(x.district ?? "—") }));
      } else toast(tErr(errorCode(e), errorMessage(e)), "error");
    } finally { setBusy(false); }
  };
  return <Dialog open onClose={onClose} fullWidth maxWidth="xs" id="iv-form"><DialogTitle>{t("iv_add")}</DialogTitle><DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
    {!start && <ToggleButtonGroup exclusive fullWidth size="small" value={mode} onChange={(_, m) => { if (m) { setMode(m); setNote(""); } }}>
      <ToggleButton value="list" data-iv-mode="list">{t("iv_m_list")}</ToggleButton><ToggleButton value="new" data-iv-mode="new">{t("iv_m_new")}</ToggleButton></ToggleButtonGroup>}
    {note && <Alert severity="warning">{note}</Alert>}
    {isNew ? <>
      <TextField required label={t("bk_t_vehicle")} value={plate} onChange={(e) => setPlate(e.target.value.toUpperCase())} inputProps={{ maxLength: 20 }} />
      <TextField required select label={t("district")} value={dist} onChange={(e) => setDist(Number(e.target.value))}>{dists.map((x) => <MenuItem key={x.id} value={x.id}>{x.name}</MenuItem>)}</TextField>
      <TextField label={t("iv_model")} value={model} onChange={(e) => setModel(e.target.value)} inputProps={{ maxLength: 80 }} />
      <TextField select label={t("iv_firm")} value={firm} onChange={(e) => setFirm(e.target.value === "" ? "" : Number(e.target.value))}>
        <MenuItem value="">—</MenuItem>{firms.map((x) => <MenuItem key={x.id} value={x.id}>{x.name}</MenuItem>)}</TextField>
    </> : <Autocomplete disabled={!!start} options={options} getOptionLabel={(o) => `${o.plate} · ${o.district ?? "—"}`} getOptionKey={(o) => o.id} isOptionEqualToValue={(a, b) => a.id === b.id}
      value={pick} onChange={(_, o) => setPick(o)} renderInput={(p) => <TextField {...p} label={t("bk_t_vehicle")} />} />}
    <TextField type="date" label={t("tex_c_since")} value={date} onChange={(e) => setDate(e.target.value)} InputLabelProps={{ shrink: true }} inputProps={{ max: todayIso() }} helperText={noGps ? t("iv_date_hint") : undefined} />
    <TextField required={noGps} label={t("iv_place")} value={place} onChange={(e) => setPlace(e.target.value)} inputProps={{ maxLength: 200 }} helperText={t(noGps ? "iv_place_req" : "iv_place_hint")} />
    <Typography variant="body2" color="text.secondary">{t(noGps ? "iv_rule_nogps" : "iv_rule")}</Typography>
  </Stack></DialogContent><DialogActions>
    {start?.had && !noGps && <Button color="error" disabled={busy} onClick={() => save(false, true)}>{t("tex_idle_clear")}</Button>}
    <Box sx={{ flex: 1 }} /><Button onClick={onClose}>{t("cancel")}</Button>
    {isNew && <Button disabled={busy || !ready} onClick={() => save(true)} data-action="iv-next">{t("iv_next")}</Button>}
    <Button variant="contained" disableElevation disabled={busy || !ready} onClick={() => save(false)} data-action="iv-save">{t("save")}</Button></DialogActions></Dialog>;
}
