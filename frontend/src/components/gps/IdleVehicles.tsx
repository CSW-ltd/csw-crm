/** «To'xtab qolgan texnika» (T1, 2026-12-25) — «Mening mashinalarim» ichidagi tab (GPS rol rahbari / admin; ro'yxatni MyFleet yuklaydi): barcha tumanlarda yurmayotgan mashinalar, necha kundan beri, joyi,
 * firmasi; to'xtagan sana va joyini qo'lda kiritish. Server: services/gps/idle_view.py. */
import { useCallback, useMemo, useState } from "react";
import { IdleAdd, type IdlePick } from "./IdleAdd";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Paper, Stack, TextField, Typography } from "@mui/material";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import AddIcon from "@mui/icons-material/Add";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { usePageSize } from "@/components/Pager";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { IdleList } from "@/types";
import { IdleNote, idleDays, isInactive } from "./IdleNote";

export type IdleViewKey = "off" | "signal" | "unknown" | "nogps" | "all";
const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");

/** Ko'rinishlar bo'yicha bo'linishi — tepadagi kartochka va tab filtrlari bir xil sonni ko'rsatadi. */
export function idleGroups(d: IdleList | null) {
  const r = d?.rows ?? [];
  return { off: r.filter(isInactive), signal: r.filter((x) => x.place.no_signal), unknown: r.filter((x) => x.days == null), nogps: r.filter((x) => x.no_gps), all: r };
}

export function IdleVehicles({ district, d, load, view, setView, adding, onAdding }: { district?: number; d: IdleList | null; load: () => Promise<unknown>;
  view: IdleViewKey; setView: (v: IdleViewKey) => void; adding: boolean; onAdding: (v: boolean) => void }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [form, setForm] = useState<IdlePick | null>(null);
  const [del, setDel] = useState<{ id: number; plate: string; note: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const by = useMemo(() => idleGroups(d), [d]);
  const l = useList(d ? by[view] : null, { cols: { plate: (r) => r.plate, district: (r) => r.district, since: (r) => r.since, days: (r) => r.days, firm: (r) => r.place.firm ?? null },
    text: (r) => [r.plate, r.model, r.district, r.place.mahalla, r.place.note, r.place.firm], reset: `${view}|${district ?? ""}` });
  const size = usePageSize();
  const remove = async () => {
    if (!del) return;
    setBusy(true);
    try { await gpsApi.idleRemove(del.id, del.note.trim()); toast(t("saved")); setDel(null); await load(); }
    catch (e) { fail(e); } finally { setBusy(false); }
  };
  if (!d) return <CircularProgress size={24} />;
  return <Stack spacing={1.5} id="idle-vehicles">
    <Alert severity="info">{t("iv_hint", { n: d.inactive_days })}</Alert>
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      {(["off", "signal", "unknown", "nogps", "all"] as IdleViewKey[]).map((v) => <Chip key={v} clickable data-iv={v} color={view === v ? "primary" : "default"} variant={view === v ? "filled" : "outlined"}
        label={`${t(`iv_${v}` as MessageKey)} · ${by[v].length}`} onClick={() => setView(v)} />)}
      <Box sx={{ flex: 1 }} />
      {l.search}
      <Button variant="contained" disableElevation startIcon={<AddIcon />} id="iv-add" onClick={() => onAdding(true)}>{t("iv_add")}</Button>
    </Stack>
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      <XTable id="iv-table"><thead><tr><XTh w={40}>№</XTh><XTh><SortLabel s={l.s} k="plate">{t("bk_t_vehicle")}</SortLabel></XTh><XTh><SortLabel s={l.s} k="district">{t("district")}</SortLabel></XTh>
        <XTh num><SortLabel s={l.s} k="since">{t("tex_c_since")}</SortLabel></XTh><XTh num><SortLabel s={l.s} k="days">{t("tex_c_days")}</SortLabel></XTh>
        <XTh>{t("tx_place")}</XTh><XTh><SortLabel s={l.s} k="firm">{t("iv_firm")}</SortLabel></XTh><XTh w={110} /></tr></thead>
        <tbody>{l.rows.map((r, i) => <tr key={r.vehicle_id} data-veh={r.plate}>
          <XTd num>{l.page * size + i + 1}</XTd>
          <XTd><Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, fontSize: 14 }}>{r.plate}</Typography>
            <Typography variant="caption" color="text.secondary">{r.model}</Typography></XTd>
          <XTd>{r.district ?? "—"}</XTd><XTd num>{r.since ? dmy(r.since) : t("tex_no_history")}</XTd>
          <XTd num sx={{ color: "error.main", fontWeight: 700 }}>{idleDays(r, "—")}</XTd>
          <XTd><IdleNote idle={r} p={{ ...r.place, firm: null }} /></XTd><XTd>{r.place.firm ?? "—"}</XTd>
          <XTd><Button size="small" data-action="iv-edit" onClick={() => setForm({ id: r.vehicle_id, plate: r.plate, district: r.district, no_gps: r.no_gps, date: r.manual ? r.since ?? "" : "", place: r.place.note ?? "", had: r.manual || !!r.place.note })}>{t("iv_enter")}</Button>
            {r.no_gps && <IconButton size="small" color="error" data-action="iv-del" aria-label={t("iv_remove")} title={t("iv_remove")} onClick={() => setDel({ id: r.vehicle_id, plate: r.plate, note: "" })}><DeleteIcon fontSize="small" /></IconButton>}</XTd>
        </tr>)}
        {!l.shown.length && <tr><XTd cs={8} sx={{ color: "text.secondary", textAlign: "center" }}>{t("wk_empty")}</XTd></tr>}</tbody></XTable>
      {l.pager}
    </Paper>
    {(form || adding) && <IdleAdd start={form} options={d.options} district={district} onClose={() => { setForm(null); onAdding(false); }} onSaved={load} />}
    {del && <Dialog open onClose={() => setDel(null)} fullWidth maxWidth="xs" id="iv-del"><DialogTitle>{t("iv_remove")}: {del.plate}</DialogTitle><DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
      <Typography variant="body2" color="text.secondary">{t("iv_remove_hint")}</Typography>
      <TextField autoFocus multiline minRows={2} label={t("iv_note")} value={del.note} onChange={(e) => setDel({ ...del, note: e.target.value })} inputProps={{ maxLength: 1000 }} />
    </Stack></DialogContent><DialogActions><Button onClick={() => setDel(null)}>{t("cancel")}</Button>
      <Button variant="contained" color="error" disableElevation disabled={busy || del.note.trim().length < 10} onClick={remove}>{t("iv_remove")}</Button></DialogActions></Dialog>}
  </Stack>;
}
