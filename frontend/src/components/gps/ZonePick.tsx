/** SmartGPS'dagi mavjud geozonadan joylashuvni tanlash (2026-12-22).
 * `ZoneList` — «Joylashuvni tasdiqlash» tahririda: qidiruv, taklif (nomi mos / legal nuqtasi ichida / yaqin), band geozonalar xira.
 * `AutoMatchView` — navbat ustidagi «Avto-moslash»: ishonchli juftlar, belgilab bir tugma bilan tasdiqlash. */
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Checkbox, Chip, List, ListItemButton, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow,
  TextField, Typography } from "@mui/material";
import { locationsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { usePaged } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { AutoMatch, AutoMatchItem, PickZone, PickZones } from "@/types";
import type { MapValue } from "@/components/MapEditor";

const MapEditor = lazy(() => import("@/components/MapEditor"));

/** Tanlash ro'yxatini yuklaydi (qidiruv 250 ms kechikish bilan). */
export function usePickZones(customerId: number, q: string, on: boolean) {
  const [data, setData] = useState<PickZones | null>(null);
  useEffect(() => {
    if (!on) return;
    const h = setTimeout(() => {
      locationsApi.pickZones(customerId, q.trim()).then(setData).catch(() => setData({ items: [], total: 0, has_sources: false }));
    }, 250);
    return () => clearTimeout(h);
  }, [customerId, q, on]);
  return data;
}

export function ZoneList({ data, q, onQ, picked, onPick }: { data: PickZones | null; q: string; onQ: (v: string) => void; picked: number | null;
  onPick: (z: PickZone) => void }) {
  const { t } = useI18n();
  return (
    <Stack spacing={1} id="loc-zone-list" sx={{ minWidth: 0 }}>
      <TextField size="small" label={t("loc_zone_search")} value={q} onChange={(e) => onQ(e.target.value)} id="loc-zone-search" />
      {!data ? <Typography color="text.secondary">…</Typography>
        : !data.has_sources ? <Alert severity="info">{t("loc_zone_no_sources")}</Alert>
        : !data.items.length ? <Typography variant="body2" color="text.secondary">{t("loc_zone_none")}</Typography>
        : <List dense disablePadding sx={{ maxHeight: 420, overflowY: "auto", border: 1, borderColor: "divider", borderRadius: 1 }}>
          {data.items.map((z) => <ListItemButton key={z.id} data-pick-zone={z.id} selected={z.id === picked} disabled={!!z.taken}
            onClick={() => onPick(z)} sx={{ display: "block", borderBottom: 1, borderColor: "divider", py: 0.75 }}>
            <Typography variant="body2" fontWeight={600}>{z.name}</Typography>
            <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" sx={{ mt: 0.25 }}>
              {z.suggest && <Chip size="small" color="success" label={t("loc_zone_suggest")} />}
              {z.match && <Chip size="small" variant="outlined" label={t(z.match === "exact" ? "loc_zone_exact" : "loc_zone_part")} />}
              {z.distance_m != null && <Chip size="small" variant="outlined"
                label={z.distance_m === 0 ? t("loc_zone_inside") : t("loc_zone_dist", { n: z.distance_m })} />}
              {z.mine && <Chip size="small" color="info" variant="outlined" label={t("loc_zone_mine")} />}
            </Stack>
            {!!z.groups.length && <Typography variant="caption" display="block" color="text.secondary">{z.groups.join(" · ")}</Typography>}
            {z.taken && <Typography variant="caption" display="block" color="error">
              {t("loc_zone_taken", { customer: z.taken.customer, contract: z.taken.contract ?? "—" })}</Typography>}
          </ListItemButton>)}
        </List>}
      {data && data.total > data.items.length && <Typography variant="caption" color="text.secondary">
        {t("loc_zone_more", { n: data.items.length, total: data.total })}</Typography>}
    </Stack>
  );
}

/** Navbat ustidagi «Avto-moslash». */
export function AutoMatchView({ districtId, shut }: { districtId?: number; shut: string | null }) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<AutoMatch | null>(null);
  const [off, setOff] = useState<Set<number>>(new Set());  // belgisi olinganlar (sukut — hammasi belgilangan)
  const [cur, setCur] = useState<AutoMatchItem | null>(null);
  const [shape, setShape] = useState<PickZone | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => locationsApi.autoMatch(districtId).then((r) => { setData(r); setOff(new Set()); setCur(null); setShape(null); })
    .catch((e) => { setData({ items: [], queue: 0 }); toast(tErr(errorCode(e), errorMessage(e)), "error"); }), [districtId, tErr]);
  useEffect(() => { load(); }, [load]);
  const items = useMemo(() => data?.items ?? [], [data]);
  const pg = usePaged(items, String(items.length));
  const chosen = items.filter((x) => !off.has(x.customer.id));
  const preview = async (x: AutoMatchItem) => {
    setCur(x); setShape(null);
    try { setShape((await locationsApi.pickZones(x.customer.id, x.zone.name)).items.find((z) => z.id === x.zone.id) ?? null); } catch { /* xarita bo'sh */ }
  };
  const apply = async () => {
    setBusy(true);
    try {
      const r = await locationsApi.autoApply(chosen.map((x) => ({ customer_id: x.customer.id, geozone_id: x.zone.id })));
      toast(t("am_done", { n: r.confirmed }) + (r.skipped.length ? `, ${t("am_skipped", { n: r.skipped.length })}` : ""), r.skipped.length ? "warning" : "success");
      await load();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  const toggle = (id: number) => setOff((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  if (!data) return <Typography color="text.secondary">…</Typography>;
  const val: MapValue = shape ? { lat: shape.lat, lng: shape.lng, geofence: shape.geofence } : { lat: null, lng: null, geofence: null };
  const pin = cur && cur.customer.lat != null && cur.customer.lng != null
    ? [{ id: cur.customer.id, lat: cur.customer.lat, lng: cur.customer.lng, label: cur.customer.name }] : [];
  return (
    <Stack spacing={1.5} id="loc-auto">
      <Alert severity="info">{t("am_hint")}</Alert>
      {!items.length ? <Alert severity="success">{t("am_empty")}</Alert> :
      <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "minmax(0, 1.2fr) minmax(0, 1fr)" }, alignItems: "start" }}>
        <Paper variant="outlined" sx={{ p: 1.5 }}>
          <Stack spacing={1.25}>
            <Typography variant="body2" color="text.secondary">{items.length} · {t("am_of_queue", { n: data.queue })}</Typography>
            <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
              <Table size="small">
                <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
                  <TableCell padding="checkbox"><Checkbox size="small" checked={!off.size} indeterminate={off.size > 0 && off.size < items.length}
                    onChange={() => setOff(off.size ? new Set() : new Set(items.map((x) => x.customer.id)))} /></TableCell>
                  <TableCell>{t("loc_col_contract")}</TableCell><TableCell>{t("am_col_zone")}</TableCell><TableCell>{t("am_col_match")}</TableCell>
                </TableRow></TableHead>
                <TableBody>{pg.rows.map((x) => <TableRow key={x.customer.id} hover selected={cur?.customer.id === x.customer.id} data-auto-item={x.customer.id}
                  onClick={() => preview(x)} sx={{ cursor: "pointer", verticalAlign: "top" }}>
                  <TableCell padding="checkbox" onClick={(e) => e.stopPropagation()}>
                    <Checkbox size="small" checked={!off.has(x.customer.id)} onChange={() => toggle(x.customer.id)} /></TableCell>
                  <TableCell><b>{x.contract?.number ?? "—"}</b> · {x.customer.name}
                    <Typography variant="caption" display="block" color="text.secondary">{x.customer.legal_address ?? "—"}</Typography></TableCell>
                  <TableCell>{x.zone.name}
                    {!!x.zone.groups.length && <Typography variant="caption" display="block" color="text.secondary">{x.zone.groups.join(" · ")}</Typography>}</TableCell>
                  <TableCell><Chip size="small" variant="outlined" label={t(x.zone.match === "exact" ? "loc_zone_exact" : "loc_zone_part")} />
                    <Typography variant="caption" display="block" color="text.secondary">
                      {x.zone.distance_m == null ? t("am_no_point") : t("loc_zone_inside")}</Typography></TableCell>
                </TableRow>)}</TableBody>
              </Table>
            </TableContainer>
            {pg.pager}
            {shut ? <Alert severity="info" sx={{ py: 0 }}>{t("fn_action_closed", { reason: shut })}</Alert>
              : <Box><Button id="loc-auto-apply" variant="contained" disableElevation disabled={busy || !chosen.length} onClick={apply}>
                {t("am_apply", { n: chosen.length })}</Button></Box>}
          </Stack>
        </Paper>
        <Paper variant="outlined" sx={{ p: 1.5 }}>
          {!cur ? <Typography variant="body2" color="text.secondary">{t("am_preview_pick")}</Typography> : <>
            <Typography fontWeight={700} sx={{ mb: 1 }}>{cur.contract?.number ?? "—"} · {cur.customer.name} → {cur.zone.name}</Typography>
            <Suspense fallback={<Typography color="text.secondary">…</Typography>}>
              <MapEditor key={cur.customer.id + (shape ? "s" : "")} value={val} height={420} others={pin} districts={[cur.customer.district_id]} />
            </Suspense>
          </>}
        </Paper>
      </Box>}
    </Stack>
  );
}
