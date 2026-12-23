/** Geozona so'rovlari (G1b-3): rahbar — Yaratish / O'zgartirish / O'chirish papkalari va Tarix, tasdiqlash / tuzatib tasdiqlash / rad etish;
 * dispetcher — faqat o'z so'rovlari, kutilayotganini bekor qiladi. Eski shakl — kulrang uzuq, yangisi — ko'k, o'chirish — qizil. */
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Paper, Stack, Tab, Tabs, TextField, Typography } from "@mui/material";
import { geozonesApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { ZoneForm, type ZoneFormState } from "@/components/gps/ZoneForm";
import type { Ghost } from "@/components/GeozoneMap";
import { GeozoneWrites } from "./GeozoneWrites";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { sizeText } from "@/lib/zoneShape";
import type { GzChange, GzChanges, GzDraft, GzShape } from "@/types";

const GeozoneMap = lazy(() => import("@/components/GeozoneMap"));
type TabId = "create" | "update" | "delete" | "writes" | "done";
const TABS: TabId[] = ["create", "update", "delete", "writes", "done"];
const dt = (s: string) => new Date(`${s}Z`).toLocaleString("ru-RU", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const draftOf = (s: GzDraft): GzDraft => ({ kind: s.kind, coords: s.coords, radius: s.radius, width: s.width });

export function GeozoneRequests({ districtId, onChanged }: { districtId?: number; onChanged?: () => void }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [tab, setTab] = useState<TabId | null>(null);
  const [data, setData] = useState<GzChanges | null>(null);
  const [selId, setSelId] = useState<number | null>(null);
  const [form, setForm] = useState<ZoneFormState | null>(null);
  const [reject, setReject] = useState<string | null>(null);
  const [stale, setStale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [restore, setRestore] = useState<string | null>(null);
  const [wn, setWn] = useState(0);  // SmartGPS: farq + xato
  const loadWrites = useCallback(() => geozonesApi.writes(districtId).then((w) => setWn(w.counts.drift + w.counts.error)).catch(() => undefined), [districtId]);
  const boss = !!data?.can_decide;
  useEffect(() => { if (boss) loadWrites(); }, [boss, loadWrites]);
  const done = tab === "done";

  const load = useCallback(() => geozonesApi.changes(done ? "done" : "pending", districtId).then((d) => {
    setData(d);
    setTab((c) => c ?? (["create", "update", "delete"] as const).find((k) => d.counts[k] > 0) ?? "update");
  }).catch(fail), [done, districtId, fail]);
  useEffect(() => { load(); }, [load]);

  const items = useMemo(() => (data?.items ?? []).filter((i) => (done ? i.state !== "pending" : i.state === "pending" && i.kind === tab)), [data, done, tab]);
  const r: GzChange | null = items.find((i) => i.id === selId) ?? items[0] ?? null;
  useEffect(() => { setForm(null); setReject(null); setRestore(null); setStale(false); }, [r?.id]);

  const shown = r ? r.final ?? r.new : null;
  const ghosts = useMemo<Ghost[]>(() => {
    if (!r) return [];
    const g: Ghost[] = [];
    if (r.old) g.push({ id: "old", shape: r.old, color: r.kind === "delete" ? "#dc2626" : "#6b7280", dashed: r.kind !== "delete", label: t(r.kind === "delete" ? "gzq_l_delete" : "gzq_l_old") });
    if (r.final && r.new) g.push({ id: "asked", shape: r.new, color: "#d97706", dashed: true, label: t("gzq_l_asked") });
    if (shown && !form) g.push({ id: "new", shape: shown, color: "#1f5fbf", label: t("gzq_l_new") });
    return g;
  }, [r, shown, form, t]);
  const focus = useMemo(() => (r ? { k: `r${r.id}`, zones: [r.old, shown].filter(Boolean).map((s, i) => ({ id: -i - 1, name: s!.name, kind: s!.kind,
    coords: s!.coords, radius: s!.radius, width: s!.width, color: null, layer: "other", gone: false, district_id: r.district_id }) as GzShape) } : null), [r, shown]);

  const act = async (fn: () => Promise<unknown>, ok: MessageKey) => {
    setBusy(true);
    try { await fn(); toast(t(ok), "success"); setForm(null); setReject(null); setRestore(null); setStale(false); setSelId(null); await load(); onChanged?.(); }
    catch (e) { if (errorCode(e) === "zone_stale") setStale(true); else { fail(e); if (errorCode(e) === "zone_request_closed") load(); } }
    finally { setBusy(false); }
  };
  const approve = (force: boolean) => act(() => geozonesApi.approveChange(r!.id, { force, ...(form ? { name: form.name, shape: form.draft!, ztype: form.ztype } : {}) }), "gzq_approved");
  const kindUz = (k: GzChange["kind"]) => t(`gzq_k_${k}` as MessageKey);

  return (
    <Stack spacing={1.5} id="gz-requests">
      <Tabs value={tab ?? "update"} onChange={(_, v) => { setTab(v); setSelId(null); }} variant="scrollable">
        {TABS.filter((k) => k !== "writes" || boss).map((k) => <Tab key={k} value={k} data-gzq-tab={k}
          label={k === "done" ? t("gzq_history") : k === "writes" ? `SmartGPS · ${wn}` : `${kindUz(k)} · ${data?.counts[k] ?? 0}`} />)}
      </Tabs>
      {tab === "writes" ? <GeozoneWrites districtId={districtId} onChanged={() => { loadWrites(); onChanged?.(); }} /> : !data ? <Box sx={{ p: 4, textAlign: "center" }}><CircularProgress /></Box> : !r ? <Typography color="text.secondary" sx={{ p: 2 }}>{t(done ? "gzq_no_history" : "gzq_empty")}</Typography>
        : <Stack direction={{ xs: "column", md: "row" }} spacing={1.5}>
          <Paper variant="outlined" sx={{ width: { md: 340 }, flexShrink: 0, maxHeight: 640, overflow: "auto" }}>
            {items.map((i) => <Box key={i.id} component="button" data-gzq={i.name} onClick={() => setSelId(i.id)} sx={{ display: "block", width: "100%", textAlign: "left", border: 0,
              borderBottom: 1, borderColor: "divider", px: 1.5, py: 1, font: "inherit", cursor: "pointer", bgcolor: i.id === r.id ? "action.selected" : "transparent", "&:hover": { bgcolor: "action.hover" } }}>
              <Stack direction="row" spacing={0.5} alignItems="center"><Typography variant="body2" fontWeight={600} sx={{ flex: 1 }}>{i.name ?? "—"}</Typography>
                {done && <Chip size="small" sx={{ height: 20 }} color={i.state === "applied" ? "success" : i.state === "rejected" ? "error" : "default"} label={t(`gzq_s_${i.state}` as MessageKey)} />}
                {i.stale && <Chip size="small" sx={{ height: 20 }} color="warning" label={t("gzq_stale_chip")} />}</Stack>
              <Typography variant="caption" color="text.secondary">{[done && kindUz(i.kind), i.district, i.by, dt(i.at)].filter(Boolean).join(" · ")}</Typography>
            </Box>)}
          </Paper>
          <Box sx={{ flex: 1, minWidth: 0 }}>
            <Suspense fallback={<Box sx={{ height: 420, display: "grid", placeItems: "center" }}><CircularProgress /></Box>}>
              <GeozoneMap key={r.district_id} height={420} zones={[]} selected={null} onPick={() => undefined} fitKey="" focus={focus} ghosts={ghosts} districts={[r.district_id]}
                edit={form ? { kind: form.kind, value: form.draft, width: form.width, onChange: (draft) => setForm((f) => f && { ...f, draft }) } : undefined} />
            </Suspense>
            <Paper variant="outlined" sx={{ p: 2, mt: 1.5 }} data-gzq-card>
              {form ? <ZoneForm title={t("gzq_fix_title", { z: r.name ?? "" })} value={form} onChange={setForm} old={r.new && draftOf(r.new)} noteMin={null} saveLabel={t("gzq_fix_save")}
                busy={busy} withType={!!form.ztype} onSave={() => approve(stale)} onCancel={() => setForm(null)} /> : <Stack spacing={1}>
                <Typography variant="subtitle1" fontWeight={700}>{kindUz(r.kind)}: {r.name}</Typography>
                <Box sx={{ display: "grid", gridTemplateColumns: "150px 1fr", gap: "4px 10px" }}>
                  {([[t("gzq_by"), `${r.by ?? "—"} · ${dt(r.at)}${r.via === "once" ? ` · ${t("gzr_once")}` : r.via === "auto" ? ` · ${t("gzr_a_auto")}` : ""}`],
                    [t("gzq_place"), [r.district, ...(r.folder ?? []).filter((x) => x !== r.district)].filter(Boolean).join(" › ")],
                    r.old && r.new && r.old.name !== r.new.name && [t("gze_name"), `${r.old.name ?? "—"} → ${(r.final ?? r.new).name}`],
                    [t("gzq_size"), [r.old, r.new, r.final].filter(Boolean).map((s) => sizeText(s!)).join(" → ")],
                    (r.final ?? r.new)?.ztype && [t("gze_type"), t(`gze_t_${(r.final ?? r.new)!.ztype}` as MessageKey)],
                    [t("gzq_note"), r.note || "—"],
                    r.write && r.state === "applied" && ["SmartGPS", t(`gzw_s_${r.write.state}` as MessageKey)],
                    r.decided_at && r.state !== "cancelled" && [t("gzq_decided"), `${r.decided_by ?? "—"} · ${dt(r.decided_at)}`],
                    r.decision_note && [t("gzq_reason"), r.decision_note]] as ([string, string] | false | null | "")[]).filter((x): x is [string, string] => !!x)
                    .map(([k, v]) => [<Typography key={k} variant="body2" color="text.secondary">{k}</Typography>, <Typography key={`${k}v`} variant="body2">{v}</Typography>])}
                </Box>
                {r.state === "pending" && r.inactive ? <Alert severity="error" sx={{ py: 0 }}>{tErr("zone_inactive", "")}</Alert>
                  : r.state === "pending" && (r.stale || stale) && <Alert severity="warning" sx={{ py: 0 }}>{t("gzq_stale")}</Alert>}
                {r.state === "pending" && r.kind === "delete" && <Alert severity="info" sx={{ py: 0 }}>{t("gzq_delete_hint")}</Alert>}
                {r.state === "pending" && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
                  {data.can_decide && <>
                    <Button variant="contained" size="small" color={r.kind === "delete" ? "error" : "primary"} disabled={busy || r.inactive} data-action="gzq-approve" onClick={() => approve(r.stale || stale)}>
                      {t(r.kind === "delete" ? "gzq_approve_delete" : r.stale || stale ? "gzq_approve_force" : "gzq_approve")}</Button>
                    {r.new && <Button variant="outlined" size="small" disabled={busy || r.inactive} data-action="gzq-fix" onClick={() => { setStale(r.stale);
                      setForm({ name: r.new!.name ?? "", kind: r.new!.kind, draft: draftOf(r.new!), width: r.new!.width, note: "", ztype: r.kind === "create" ? r.new!.ztype ?? undefined : undefined }); }}>{t("gzq_fix")}</Button>}
                    <Button variant="outlined" size="small" color="error" disabled={busy} data-action="gzq-reject" onClick={() => setReject("")}>{t("gzq_reject")}</Button></>}
                  {r.mine && !data.can_decide && <Button variant="outlined" size="small" disabled={busy} data-action="gzq-cancel"
                    onClick={() => act(() => geozonesApi.cancelChange(r.id), "gzq_cancelled")}>{t("gzq_cancel")}</Button>}
                </Stack>}
                {r.can_restore && <Stack direction="row"><Button variant="outlined" size="small" disabled={busy} data-action="gzq-restore" onClick={() => setRestore("")}>
                  {t(r.kind === "delete" ? "gzq_restore" : "gzq_restore_shape")}</Button></Stack>}
              </Stack>}
            </Paper>
          </Box>
        </Stack>}
      <Dialog open={restore != null} onClose={() => setRestore(null)} fullWidth maxWidth="sm">
        <DialogTitle>{t("gzq_restore_title", { z: r?.old?.name ?? r?.name ?? "" })}</DialogTitle>
        <DialogContent><Typography variant="body2">{t(r?.kind === "delete" ? "gzq_restore_hint" : "gzq_restore_shape_hint")}</Typography>
          <TextField autoFocus fullWidth multiline minRows={2} sx={{ mt: 1.5 }} id="gzq-restore-note" label={t("gz_note", { n: data?.note_min ?? 15 })} value={restore ?? ""}
            inputProps={{ maxLength: 500 }} onChange={(e) => setRestore(e.target.value)} /></DialogContent>
        <DialogActions><Button onClick={() => setRestore(null)}>{t("cancel")}</Button>
          <Button variant="contained" disabled={busy || (restore ?? "").trim().length < (data?.note_min ?? 15)} data-action="gzq-restore-ok"
            onClick={() => act(() => geozonesApi.restoreChange(r!.id, restore!), "gzq_restored")}>{t("gzq_restore")}</Button></DialogActions>
      </Dialog>
      <Dialog open={reject != null} onClose={() => setReject(null)} fullWidth maxWidth="sm">
        <DialogTitle>{t("gzq_reject_title", { z: r?.name ?? "" })}</DialogTitle>
        <DialogContent><TextField autoFocus fullWidth multiline minRows={2} sx={{ mt: 1 }} id="gzq-reject-note" label={t("gz_note", { n: data?.reject_min ?? 10 })} value={reject ?? ""}
          inputProps={{ maxLength: 500 }} onChange={(e) => setReject(e.target.value)} /></DialogContent>
        <DialogActions><Button onClick={() => setReject(null)}>{t("cancel")}</Button>
          <Button color="error" variant="contained" disabled={busy || (reject ?? "").trim().length < (data?.reject_min ?? 10)} data-action="gzq-reject-ok"
            onClick={() => act(() => geozonesApi.rejectChange(r!.id, reject!), "gzq_rejected")}>{t("gzq_reject")}</Button></DialogActions>
      </Dialog>
    </Stack>
  );
}
