/** «To'xtab qolgan texnika» (T1, 2026-12-25) — GPS rol rahbari oynasi: barcha tumanlarda yurmayotgan mashinalar, necha kundan beri, joyi,
 * firmasi; to'xtagan sana va joyini qo'lda kiritish. Server: services/gps/idle_view.py. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Autocomplete, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, TextField, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { usePageSize } from "@/components/Pager";
import { todayIso } from "@/components/PeriodFilter";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { IdleList } from "@/types";
import { IdleNote, idleDays, isInactive } from "./IdleNote";

type View = "off" | "signal" | "unknown" | "all";
type Form = { id: number | null; date: string; place: string; had: boolean };
const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");

export function IdleVehicles({ district }: { district?: number }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [d, setD] = useState<IdleList | null>(null);
  const [view, setView] = useState<View>("off");
  const [form, setForm] = useState<Form | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => gpsApi.idleList(district).then(setD).catch(fail), [district, fail]);
  useEffect(() => { setD(null); load(); }, [load]);
  const by = useMemo(() => {
    const r = d?.rows ?? [];
    return { off: r.filter(isInactive), signal: r.filter((x) => x.place.no_signal), unknown: r.filter((x) => x.days == null), all: r };
  }, [d]);
  const l = useList(d ? by[view] : null, { cols: { plate: (r) => r.plate, district: (r) => r.district, since: (r) => r.since, days: (r) => r.days, firm: (r) => r.place.firm ?? null },
    text: (r) => [r.plate, r.model, r.district, r.place.mahalla, r.place.note, r.place.firm], reset: `${view}|${district ?? ""}` });
  const size = usePageSize();
  const save = async (stopped: string | null) => {
    if (!form?.id) return;
    setBusy(true);
    try { await gpsApi.idleSave(form.id, stopped, stopped ? form.place.trim() || null : null); toast(t("saved")); setForm(null); await load(); }
    catch (e) { fail(e); } finally { setBusy(false); }
  };
  if (!d) return <CircularProgress size={24} />;
  return <Stack spacing={1.5} id="idle-vehicles">
    <Alert severity="info">{t("iv_hint", { n: d.inactive_days })}</Alert>
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      {(["off", "signal", "unknown", "all"] as View[]).map((v) => <Chip key={v} clickable data-iv={v} color={view === v ? "primary" : "default"} variant={view === v ? "filled" : "outlined"}
        label={`${t(`iv_${v}` as MessageKey)} · ${by[v].length}`} onClick={() => setView(v)} />)}
      <Box sx={{ flex: 1 }} />
      {l.search}
      <Button variant="contained" disableElevation startIcon={<AddIcon />} id="iv-add" onClick={() => setForm({ id: null, date: "", place: "", had: false })}>{t("iv_add")}</Button>
    </Stack>
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <XTable id="iv-table"><thead><tr><XTh w={40}>№</XTh><XTh><SortLabel s={l.s} k="plate">{t("bk_t_vehicle")}</SortLabel></XTh><XTh><SortLabel s={l.s} k="district">{t("district")}</SortLabel></XTh>
        <XTh num><SortLabel s={l.s} k="since">{t("tex_c_since")}</SortLabel></XTh><XTh num><SortLabel s={l.s} k="days">{t("tex_c_days")}</SortLabel></XTh>
        <XTh>{t("tx_place")}</XTh><XTh><SortLabel s={l.s} k="firm">{t("iv_firm")}</SortLabel></XTh><XTh w={110} /></tr></thead>
        <tbody>{l.rows.map((r, i) => <tr key={r.vehicle_id} data-veh={r.plate}>
          <XTd num>{l.page * size + i + 1}</XTd>
          <XTd><Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 14 }}>{r.plate}</Typography>
            <Typography variant="caption" color="text.secondary">{[r.model, r.no_gps ? t("tex_no_gps") : null].filter(Boolean).join(" · ")}</Typography></XTd>
          <XTd>{r.district ?? "—"}</XTd><XTd num>{r.since ? dmy(r.since) : t("tex_no_history")}</XTd>
          <XTd num sx={{ color: "error.main", fontWeight: 700 }}>{idleDays(r, "—")}</XTd>
          <XTd><IdleNote idle={r} p={{ ...r.place, firm: null }} /></XTd><XTd>{r.place.firm ?? "—"}</XTd>
          <XTd><Button size="small" data-action="iv-edit" onClick={() => setForm({ id: r.vehicle_id, date: r.manual ? r.since ?? "" : "", place: r.place.note ?? "", had: r.manual || !!r.place.note })}>{t("iv_enter")}</Button></XTd>
        </tr>)}
        {!l.shown.length && <tr><XTd cs={8} sx={{ color: "text.secondary", textAlign: "center" }}>{t("wk_empty")}</XTd></tr>}</tbody></XTable>
      {l.pager}
    </Paper>
    {form && <Dialog open onClose={() => setForm(null)} fullWidth maxWidth="xs" id="iv-form"><DialogTitle>{t("iv_add")}</DialogTitle><DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
      <Autocomplete options={d.options} getOptionLabel={(o) => `${o.plate} · ${o.district ?? "—"}`} getOptionKey={(o) => o.id} isOptionEqualToValue={(a, b) => a.id === b.id}
        value={d.options.find((o) => o.id === form.id) ?? null} onChange={(_, o) => setForm({ ...form, id: o?.id ?? null })} renderInput={(p) => <TextField {...p} label={t("bk_t_vehicle")} />} />
      <TextField type="date" label={t("tex_c_since")} value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} InputLabelProps={{ shrink: true }} inputProps={{ max: todayIso() }} />
      <TextField label={t("iv_place")} value={form.place} onChange={(e) => setForm({ ...form, place: e.target.value })} inputProps={{ maxLength: 200 }} helperText={t("iv_place_hint")} />
      <Typography variant="body2" color="text.secondary">{t("iv_rule")}</Typography>
    </Stack></DialogContent><DialogActions>
      {form.had && <Button color="error" disabled={busy} onClick={() => save(null)}>{t("tex_idle_clear")}</Button>}
      <Box sx={{ flex: 1 }} /><Button onClick={() => setForm(null)}>{t("cancel")}</Button>
      <Button variant="contained" disableElevation disabled={busy || !form.id || !form.date} onClick={() => save(form.date)} data-action="iv-save">{t("save")}</Button></DialogActions></Dialog>}
  </Stack>;
}
