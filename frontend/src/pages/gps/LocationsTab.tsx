/** GPS: joylashuvni tasdiqlash (L, wireframe 7) — chapda navbat (eng uzoq kutayotgani yuqorida, qidiruv, holat filtri, 10 tadan),
 * o'ngda tuman xaritasi: tanlangan korxona tahrirda (nuqta + poligon / radius), qolgan kutilayotgan nuqtalar sariq.
 * Legal faqat nuqta qo'yadi; chegarani GPS chizadi. Legal nuqtasi ko'chsa yoki kadastri o'zgarsa — izoh majburiy (legal'ga bildirishnoma).
 * «Tasdiqlash va keyingisi» — navbatdagi korxona avtomatik ochiladi.
 * 2026-12-22: tahrirda «Chizish» yoki «SmartGPS geozonasidan» (mavjud geozonaga bog'lash); navbat ustida «Avto-moslash». */
import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Alert, Box, Button, Checkbox, Chip, FormControlLabel, Paper, Stack, Table, TableBody, TableCell, TableContainer, TableHead, TableRow, TextField,
  Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import { locationsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { usePaged } from "@/components/Pager";
import { useI18n } from "@/i18n/I18nContext";
import { searchKey } from "@/lib/searchKey";
import { toast } from "@/lib/alerts";
import type { Geofence, LocationQueue, LocationQueueItem, PickZone } from "@/types";
import type { MapValue } from "@/components/MapEditor";
import { AutoMatchView, usePickZones, ZoneList } from "@/components/gps/ZonePick";
import { CustomerPhotos } from "@/components/CustomerPhotos";
import { useClosed } from "@/hooks/useClosed";
import { CrmZones } from "@/components/gps/CrmZones";
import { Bento } from "@/components/map/MapFrame";
import { SitesTab } from "./SitesTab";

const MapEditor = lazy(() => import("@/components/MapEditor"));
type Filter = "all" | "missing" | "pending";
const DAY = 86_400_000;
const daysSince = (iso: string | null) => (iso ? Math.max(0, Math.floor((Date.now() - new Date(iso + "Z").getTime()) / DAY)) : null);
/** Taxminiy masofa (m) — izoh kerakmi, sahifada ko'rsatish uchun; aniq tekshiruv backend'da. */
const distM = (a: [number, number], b: [number, number]) => {
  const k = 111_320, dx = (a[1] - b[1]) * k * Math.cos((a[0] * Math.PI) / 180), dy = (a[0] - b[0]) * k;
  return Math.hypot(dx, dy);
};

/** districtId — dispatch oynasida tanlangan tuman; berilmasa — xodimning barcha tumanlari.
 *  Yuqorida: «Tasdiqlash navbati» yoki «SmartGPS geozonalari» (2026-12-21, CrmZones).
 *  «Bozorlar» (T1c, 2026-12-25) — alohida menyu o'rnida: bozor chegarasi va tarkibi bir marta tasdiqlanadi. */
export function LocationsTab({ onCount, districtId, districts, canSites }: { onCount?: (n: number) => void; districtId?: number;
  districts: { id: number; name: string }[]; canSites: boolean }) {
  const { t } = useI18n();
  const [view, setView] = useState<"queue" | "markets" | "auto" | "smartgps">("queue");
  const [markets, setMarkets] = useState(0);  // tasdiq kutayotgan bozorlar
  const closed = useClosed();
  const shutZones = closed("gps_loc_smartgps", districtId);
  const label = { queue: "loc_view_queue", markets: "loc_view_markets", auto: "loc_view_auto", smartgps: "loc_view_smartgps" } as const;
  const tabs = <Stack direction="row" spacing={0.75}>
    {(["queue", "markets", "auto", "smartgps"] as const).map((v) => <Chip key={v} data-loc-view={v} clickable onClick={() => setView(v)} color={view === v ? "primary" : "default"}
      variant={view === v ? "filled" : "outlined"} label={v === "markets" && markets ? `${t(label[v])} · ${markets}` : t(label[v])} />)}
  </Stack>;
  if (view === "markets") return <Stack spacing={1.5}>{tabs}<SitesTab districtId={districtId} districts={districts} canEdit={canSites}
    onLoaded={(s) => { setMarkets(s.filter((x) => x.status === "pending").length);
      locationsApi.queue(districtId).then((r) => onCount?.(r.items.length + r.markets_pending)).catch(() => undefined); }} /></Stack>;
  if (view === "smartgps") return <Stack spacing={1.5}>{tabs}<CrmZones districtId={districtId} /></Stack>;
  if (view === "auto") return <Stack spacing={1.5}>{tabs}<AutoMatchView districtId={districtId} shut={closed("gps_loc_confirm", districtId)} /></Stack>;
  return <Stack spacing={1.5}>{tabs}<Queue onCount={onCount} districtId={districtId} smartgps={!shutZones} onMarkets={setMarkets} openMarkets={() => setView("markets")} /></Stack>;
}

function Queue({ onCount, districtId, smartgps, onMarkets, openMarkets }: { onCount?: (n: number) => void; districtId?: number; smartgps: boolean;
  onMarkets: (n: number) => void; openMarkets: () => void }) {
  const { t } = useI18n();
  const [data, setData] = useState<LocationQueue | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [full, setFull] = useState(false);  // to'liq ekran ish joyi (2026-12-22) — shartnoma almashsa ham saqlanadi
  const load = useCallback(async () => {
    const r = await locationsApi.queue(districtId);
    setData(r); onCount?.(r.items.length + r.markets_pending); onMarkets(r.markets_pending);
    return r;
  }, [onCount, districtId, onMarkets]);
  useEffect(() => { load().then((r) => setSel(r.items[0]?.customer.id ?? null)).catch(() => setData({ items: [], confirmed_today: 0, markets_pending: 0 })); }, [load]);

  const items = useMemo(() => data?.items ?? [], [data]);
  const shown = useMemo(() => {
    const s = searchKey(q);
    return items.filter((x) => (filter === "all" || x.state === filter) && (!s || [x.contract?.number, x.customer.name, x.customer.legal_address]
      .some((v) => searchKey(v).includes(s))));
  }, [items, q, filter]);
  const pg = usePaged(shown, `${q}|${filter}`);
  const cur = items.find((x) => x.customer.id === sel) ?? null;
  if (!data) return <Typography color="text.secondary">…</Typography>;

  const n = { missing: items.filter((x) => x.state === "missing").length, pending: items.filter((x) => x.state === "pending").length };
  const oldest = items[0] ?? null;
  const done = async () => {
    const idx = shown.findIndex((x) => x.customer.id === sel);
    const r = await load();
    const rest = shown.filter((x) => x.customer.id !== sel && r.items.some((y) => y.customer.id === x.customer.id));
    setSel((rest[Math.min(idx, rest.length - 1)] ?? r.items[0])?.customer.id ?? null);
  };
  const kpi = (label: string, value: string, tone: "error" | "warning" | "success" | undefined, sub?: string, id?: string) => (
    <Paper variant="outlined" data-loc-kpi={id} sx={{ flex: "1 1 180px", px: 1.75, py: 1,
      ...(tone && tone !== "success" ? { bgcolor: (th) => alpha(th.palette[tone].main, 0.1), borderColor: "transparent" } : {}) }}>
      <Typography variant="caption" color={tone && tone !== "success" ? `${tone}.dark` : "text.secondary"}>{label}</Typography>
      <Typography sx={{ fontSize: 24, fontWeight: 800, color: tone ? `${tone}.${tone === "success" ? "main" : "dark"}` : undefined }}>{value}</Typography>
      {sub && <Typography variant="caption" color="text.secondary">{sub}</Typography>}
    </Paper>);

  return (
    <Stack spacing={1.5} id="gps-locations">
      <Stack direction="row" spacing={1.25} useFlexGap flexWrap="wrap">
        {kpi(t("loc_k_missing"), String(n.missing), "error", t("loc_k_missing_d"), "missing")}
        {kpi(t("loc_k_pending"), String(n.pending), "warning", t("loc_k_pending_d"), "pending")}
        {kpi(t("loc_k_today"), String(data.confirmed_today), "success", undefined, "today")}
        {kpi(t("loc_k_oldest"), oldest ? t("loc_days", { n: daysSince(oldest.since) ?? 0 }) : "—", undefined,
          oldest?.contract ? t("loc_k_oldest_d", { n: oldest.contract.number }) : undefined, "oldest")}
      </Stack>
      {data.markets_pending > 0 && <Alert severity="warning" id="loc-markets" action={<Button color="inherit" size="small" onClick={openMarkets}>{t("mk_open")}</Button>}>
        {t("mk_pending_n", { n: data.markets_pending })}</Alert>}
      {!items.length ? <Alert severity="success">{t("loc_empty")}</Alert> :
      <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", lg: "430px minmax(0, 1fr)" }, alignItems: "start" }}>
        <Paper variant="outlined" sx={{ p: 1.5 }}>
          <Stack spacing={1.25}>
            <TextField size="small" label={t("loc_search")} value={q} onChange={(e) => setQ(e.target.value)} id="loc-search" />
            <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap">
              {(["all", "missing", "pending"] as Filter[]).map((f) => <Chip key={f} data-loc-filter={f} clickable onClick={() => setFilter(f)}
                color={filter === f ? "primary" : "default"} variant={filter === f ? "filled" : "outlined"}
                label={`${t(`loc_f_${f}`)} · ${f === "all" ? items.length : n[f]}`} />)}
            </Stack>
            <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
              <Table size="small">
                <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "action.hover" } }}>
                  <TableCell>{t("loc_col_contract")}</TableCell><TableCell sx={{ width: 130 }}>{t("loc_col_state")}</TableCell>
                </TableRow></TableHead>
                <TableBody>{pg.rows.map((x) => { const d = daysSince(x.since); const on = x.customer.id === sel;
                  return <TableRow key={x.customer.id} hover selected={on} onClick={() => setSel(x.customer.id)} sx={{ cursor: "pointer" }}
                    data-location={x.customer.id}>
                    <TableCell><b>{x.contract?.number ?? "—"}</b> · {x.customer.name}
                      <Typography variant="caption" display="block" color="text.secondary">{x.customer.legal_address ?? "—"}</Typography></TableCell>
                    <TableCell><Chip size="small" color={x.state === "missing" ? "error" : "warning"} label={t(`loc_f_${x.state}`)} />
                      <Typography variant="caption" display="block" color="text.secondary">
                        {d == null ? "" : d === 0 ? t("loc_today") : t("loc_days", { n: d })}</Typography></TableCell>
                  </TableRow>; })}</TableBody>
              </Table>
            </TableContainer>
            {!shown.length && <Typography variant="body2" color="text.secondary">{t("loc_none_found")}</Typography>}
            {pg.pager}
          </Stack>
        </Paper>
        {cur ? <Editor key={cur.customer.id} item={cur} others={items.filter((x) => x.customer.id !== cur.customer.id)}
          onPick={setSel} onDone={done} smartgps={smartgps} full={full} onFull={setFull} bento={
            <Bento id="loc-bento" sx={{ top: 12, left: 56, width: 340, maxHeight: "calc(100% - 120px)", display: "flex", flexDirection: "column" }}>
              <Box sx={{ p: 1.25, pb: 0.75 }}>
                <Typography fontWeight={700} sx={{ mb: 1 }}>{t("loc_bento_title", { n: items.length })}</Typography>
                <TextField size="small" fullWidth label={t("loc_search")} value={q} onChange={(e) => setQ(e.target.value)} />
                <Stack direction="row" spacing={0.5} sx={{ mt: 0.75 }}>
                  {(["all", "missing", "pending"] as Filter[]).map((f) => <Chip key={f} size="small" clickable onClick={() => setFilter(f)}
                    color={filter === f ? "primary" : "default"} variant={filter === f ? "filled" : "outlined"}
                    label={`${t(`loc_f_${f}`)} · ${f === "all" ? items.length : n[f]}`} />)}
                </Stack>
              </Box>
              <Box sx={{ overflow: "auto", flex: 1, pb: 0.5 }}>
                {shown.map((x) => { const on = x.customer.id === sel; const d = daysSince(x.since);
                  return <Box key={x.customer.id} component="button" onClick={() => setSel(x.customer.id)} data-loc-bento={x.customer.id}
                    sx={{ display: "flex", gap: 1, alignItems: "center", width: "100%", textAlign: "left", border: 0, px: 1.25, py: 0.75, font: "inherit", cursor: "pointer",
                      bgcolor: on ? "action.selected" : "transparent", borderLeft: 3, borderColor: on ? "primary.main" : "transparent", "&:hover": { bgcolor: "action.hover" } }}>
                    <Box sx={{ width: 8, height: 8, borderRadius: "50%", flexShrink: 0, bgcolor: x.state === "missing" ? "error.main" : "warning.main" }} />
                    <Box sx={{ minWidth: 0, flex: 1 }}>
                      <Typography variant="body2" noWrap><b>{x.contract?.number ?? "—"}</b> · {x.customer.name}</Typography>
                      <Typography variant="caption" color="text.secondary" noWrap component="div">{x.customer.legal_address ?? "—"}</Typography>
                    </Box>
                    <Typography variant="caption" color="text.secondary" sx={{ whiteSpace: "nowrap" }}>
                      {d == null ? "" : d === 0 ? t("loc_today") : t("loc_days", { n: d })}</Typography>
                  </Box>; })}
                {!shown.length && <Typography variant="body2" color="text.secondary" sx={{ p: 1.5 }}>{t("loc_none_found")}</Typography>}
              </Box>
            </Bento>} /> : <Alert severity="info">{t("loc_pick")}</Alert>}
      </Box>}
    </Stack>
  );
}

/** Tanlangan korxona: xarita (tahrir), ma'lumot, rasmlar, kadastr, izoh, «Tasdiqlash va keyingisi». */
function Editor({ item, others, onPick, onDone, smartgps, full, onFull, bento }: { item: LocationQueueItem; others: LocationQueueItem[];
  onPick: (id: number) => void; onDone: () => void; smartgps: boolean; full: boolean; onFull: (v: boolean) => void; bento: ReactNode }) {
  const { t, tErr } = useI18n();
  const c = item.customer;
  const [val, setVal] = useState<MapValue>({ lat: c.lat, lng: c.lng, geofence: c.geofence });
  const [cad, setCad] = useState(c.cadastre ?? "");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [toGps, setToGps] = useState(true);  // «SmartGPS'ga kiritilsin» (2026-12-21)
  const [mode, setMode] = useState<"draw" | "zone">("draw");  // 2026-12-22: SmartGPS'dagi mavjud geozonadan
  const [zq, setZq] = useState("");
  const [picked, setPicked] = useState<PickZone | null>(null);
  const zones = usePickZones(c.id, zq, mode === "zone");
  const shut = useClosed()("gps_loc_confirm", c.district_id);  // R2b
  const eff: MapValue = mode === "zone" ? (picked ? { lat: picked.lat, lng: picked.lng, geofence: picked.geofence } : { lat: c.lat, lng: c.lng, geofence: null }) : val;
  const fromLegal = item.state === "pending" && c.location_source === "legal";
  const moved = fromLegal && eff.lat != null && eff.lng != null && c.lat != null && c.lng != null && distM([c.lat, c.lng], [eff.lat, eff.lng]) > 1;
  const cadChanged = fromLegal && !!c.cadastre && !!cad.trim() && cad.trim() !== c.cadastre;
  const needComment = moved || cadChanged;
  const ready = (mode === "zone" ? !!picked : val.lat != null && val.lng != null && !!val.geofence) && (!needComment || comment.trim().length >= 3);
  const mapZones = useMemo(() => (zones?.items ?? []).map((z) => ({ id: z.id, name: z.name, lat: z.lat, lng: z.lng, geofence: z.geofence, taken: !!z.taken })),
    [zones]);
  const pickById = (id: number) => { const z = zones?.items.find((x) => x.id === id); if (z && !z.taken) setPicked(z); };
  const pins = useMemo(() => others.filter((x) => x.customer.lat != null && x.customer.lng != null)
    .map((x) => ({ id: x.customer.id, lat: x.customer.lat!, lng: x.customer.lng!, label: `${x.contract?.number ?? "—"} · ${x.customer.name}` })), [others]);
  const save = async () => {
    setBusy(true);
    try {
      const zone = mode === "zone" && picked ? picked : null;
      const r = await locationsApi.confirm(c.id, { lat: eff.lat!, lng: eff.lng!, geofence: eff.geofence as Geofence, cadastre: cad.trim() || null,
        comment: comment.trim() || null, smartgps: !zone && smartgps && toGps, geozone_id: zone?.id ?? null });
      toast(t(zone ? "loc_confirmed_linked" : r.smartgps === "pending" ? "loc_confirmed_gps" : "loc_confirmed_ok"), "success"); onDone();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  const drawn = mode === "zone" ? !!picked : val.lat != null && val.lng != null && !!val.geofence;
  // To'liq ekran: yuqori o'rtada rejim, pastki o'rtada shu shartnomaning tasdiq paneli (chizma tugagach «Tasdiqlash»)
  const overlay = <>
    {bento}
    <Paper elevation={10} id="loc-confirm-bar" sx={{ position: "absolute", bottom: 20, left: "50%", transform: "translateX(-50%)", zIndex: 1100, borderRadius: 3,
      px: 2, py: 1.25, width: "min(760px, calc(100% - 32px))" }}>
      <Stack direction="row" spacing={1.25} alignItems="center">
        <Stack spacing={0.5}>
          {(["draw", "zone"] as const).map((m) => <Chip key={m} size="small" clickable onClick={() => setMode(m)} color={mode === m ? "primary" : "default"}
            variant={mode === m ? "filled" : "outlined"} label={t(m === "draw" ? "loc_mode_draw" : "loc_mode_zone")} data-loc-mode-full={m} />)}
        </Stack>
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography fontWeight={700} noWrap>{item.contract?.number ?? "—"} · {c.name}</Typography>
          <Typography variant="caption" color="text.secondary" noWrap component="div">
            {drawn ? t(mode === "zone" ? "loc_zone_linked_hint" : "loc_full_drawn") : t(mode === "zone" ? "loc_zone_pick" : "loc_full_hint")}</Typography>
        </Box>
        {drawn && (shut ? <Alert severity="info" sx={{ py: 0 }}>{t("fn_action_closed", { reason: shut })}</Alert>
          : <Button variant="contained" disableElevation onClick={save} disabled={busy || !ready} data-action="loc-confirm-full">{t("loc_full_confirm")}</Button>)}
      </Stack>
      {drawn && <Stack direction="row" spacing={1.25} alignItems="center" sx={{ mt: 1 }}>
        <TextField size="small" label={t("loc_kadastr")} value={cad} onChange={(e) => setCad(e.target.value)} inputProps={{ maxLength: 40 }} sx={{ width: 170 }} />
        {needComment && <TextField size="small" required error={comment.trim().length < 3} label={t("loc_comment_req")} value={comment}
          onChange={(e) => setComment(e.target.value)} inputProps={{ maxLength: 500 }} sx={{ flex: 1 }} />}
        {smartgps && mode === "draw" && <FormControlLabel sx={{ mr: 0, ml: "auto !important" }} control={<Checkbox size="small" checked={toGps} onChange={(e) => setToGps(e.target.checked)} />}
          label={<Typography variant="body2" noWrap>{t("loc_to_smartgps")}</Typography>} />}
      </Stack>}
    </Paper>
  </>;
  return (
    <Stack spacing={1.5} id="loc-editor" data-loc-editor={c.id} sx={{ minWidth: 0 }}>
      <Paper variant="outlined" sx={{ p: 1.5 }}>
        <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
          <Typography fontWeight={700} sx={{ flex: 1, minWidth: 200 }}>{item.contract?.number ?? "—"} · {c.name}</Typography>
          {(["draw", "zone"] as const).map((m) => <Chip key={m} data-loc-mode={m} clickable onClick={() => setMode(m)} size="small"
            color={mode === m ? "primary" : "default"} variant={mode === m ? "filled" : "outlined"} label={t(m === "draw" ? "loc_mode_draw" : "loc_mode_zone")} />)}
        </Stack>
        {mode === "draw" ? <Suspense fallback={<Typography color="text.secondary">…</Typography>}>
          <MapEditor key="draw" districts={[c.district_id]} value={val} onChange={setVal} height={460} others={pins} onPickOther={onPick} full={full} onFull={onFull} overlay={overlay} />
        </Suspense> : <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", xl: "minmax(0, 1fr) 320px" }, alignItems: "start" }}>
          <Suspense fallback={<Typography color="text.secondary">…</Typography>}>
            <MapEditor key="zone" districts={[c.district_id]} value={eff} height={460} zones={mapZones} onPickZone={pickById} pickedZone={picked?.id ?? null}
              hint={t("loc_zone_pick")} full={full} onFull={onFull} overlay={overlay} />
          </Suspense>
          <ZoneList data={zones} q={zq} onQ={setZq} picked={picked?.id ?? null} onPick={(z) => !z.taken && setPicked(z)} />
        </Box>}
      </Paper>
      <Paper variant="outlined" sx={{ p: 1.75, display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" } }}>
        <Stack spacing={0.75}>
          <Typography variant="body2"><Box component="span" color="text.secondary">{t("loc_legal_address")}: </Box>{c.legal_address ?? "—"}</Typography>
          <Typography variant="body2"><Box component="span" color="text.secondary">{t("loc_entered")}: </Box>
            {item.state === "missing" ? t("loc_entered_none") : `${item.entered_by ?? "—"} · ${t(c.geofence ? "loc_entered_gf" : "loc_entered_point")}`}</Typography>
          <CustomerPhotos customerId={c.id} />
        </Stack>
        <Stack spacing={1.25}>
          <TextField size="small" label={t("loc_kadastr")} value={cad} onChange={(e) => setCad(e.target.value)} inputProps={{ maxLength: 40 }} />
          {needComment && <TextField id="loc-comment" size="small" multiline minRows={2} required error={comment.trim().length < 3}
            label={t("loc_comment_req")} value={comment} onChange={(e) => setComment(e.target.value)} inputProps={{ maxLength: 500 }} />}
          {mode === "draw" && !val.geofence && <Alert severity="info" sx={{ py: 0 }}>{t("loc_need_geofence")}</Alert>}
          {mode === "zone" && (picked ? <Alert severity="info" sx={{ py: 0 }}>{t("loc_zone_linked_hint")}</Alert>
            : <Alert severity="info" sx={{ py: 0 }}>{t("loc_zone_pick")}</Alert>)}
          {smartgps && mode === "draw" && <FormControlLabel sx={{ mt: -0.5 }} control={<Checkbox size="small" id="loc-smartgps" checked={toGps} onChange={(e) => setToGps(e.target.checked)} />}
            label={<Typography variant="body2">{t("loc_to_smartgps")}</Typography>} />}
          <Stack direction="row" spacing={1}>
            {shut ? <Alert severity="info" sx={{ py: 0 }}>{t("fn_action_closed", { reason: shut })}</Alert>
              : <Button id="loc-confirm" variant="contained" disableElevation onClick={save} disabled={busy || !ready}>{t("loc_confirm_next")}</Button>}
          </Stack>
          <Typography variant="caption" color="text.secondary">{t("loc_confirm_hint")}</Typography>
        </Stack>
      </Paper>
    </Stack>
  );
}
