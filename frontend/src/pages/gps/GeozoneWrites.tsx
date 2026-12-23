/** SmartGPS'ga yozilmagan geozonalar (G1b-4, rahbar / admin): farq — ikkala shakl xaritada va tanlov, xato — «Qayta yuborish», navbat. */
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Paper, Stack, Typography } from "@mui/material";
import { geozonesApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import type { Ghost } from "@/components/GeozoneMap";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { sizeText } from "@/lib/zoneShape";
import type { GzShape, GzWriteItem, GzWrites } from "@/types";

const GeozoneMap = lazy(() => import("@/components/GeozoneMap"));
export const WRITE_COLOR = { pending: "info", ok: "success", error: "error", drift: "warning" } as const;

export function GeozoneWrites({ districtId, onChanged }: { districtId?: number; onChanged?: () => void }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [data, setData] = useState<GzWrites | null>(null);
  const [selId, setSelId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => geozonesApi.writes(districtId).then(setData).catch(fail), [districtId, fail]);
  useEffect(() => { load(); }, [load]);
  const waiting = (data?.counts.pending ?? 0) > 0;
  useEffect(() => {  // navbat worker yozgani sari kamayadi
    if (!waiting) return;
    const h = window.setInterval(load, 10_000);
    return () => window.clearInterval(h);
  }, [waiting, load]);
  const w: GzWriteItem | null = data?.items.find((i) => i.id === selId) ?? data?.items[0] ?? null;
  const ghosts = useMemo<Ghost[]>(() => {
    if (!w) return [];
    const g: Ghost[] = [];
    if (w.remote) g.push({ id: "remote", shape: w.remote, color: "#d97706", dashed: true, label: t("gzw_l_remote") });
    if (w.crm) g.push({ id: "crm", shape: w.crm, color: "#1f5fbf", label: t("gzw_l_crm") });
    return g;
  }, [w, t]);
  const focus = useMemo(() => (w ? { k: `w${w.id}`, zones: [w.crm, w.remote].filter(Boolean).map((s, i) => ({ id: -i - 1, name: s!.name, kind: s!.kind, coords: s!.coords,
    radius: s!.radius, width: s!.width, color: null, layer: "other", gone: false, district_id: w.district_id }) as GzShape) } : null), [w]);
  const act = async (fn: () => Promise<unknown>, ok: MessageKey) => {
    setBusy(true);
    try { await fn(); toast(t(ok), "success"); } catch (e) { fail(e); } finally { setBusy(false); await load(); onChanged?.(); }
  };
  if (!data) return <Box sx={{ p: 4, textAlign: "center" }}><CircularProgress /></Box>;
  if (!w) return <Typography color="text.secondary" sx={{ p: 2 }}>{t("gzw_empty")}</Typography>;
  const rows: [string, string][] = [
    [t("gzq_place"), w.district], [t("gzw_op"), t(`gzq_k_${w.op}` as MessageKey)],
    ...(w.crm ? [[t("gzw_l_crm"), `${w.crm.name ?? "—"} · ${sizeText(w.crm)}`] as [string, string]] : []),
    ...(w.remote ? [[t("gzw_l_remote"), `${w.remote.name ?? "—"} · ${sizeText(w.remote)}`] as [string, string]] : []),
    ...(w.error && w.state !== "drift" ? [[t("gzw_error"), w.error] as [string, string]] : []),
  ];
  return (
    <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} id="gz-writes">
      <Paper variant="outlined" sx={{ width: { md: 340 }, flexShrink: 0, maxHeight: 640, overflow: "auto" }}>
        {data.items.map((i) => <Box key={i.id} component="button" data-gzw={i.name} onClick={() => setSelId(i.id)} sx={{ display: "block", width: "100%", textAlign: "left", border: 0,
          borderBottom: 1, borderColor: "divider", px: 1.5, py: 1, font: "inherit", cursor: "pointer", bgcolor: i.id === w.id ? "action.selected" : "transparent", "&:hover": { bgcolor: "action.hover" } }}>
          <Stack direction="row" spacing={0.5} alignItems="center"><Typography variant="body2" fontWeight={600} sx={{ flex: 1 }}>{i.name ?? "—"}</Typography>
            <Chip size="small" sx={{ height: 20 }} color={WRITE_COLOR[i.state]} label={t(`gzw_s_${i.state}` as MessageKey)} /></Stack>
          <Typography variant="caption" color="text.secondary">{i.district} · {t(`gzq_k_${i.op}` as MessageKey)}</Typography>
        </Box>)}
      </Paper>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Suspense fallback={<Box sx={{ height: 420, display: "grid", placeItems: "center" }}><CircularProgress /></Box>}>
          <GeozoneMap key={w.district_id} height={420} zones={[]} selected={null} onPick={() => undefined} fitKey="" focus={focus} ghosts={ghosts} districts={[w.district_id]} />
        </Suspense>
        <Paper variant="outlined" sx={{ p: 2, mt: 1.5 }} data-gzw-card>
          <Stack spacing={1}>
            <Typography variant="subtitle1" fontWeight={700}>{w.name}</Typography>
            <Box sx={{ display: "grid", gridTemplateColumns: "150px 1fr", gap: "4px 10px" }}>
              {rows.map(([k, v]) => [<Typography key={k} variant="body2" color="text.secondary">{k}</Typography>, <Typography key={`${k}v`} variant="body2">{v}</Typography>])}
            </Box>
            {!w.connected && <Alert severity="info" sx={{ py: 0 }}>{t("gzw_off")}</Alert>}
            {w.state === "drift" && <Alert severity="warning" sx={{ py: 0 }}>{t(w.remote ? "gzw_drift" : "gzw_drift_gone")}</Alert>}
            <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
              {w.state === "drift" && <>
                <Button size="small" variant="contained" disabled={busy} data-action="gzw-push" onClick={() => act(() => geozonesApi.pushWrite(w.id), "gzw_queued")}>
                  {t(w.op === "delete" ? "gzw_push_delete" : "gzw_push")}</Button>
                <Button size="small" variant="outlined" color={w.remote ? "primary" : "error"} disabled={busy} data-action="gzw-take"
                  onClick={() => act(() => geozonesApi.takeWrite(w.id), "gzw_taken")}>{t(w.remote ? "gzw_take" : "gzw_take_gone")}</Button></>}
              {w.state === "error" && <Button size="small" variant="contained" disabled={busy} data-action="gzw-retry"
                onClick={() => act(() => geozonesApi.retryWrite(w.id), "gzw_queued")}>{t("gzw_retry")}</Button>}
            </Stack>
          </Stack>
        </Paper>
      </Box>
    </Stack>
  );
}
