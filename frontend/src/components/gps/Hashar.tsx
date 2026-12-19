/** Hashar — bir kunlik yordam (qaror 2026-12-19). Qabul qiluvchi tuman dispetcheri viloyatdagi boshqa tuman texnikasini bugun / ertaga
 * uchun so'raydi (mahallalar, МСП / konteynerlar bilan); egasi tuman dispetcheri «Beraman» / «Rad etish». GPS rol rahbari kiritsa —
 * darhol beriladi, o'tgan kun (15 kungacha) ham. Qamrov — qabul qiluvchida, texnika va yo'l varaqasi — egasida. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Autocomplete, Box, Button, Chip, Dialog, DialogActions, DialogContent, DialogTitle, MenuItem, Paper, Stack, Table, TableBody,
  TableCell, TableContainer, TableHead, TableRow, TextField, ToggleButton, ToggleButtonGroup, Typography } from "@mui/material";
import { hasharApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { HasharItem, HasharList, HasharOptions, HasharStatus } from "@/types";

const localDay = (offset = 0) => new Date(Date.now() + 5 * 3600_000 + offset * 86_400_000).toISOString().slice(0, 10);
const dmy = (iso: string) => iso.split("-").reverse().join(".");
const MIN = 10;
const COLOR: Record<HasharStatus, "warning" | "success" | "error" | "default"> = { requested: "warning", approved: "success", rejected: "error",
  expired: "default", cancelled: "default" };
type Act = { item: HasharItem; act: "approve" | "reject" | "cancel" };

export function Hashar({ district, canEdit }: { district?: number; canEdit: boolean }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [list, setList] = useState<HasharList | null>(null);
  const [bump, setBump] = useState(0);
  const [day, setDay] = useState(localDay(1));
  const [opt, setOpt] = useState<HasharOptions | null>(null);
  const [from, setFrom] = useState<number | "">("");
  const [vehicle, setVehicle] = useState<number | null>(null);
  const [mids, setMids] = useState<number[]>([]);
  const [oids, setOids] = useState<number[]>([]);
  const [note, setNote] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [act, setAct] = useState<Act | null>(null);
  const [actNote, setActNote] = useState("");

  useEffect(() => { hasharApi.list(district).then(setList).catch(fail); }, [district, bump, fail]);
  useEffect(() => {
    setVehicle(null); setOpt(null);
    if (!district || !canEdit) return;
    hasharApi.options(day, district).then(setOpt).catch(fail);
  }, [day, district, canEdit, bump, fail]);

  const head = !!list?.can_head;
  const vs = useMemo(() => (opt?.vehicles ?? []).filter((v) => from === "" || v.district_id === from), [opt, from]);
  const dName = useMemo(() => new Map((opt?.districts ?? []).map((d) => [d.id, d.name])), [opt]);
  const veh = opt?.vehicles.find((v) => v.id === vehicle) ?? null;
  const past = day < localDay();
  const needReason = head && (past || (!!veh?.planned && day <= localDay()));
  const ok = !!vehicle && (mids.length > 0 || oids.length > 0) && (!needReason || reason.trim().length >= MIN);

  const send = async () => {
    if (!district || !vehicle) return;
    setBusy(true);
    try {
      const r = await hasharApi.request({ day, to_district_id: district, vehicle_id: vehicle, mahalla_ids: mids, object_ids: oids,
        note: note.trim() || undefined, reason: reason.trim() || undefined });
      toast(t(r.status === "approved" ? "hz_done_given" : "hz_done_sent"));
      setMids([]); setOids([]); setNote(""); setReason(""); setBump((x) => x + 1);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const decide = async () => {
    if (!act) return;
    setBusy(true);
    try {
      await hasharApi.decide(act.item.id, act.act, actNote.trim() || undefined);
      toast(t("saved")); setAct(null); setActNote(""); setBump((x) => x + 1);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const actMin = act && (act.act === "reject" || (act.act === "cancel" && act.item.status === "approved" && act.item.day <= localDay())) ? MIN : 0;

  const table = (rows: HasharItem[], side: "in" | "out", id: string) => <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
    <Table size="small" id={id}>
      <TableHead><TableRow sx={{ "& th": { fontWeight: 700 } }}>
        <TableCell>{t("hz_col_day")}</TableCell><TableCell>{t("plate")}</TableCell><TableCell>{t("hz_col_route")}</TableCell>
        <TableCell>{t("hz_col_work")}</TableCell><TableCell>{t("hz_col_status")}</TableCell><TableCell align="right" /></TableRow></TableHead>
      <TableBody>{rows.map((h) => <TableRow key={h.id} data-hashar={h.id}>
        <TableCell sx={{ whiteSpace: "nowrap" }}>{dmy(h.day)}</TableCell>
        <TableCell sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, whiteSpace: "nowrap" }}>{h.plate}</TableCell>
        <TableCell sx={{ whiteSpace: "nowrap" }}>{h.from} → {h.to}</TableCell>
        <TableCell><Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap">
          {h.mahallas.map((m) => <Chip key={m} size="small" label={m} />)}
          {h.objects.map((o) => <Chip key={o} size="small" variant="outlined" label={o} />)}</Stack>
          {h.note && <Typography variant="caption" color="text.secondary" component="div">{h.note}</Typography>}</TableCell>
        <TableCell><Chip size="small" color={COLOR[h.status]} label={t(`hz_st_${h.status}` as MessageKey)} />
          <Typography variant="caption" color="text.secondary" component="div">
            {h.requested_by}{h.decided_by ? ` · ${h.decided_by}` : ""}</Typography>
          {h.decision_note && <Typography variant="caption" component="div">{h.decision_note}</Typography>}</TableCell>
        <TableCell align="right" sx={{ whiteSpace: "nowrap" }}>{canEdit && <>
          {side === "in" && h.status === "requested" && <>
            <Button size="small" variant="contained" disableElevation data-hz-approve onClick={() => setAct({ item: h, act: "approve" })}>{t("hz_give")}</Button>
            <Button size="small" color="error" data-hz-reject onClick={() => setAct({ item: h, act: "reject" })}>{t("hz_reject")}</Button></>}
          {(h.status === "approved" || (side === "out" && h.status === "requested")) &&
            <Button size="small" color="inherit" data-hz-cancel onClick={() => setAct({ item: h, act: "cancel" })}>{t("hz_cancel")}</Button>}
        </>}</TableCell>
      </TableRow>)}
      {!rows.length && <TableRow><TableCell colSpan={6}><Typography variant="body2" color="text.secondary">{t("hz_empty")}</Typography></TableCell></TableRow>}
      </TableBody>
    </Table></TableContainer>;

  return <Stack spacing={2} id="hashar" sx={{ maxWidth: 1400 }}>
    <Typography variant="h6">{t("hz_title")}</Typography>
    <Typography variant="body2" color="text.secondary">{t("hz_hint")}</Typography>
    {canEdit && !district && <Alert severity="info">{t("gr_pick_district")}</Alert>}
    {canEdit && district && <Paper variant="outlined" sx={{ p: 2 }} id="hashar-new">
      <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 1.5 }}>{t("hz_new")}</Typography>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="center" sx={{ mb: 1.5 }}>
        <ToggleButtonGroup size="small" exclusive value={day === localDay() ? "t" : day === localDay(1) ? "m" : "x"}
          onChange={(_, v) => v && v !== "x" && setDay(localDay(v === "t" ? 0 : 1))}>
          <ToggleButton value="t" id="hz-today">{t("hz_today")}</ToggleButton><ToggleButton value="m" id="hz-tomorrow">{t("hz_tomorrow")}</ToggleButton>
        </ToggleButtonGroup>
        {head && <TextField size="small" type="date" label={t("sch_day")} value={day} onChange={(e) => e.target.value && setDay(e.target.value)}
          InputLabelProps={{ shrink: true }} inputProps={{ min: localDay(-15), max: localDay(1) }} sx={{ width: 170 }} id="hz-day" />}
        <TextField size="small" select label={t("hz_owner")} value={from} sx={{ minWidth: 200 }} id="hz-from"
          onChange={(e) => { setFrom(e.target.value === "" ? "" : Number(e.target.value)); setVehicle(null); }}>
          <MenuItem value="">{t("all")}</MenuItem>{(opt?.districts ?? []).map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}</TextField>
        <Autocomplete size="small" sx={{ minWidth: 300 }} options={vs} value={veh} id="hz-vehicle"
          onChange={(_, v) => setVehicle(v?.id ?? null)} getOptionLabel={(v) => `${v.plate} · ${dName.get(v.district_id) ?? ""}`}
          getOptionDisabled={(v) => v.repair || !!v.hashar}
          renderOption={(props, v) => <li {...props} key={v.id}><Box>
            <Typography variant="body2" sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700 }}>{v.plate}</Typography>
            <Typography variant="caption" color="text.secondary">{dName.get(v.district_id)}{v.gps_name ? ` · ${v.gps_name}` : ""}
              {v.repair ? ` · ${t("gr_st_repair")}` : v.hashar ? ` · ${t("hz_busy")}` : v.planned ? ` · ${t("hz_planned")}` : ""}</Typography></Box></li>}
          renderInput={(p) => <TextField {...p} label={t("hz_vehicle")} />} />
      </Stack>
      {veh?.planned && <Alert severity="info" sx={{ mb: 1.5 }}>{t("hz_planned_hint")}</Alert>}
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
        <Autocomplete multiple size="small" sx={{ minWidth: 320, flex: 1 }} options={opt?.mahallas ?? []} id="hz-mahallas"
          value={(opt?.mahallas ?? []).filter((m) => mids.includes(m.id))} onChange={(_, v) => setMids(v.map((m) => m.id))}
          getOptionLabel={(m) => m.name} renderInput={(p) => <TextField {...p} label={t("sch_col_mahallas")} />} />
        <Autocomplete multiple size="small" sx={{ minWidth: 320, flex: 1 }} options={opt?.objects ?? []} id="hz-objects"
          value={(opt?.objects ?? []).filter((o) => oids.includes(o.id))} onChange={(_, v) => setOids(v.map((o) => o.id))}
          getOptionLabel={(o) => `${o.kind === "msp" ? "МСП" : t("obj_kind_kon")} · ${o.name}`} renderInput={(p) => <TextField {...p} label={t("hz_objects")} />} />
      </Stack>
      <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" alignItems="flex-start">
        <TextField size="small" label={t("hz_note")} value={note} onChange={(e) => setNote(e.target.value)} inputProps={{ maxLength: 500 }}
          sx={{ minWidth: 320, flex: 1 }} id="hz-note" />
        {needReason && <TextField size="small" label={t("hz_reason")} value={reason} onChange={(e) => setReason(e.target.value)}
          error={reason.trim().length < MIN} helperText={t("gr_reason_min", { n: Math.max(0, MIN - reason.trim().length) })}
          inputProps={{ maxLength: 1000 }} sx={{ minWidth: 320, flex: 1 }} id="hz-reason" />}
        <Button variant="contained" disableElevation disabled={busy || !ok} onClick={send} id="hz-send">{t(head ? "hz_send_head" : "hz_send")}</Button>
      </Stack>
    </Paper>}
    {list && <>
      {!head && <Box>
        <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 1 }}>{t("hz_incoming")}{list.pending ? ` (${list.pending})` : ""}</Typography>
        {table(list.incoming, "in", "hashar-incoming")}</Box>}
      <Box>
        <Typography variant="subtitle1" fontWeight={700} sx={{ mb: 1 }}>{t(head ? "hz_all" : "hz_outgoing")}</Typography>
        {table(list.outgoing, head ? "in" : "out", "hashar-outgoing")}</Box>
    </>}
    <Dialog open={!!act} onClose={() => !busy && setAct(null)} fullWidth maxWidth="sm">
      {act && <><DialogTitle>{t(`hz_${act.act === "approve" ? "give" : act.act}` as MessageKey)}: {act.item.plate} · {dmy(act.item.day)}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t(`hz_${act.act}_hint` as MessageKey)}</Typography>
          <TextField autoFocus fullWidth multiline minRows={2} value={actNote} onChange={(e) => setActNote(e.target.value)} id="hz-act-note"
            label={t(actMin ? "hz_reason" : "hz_note_opt")} inputProps={{ maxLength: 1000 }}
            helperText={actMin ? t("gr_reason_min", { n: Math.max(0, actMin - actNote.trim().length) }) : undefined} />
        </DialogContent>
        <DialogActions><Button onClick={() => setAct(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation color={act.act === "approve" ? "primary" : "error"} id="hz-act-ok"
            disabled={busy || actNote.trim().length < actMin} onClick={decide}>{t("save")}</Button></DialogActions></>}
    </Dialog>
  </Stack>;
}
