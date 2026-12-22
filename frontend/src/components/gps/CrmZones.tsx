/** Joylashuv → SmartGPS (2026-12-21): tasdiqlangan shartnoma joylashuvlari tuman SmartGPS akkauntining (korxona turi guruhi)
 * guruhida. Holat: kutilmoqda / yozildi / xato (5 urinishdan keyin) / SmartGPS'da o'zgargan / o'chirilgan; «O'chirish kerak» —
 * amaldagi shartnoma qolmagan (izoh ≥15 bilan o'chiriladi); «Yuborilmagan» — eski tasdiqlanganlar, tanlab yuboriladi.
 * Yozadi gps-worker (alohida yozish tokeni), bu oyna faqat navbatga qo'yadi. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Button, Checkbox, Chip, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Table, TableBody, TableCell,
  TableContainer, TableHead, TableRow, TextField, Typography } from "@mui/material";
import { locationsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { usePaged } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { searchKey } from "@/lib/searchKey";
import { toast } from "@/lib/alerts";
import { useClosed } from "@/hooks/useClosed";
import type { CrmZoneItem, CrmZones as Data, CrmZoneState } from "@/types";

type Filter = "pending" | "ok" | "error" | "drift" | "need_delete" | "deleted" | "unsent";
const FILTERS: Filter[] = ["pending", "error", "drift", "need_delete", "ok", "deleted", "unsent"];
const COLOR: Record<CrmZoneState, "default" | "warning" | "success" | "error" | "info"> = { pending: "warning", ok: "success", error: "error",
  drift: "info", deleted: "default" };
const when = (iso: string | null) => (iso ? new Date(iso + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent" }).slice(0, 17) : "—");

export function CrmZones({ districtId }: { districtId?: number }) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<Data | null>(null);
  const [filter, setFilter] = useState<Filter>("pending");
  const [q, setQ] = useState("");
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [del, setDel] = useState<{ item: CrmZoneItem; note: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const shut = useClosed()("gps_loc_smartgps", districtId);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => locationsApi.zones(districtId).then(setData).catch(fail), [districtId, fail]);
  useEffect(() => { load(); }, [load]);
  const waiting = !!data?.items.some((x) => x.state === "pending");
  useEffect(() => {
    if (!waiting) return;
    const h = window.setInterval(load, 10_000);
    return () => window.clearInterval(h);
  }, [waiting, load]);

  const counts = useMemo(() => {
    const items = data?.items ?? [];
    const c = Object.fromEntries(FILTERS.map((f) => [f, 0])) as Record<Filter, number>;
    for (const x of items) { c[x.state as Filter] += 1; if (x.need_delete) c.need_delete += 1; }
    c.unsent = data?.unsent.length ?? 0;
    return c;
  }, [data]);
  const s = searchKey(q);
  const items = useMemo(() => (data?.items ?? []).filter((x) => (filter === "need_delete" ? x.need_delete : x.state === filter)
    && (!s || [x.contract, x.customer, x.name].some((v) => searchKey(v).includes(s)))), [data, filter, s]);
  const unsent = useMemo(() => (data?.unsent ?? []).filter((x) => !s || [x.contract, x.customer].some((v) => searchKey(v).includes(s))), [data, s]);
  const pg = usePaged(items, `${filter}|${q}`);
  const pu = usePaged(unsent, `u|${q}`);
  if (!data) return <Typography color="text.secondary">…</Typography>;
  const canWrite = data.can_write && !shut;
  const notReady = Object.values(data.ready).length > 0 && Object.values(data.ready).some((v) => !v);

  const act = async (fn: () => Promise<unknown>, ok?: MessageKey) => {
    setBusy(true);
    try { await fn(); if (ok) toast(t(ok), "success"); await load(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const send = () => act(async () => { await locationsApi.zonesSend([...picked]); setPicked(new Set()); }, "cz_sent");
  const remove = async () => {
    if (!del) return;
    await act(() => locationsApi.zoneDelete(del.item.id, del.note.trim()), del.item.linked ? "cz_unlinked" : "cz_delete_queued");
    setDel(null);
  };
  const allOnPage = pu.rows.length > 0 && pu.rows.every((x) => picked.has(x.customer_id));

  return (
    <Paper variant="outlined" sx={{ p: 1.5 }} id="crm-zones">
      <Stack spacing={1.25}>
        <Typography variant="body2" color="text.secondary">{t("cz_hint")}</Typography>
        {notReady && <Alert severity="warning" sx={{ py: 0 }} id="cz-not-ready">{t("cz_not_ready")}</Alert>}
        {shut && <Alert severity="info" sx={{ py: 0 }}>{t("fn_action_closed", { reason: shut })}</Alert>}
        <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
          {FILTERS.map((f) => <Chip key={f} data-cz-filter={f} clickable onClick={() => setFilter(f)} color={filter === f ? "primary" : "default"}
            variant={filter === f ? "filled" : "outlined"} label={`${t(`cz_f_${f}` as MessageKey)} · ${counts[f]}`} />)}
        </Stack>
        <TextField size="small" label={t("loc_search")} value={q} onChange={(e) => setQ(e.target.value)} sx={{ maxWidth: 360 }} />
        {filter === "unsent" ? <>
          <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}><Table size="small">
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
              <TableCell padding="checkbox">{canWrite && <Checkbox size="small" checked={allOnPage} onChange={() => setPicked((p) => {
                const n = new Set(p); pu.rows.forEach((x) => (allOnPage ? n.delete(x.customer_id) : n.add(x.customer_id))); return n; })} />}</TableCell>
              <TableCell>{t("loc_col_contract")}</TableCell><TableCell>{t("cz_col_confirmed")}</TableCell>
            </TableRow></TableHead>
            <TableBody>{pu.rows.map((x) => <TableRow key={x.customer_id} hover data-cz-unsent={x.customer_id}>
              <TableCell padding="checkbox">{canWrite && <Checkbox size="small" checked={picked.has(x.customer_id)} onChange={() => setPicked((p) => {
                const n = new Set(p); if (n.has(x.customer_id)) n.delete(x.customer_id); else n.add(x.customer_id); return n; })} />}</TableCell>
              <TableCell><b>{x.contract ?? "—"}</b> · {x.customer}{x.district && !districtId ? <Typography variant="caption" color="text.secondary"> · {x.district}</Typography> : null}</TableCell>
              <TableCell>{when(x.confirmed_at)}</TableCell>
            </TableRow>)}</TableBody>
          </Table></TableContainer>
          {!unsent.length && <Typography variant="body2" color="text.secondary">{t("cz_none")}</Typography>}
          {pu.pager}
          {canWrite && <Stack direction="row" spacing={1} alignItems="center">
            <Button variant="contained" disableElevation disabled={busy || !picked.size} onClick={send} id="cz-send">{t("cz_send", { n: picked.size })}</Button>
            <Button size="small" disabled={busy || !unsent.length} onClick={() => setPicked(new Set(unsent.map((x) => x.customer_id)))}>{t("cz_pick_all", { n: unsent.length })}</Button>
          </Stack>}
        </> : <>
          <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}><Table size="small">
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
              <TableCell>{t("loc_col_contract")}</TableCell><TableCell>{t("cz_col_zone")}</TableCell><TableCell sx={{ width: 170 }}>{t("loc_col_state")}</TableCell>
              <TableCell align="right" sx={{ width: 220 }} />
            </TableRow></TableHead>
            <TableBody>{pg.rows.map((x) => <TableRow key={x.id} hover data-cz-item={x.id} sx={{ verticalAlign: "top" }}>
              <TableCell><b>{x.contract ?? "—"}</b> · {x.customer}{x.district && !districtId ? <Typography variant="caption" color="text.secondary"> · {x.district}</Typography> : null}</TableCell>
              <TableCell><Typography variant="body2">{x.name}</Typography>
                {x.error && <Typography variant="caption" display="block" color={x.state === "drift" ? "info.main" : "error"}>{x.error}</Typography>}
                {x.delete_note && <Typography variant="caption" display="block" color="text.secondary">{t("cz_delete_note_shown", { n: x.delete_note })}</Typography>}</TableCell>
              <TableCell><Chip size="small" color={COLOR[x.state]} label={t(`cz_s_${x.state}` as MessageKey) + (x.state === "pending" && x.op === "delete" ? ` · ${t("cz_op_delete")}` : "")} />
                {x.linked && <Chip size="small" color="info" variant="outlined" sx={{ ml: 0.5 }} label={t("cz_linked")} title={t("cz_linked_hint")} />}
                {x.need_delete && <Chip size="small" color="error" variant="outlined" sx={{ ml: 0.5 }} label={t("cz_f_need_delete")} />}
                <Typography variant="caption" display="block" color="text.secondary">
                  {x.state === "ok" || x.state === "drift" ? when(x.written_at) : `${when(x.requested_at)}${x.requested_by ? ` · ${x.requested_by}` : ""}`}
                  {x.state === "pending" && x.attempts ? ` · ${t("cz_attempts", { n: x.attempts })}` : ""}</Typography></TableCell>
              <TableCell align="right">{canWrite && <Stack direction="row" spacing={0.5} justifyContent="flex-end">
                {(x.state === "error" || x.state === "drift" || (x.state === "pending" && !!x.error && x.op !== "delete")) && <Button size="small" disabled={busy} data-cz-retry={x.id}
                  onClick={() => act(() => locationsApi.zoneRetry(x.id), "cz_retry_ok")}>{t("cz_retry")}</Button>}
                {x.state !== "deleted" && !(x.state === "pending" && x.op === "delete") && <Button size="small" color="error" disabled={busy} data-cz-delete={x.id}
                  onClick={() => setDel({ item: x, note: "" })}>{t(x.linked ? "cz_unlink" : "delete")}</Button>}
              </Stack>}</TableCell>
            </TableRow>)}</TableBody>
          </Table></TableContainer>
          {!items.length && <Typography variant="body2" color="text.secondary">{t("cz_none")}</Typography>}
          {pg.pager}
        </>}
      </Stack>
      <Dialog open={!!del} onClose={() => setDel(null)} fullWidth maxWidth="sm">
        <DialogTitle>{t(del?.item.linked ? "cz_unlink_title" : "cz_delete_title")}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" sx={{ mb: 1.5 }}>{del?.item.name}</Typography>
          {del?.item.linked && <Alert severity="info" sx={{ mb: 1.5 }}>{t("cz_unlink_hint")}</Alert>}
          <TextField fullWidth multiline minRows={2} autoFocus id="cz-delete-note" label={t("cz_delete_note", { n: data.delete_note_min })}
            value={del?.note ?? ""} onChange={(e) => del && setDel({ ...del, note: e.target.value })} inputProps={{ maxLength: 500 }}
            helperText={del && del.note.trim().length < data.delete_note_min ? t("cz_min_left", { n: data.delete_note_min - del.note.trim().length }) : " "} />
        </DialogContent>
        <DialogActions><Button onClick={() => setDel(null)}>{t("cancel")}</Button>
          <Button color="error" variant="contained" disableElevation id="cz-delete-ok" onClick={remove}
            disabled={busy || !del || del.note.trim().length < data.delete_note_min}>{t(del?.item.linked ? "cz_unlink" : "delete")}</Button></DialogActions>
      </Dialog>
    </Paper>
  );
}
