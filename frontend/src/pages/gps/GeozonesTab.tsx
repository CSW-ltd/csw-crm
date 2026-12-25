import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Box, Button, Chip, Checkbox, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, IconButton, Menu, MenuItem,
  Paper, Stack, Tab, Tabs, TextField, Tooltip, Typography } from "@mui/material";
import ChevronIcon from "@mui/icons-material/ChevronRight";
import FolderIcon from "@mui/icons-material/FolderOutlined";
import TruckIcon from "@mui/icons-material/LocalShippingOutlined";
import LockIcon from "@mui/icons-material/LockOutlined";
import MoreIcon from "@mui/icons-material/MoreVert";
import CloseIcon from "@mui/icons-material/Close";
import ShapeIcon from "@mui/icons-material/PentagonOutlined";
import { geozonesApi, gpsApi, locationsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { GZ_COLOR, type Ghost } from "@/components/GeozoneMap";
import { ZoneForm, type ZoneFormState } from "@/components/gps/ZoneForm";
import { GeozoneRequests } from "./GeozoneRequests";
import { WRITE_COLOR } from "./GeozoneWrites";
import { ZoneRules } from "@/components/gps/ZoneRules";
import { resetBoundaries } from "@/components/map/clip";
import { LiveStale, VehicleInfo, VehicleList, localDay } from "@/components/gps/MapVehicles";
import { Bento } from "@/components/map/MapFrame";
import { useCan } from "@/hooks/useCan";
import { useClosed } from "@/hooks/useClosed";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { GpsScope, LiveVehicle, VehicleTrackDay, GzChanges, GzDraft, GzHit, GzLayer, GzNode, GzPlacement, GzShape, GzTree, GzZoneCard } from "@/types";

const GeozoneMap = lazy(() => import("@/components/GeozoneMap"));
const LAYERS: GzLayer[] = ["boundary", "stick", "msp", "kon", "contract", "poligon", "other"];
const fmt = (n: number) => n.toLocaleString("ru-RU");
const U = (did: number) => -did;  // «Guruhsiz» virtual tugun id'si (manfiy — tuman id)
type Dlg = { kind: "create" | "rename"; node: GzNode; name: string } | { kind: "move"; node: GzNode; to: number | "" }
  | { kind: "delete"; node: GzNode; note: string } | { kind: "add"; zone: GzZoneCard; to: number | "" }
  | { kind: "node"; zone: GzZoneCard; to: number | "" } | { kind: "shape"; node: GzNode; q: string; hits: GzHit[] | null }
  | { kind: "zdel"; zone: GzZoneCard; note: string } | { kind: "place"; data: GzPlacement | null; off: Set<number> };

const LAYERS_KEY = "csw:map-layers", SIDE_KEY = "csw:map-side";
/** Yoqilgan qatlamlar (null — hammasi); tanlov brauzerda saqlanadi. */
const readLayers = (): Set<GzLayer> | null => {
  try { const r = JSON.parse(localStorage.getItem(LAYERS_KEY) ?? "null"); const l = Array.isArray(r) ? LAYERS.filter((x) => r.includes(x)) : []; return l.length ? new Set(l) : null; } catch { return null; }
};

/**
 * Dispatch «Xarita» (X1, 2026-12-25): jonli xarita va geozonalar bitta oynada — chapda «Texnika» / «Geozonalar» tablari, xarita bitta
 * (tab almashganda siljimaydi). «Geozonalar» yopilgan bo'lsa — GpsHome eski LiveTab'ni ko'rsatadi, «Jonli xarita» yopilsa — texnikasiz.
 * Geozonalar (G1a, 2026-12-22): chapda cheksiz guruh daraxti (Respublika › Viloyat › Tuman › …; SmartGPS guruhlari —
 * avto papka), belgilanganlari xaritada; geozona / guruh kartasi. Guruh amallari — «⋮» menyusida (huquq bo'yicha).
 * G1b-3: geozonani chizish / o'zgartirish / o'chirish — tasdiq bilan (`GeozoneRequests`); SmartGPS'ga yozish — G1b-4.
 */
export function GeozonesTab({ districtId, canGroups, canEdit, canLive, initialVehicle }: { districtId?: number; canGroups: boolean;
  /** geozonani chizish / o'zgartirish / o'chirish (G1b-3); shartnoma geozonasi — «Joylashuvni tasdiqlash» funksiyalari */
  canEdit?: boolean;
  /** jonli texnika (M2): «Jonli xarita» funksiyasi yopiq bo'lsa — ko'rsatilmaydi */
  canLive?: boolean;
  /** boshqa bo'limdan kelganda tanlanadigan mashina */
  initialVehicle?: number | null }) {
  const { t, tErr } = useI18n();
  const can = useCan();
  const closed = useClosed();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const [tree, setTree] = useState<GzTree | null>(null);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const [shown, setShown] = useState<Set<number>>(new Set());
  const [zones, setZones] = useState<GzShape[]>([]);
  const [fitKey, setFitKey] = useState("");  // faqat belgilangan papkalar o'zgarganda — saqlash / o'chirishdan keyin xarita joyida qoladi
  const [truncated, setTruncated] = useState(false);
  const [loading, setLoading] = useState(false);
  const [layers, setLayersRaw] = useState<Set<GzLayer> | null>(readLayers);
  const setLayers = (l: Set<GzLayer> | null) => { localStorage.setItem(LAYERS_KEY, JSON.stringify(l && [...l])); setLayersRaw(l); };
  const toggleLayer = (l: GzLayer) => {
    if (!layers) { setLayers(new Set([l])); return; }  // «Hammasi»dan — faqat shu qatlam, keyingilari qo'shiladi
    const n = new Set(layers); if (n.has(l)) n.delete(l); else n.add(l);
    setLayers(n.size && n.size < LAYERS.length ? n : null);
  };
  const [sideRaw, setSideRaw] = useState<"veh" | "zones">(() => (initialVehicle == null && localStorage.getItem(SIDE_KEY) === "zones" ? "zones" : "veh"));
  const side = canLive ? sideRaw : "zones";
  const setSide = (v: "veh" | "zones") => { localStorage.setItem(SIDE_KEY, v); setSideRaw(v); };
  const [selFolder, setSelFolder] = useState<number | null>(null);
  const [card, setCard] = useState<GzZoneCard | null>(null);
  const queued = card?.write?.state === "pending" && card.write.connected ? card.id : null;
  useEffect(() => {  // worker yozgach holat o'zi yangilanadi
    if (queued == null) return;
    const h = window.setInterval(() => { geozonesApi.zone(queued).then((c) => setCard((x) => (x?.id === queued ? c : x))).catch(() => undefined); }, 10_000);
    return () => window.clearInterval(h);
  }, [queued]);
  const [focus, setFocus] = useState<string | undefined>();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<GzHit[] | null>(null);
  const [menu, setMenu] = useState<{ el: HTMLElement; node: GzNode } | null>(null);
  const [dlg, setDlg] = useState<Dlg | null>(null);
  const [rules, setRules] = useState<{ folder_id?: number; geozone_id?: number } | null>(null);
  const [showVeh, setShowVeh] = useState(() => initialVehicle != null || localStorage.getItem("csw:gz-vehicles") !== "0");
  const [veh, setVeh] = useState<{ list: LiveVehicle[]; staleMs: number; ready: boolean }>({ list: [], staleMs: 300_000, ready: false });
  const [vehId, setVehId] = useState<number | null>(initialVehicle ?? null);
  const [day, setDay] = useState(localDay());
  const [track, setTrack] = useState<VehicleTrackDay | null>(null);
  const [go, setGo] = useState<{ pts: [number, number][]; k: string } | null>(null);
  const fitTrack = useRef(false);  // boshqa kun tanlanganda xarita izga yaqinlashadi
  useEffect(() => {
    setTrack(null);
    if (vehId == null || !canLive) return;
    let on = true;
    gpsApi.track(vehId, day).then((r) => {
      if (!on) return;
      setTrack(r);
      if (fitTrack.current && r.points.length > 1) setGo({ pts: r.points.map((p) => [p[0], p[1]]), k: `t${vehId}-${day}-${Date.now()}` });
      fitTrack.current = false;
    }).catch((e) => { if (on) fail(e); });
    return () => { on = false; };
  }, [vehId, day, canLive, fail]);
  const trackPts = useMemo(() => track?.points.map((p) => [p[0], p[1]] as [number, number]), [track]);
  const liveScope = useMemo<GpsScope>(() => (districtId != null ? { district_id: districtId } : { all_districts: true }), [districtId]);
  const onVehData = useCallback((list: LiveVehicle[], staleMs: number) => setVeh({ list, staleMs, ready: true }), []);
  const [ed, setEd] = useState<{ zone: GzZoneCard | null; folder: GzNode | null; f: ZoneFormState } | null>(null);  // G1b-3: chizish / tahrir
  const [busy, setBusy] = useState(false);
  const [reqs, setReqs] = useState<GzChanges | null>(null);
  const [reqView, setReqView] = useState(false);
  const [mapV, setMapV] = useState(0);  // tuman chizmasi o'zgardi — xarita yangi chegara bilan
  const [full, setFull] = useState(false);
  const [focusShapes, setFocusShapes] = useState<{ zones: GzShape[]; k: string } | null>(null);

  const load = useCallback(() => geozonesApi.tree(districtId).then((tr) => {
    setTree(tr);
    setOpen((o) => {
      if (o.size) return o;  // birinchi yuklash: tumangacha yoyiladi
      return new Set(tr.nodes.filter((n) => n.level !== "district" && n.level !== "group").map((n) => n.id));
    });
    setShown((s) => {
      if (s.size) return s;
      if (districtId == null) {  // «Barcha tumanlarim»: 3 tagacha tuman — hammasi yoqiq, ko'p bo'lsa (rahbar) papkadan tanlanadi
        const ds = tr.nodes.filter((n) => n.level === "district" && n.district_id);
        return ds.length <= 3 ? new Set(ds.flatMap((n) => [n.id, U(n.district_id!)])) : s;
      }
      const d = tr.nodes.find((n) => n.level === "district" && n.district_id === districtId);
      return d ? new Set([d.id, U(districtId)]) : s;
    });
  }).catch(fail), [districtId, fail]);
  useEffect(() => { load(); }, [load]);
  const loadReqs = useCallback(() => geozonesApi.changes("pending", districtId).then(setReqs).catch(() => undefined), [districtId]);
  useEffect(() => { loadReqs(); }, [loadReqs]);

  const byId = useMemo(() => new Map((tree?.nodes ?? []).map((n) => [n.id, n])), [tree]);
  const kids = useMemo(() => {
    const m = new Map<number | null, GzNode[]>();
    for (const n of tree?.nodes ?? []) m.set(n.parent_id, [...(m.get(n.parent_id) ?? []), n]);
    return m;
  }, [tree]);
  const pathOf = useCallback((id: number) => {
    const out: string[] = [];
    for (let p: number | null = id; p != null; p = byId.get(p)?.parent_id ?? null) out.unshift(byId.get(p)?.name ?? "");
    return out;
  }, [byId]);
  const subtree = useCallback((id: number) => {
    const out = new Set<number>([id]);
    const st = [id];
    while (st.length) for (const c of kids.get(st.pop()!) ?? []) if (!out.has(c.id)) { out.add(c.id); st.push(c.id); }
    return out;
  }, [kids]);

  // Belgilangan guruhlar → xarita shakllari
  useEffect(() => {
    const folders = [...shown].filter((i) => i > 0), ung = [...shown].filter((i) => i < 0).map((i) => -i);
    if (!folders.length && !ung.length) { setZones([]); return; }
    setLoading(true);
    geozonesApi.shapes(folders, ung).then((r) => { setZones(r.zones); setTruncated(r.truncated); setFitKey([...shown].sort().join(",")); }).catch(fail).finally(() => setLoading(false));
  }, [shown, tree, fail]);

  const firstVeh = useRef(initialVehicle ?? null);
  useEffect(() => {  // boshqa bo'limdan kelgan mashinaga bir marta yaqinlashish
    if (!tree || (shown.size > 0 && !fitKey)) return;  // geozonalar yuklangach — aks holda ularning Fit'i xaritani uzoqlashtiradi
    const v = firstVeh.current != null ? veh.list.find((x) => x.id === firstVeh.current) : null;
    if (!v) return;
    firstVeh.current = null;
    if (v.position) setGo({ pts: [[v.position.lat, v.position.lng]], k: `i${v.id}` });
  }, [veh, tree, shown, fitKey]);

  const counts = useMemo(() => {
    const c: Record<string, number> = { all: zones.length };
    for (const z of zones) c[z.layer] = (c[z.layer] ?? 0) + 1;
    return c;
  }, [zones]);
  const visible = useMemo(() => {
    if (ed?.zone) return zones.filter((z) => z.id !== ed.zone!.id && (!layers || layers.has(z.layer)));  // tahrirda eski shakl — alohida (uzuq chiziq)
    const base = !layers ? zones : zones.filter((z) => layers.has(z.layer));
    if (card && !base.some((z) => z.id === card.id))  // qidiruvdan tanlangani — belgilanmagan guruhda bo'lsa ham ko'rinadi
      return [...base, { id: card.id, name: card.name, kind: card.kind, coords: card.coords, radius: card.radius_m, width: card.width_m,
        color: card.color, layer: card.layer, gone: !!card.gone_at, district_id: card.district_id }];
    return base;
  }, [zones, layers, card, ed?.zone]);
  const ghosts = useMemo<Ghost[]>(() => {
    if (ed) return ed.zone ? [{ id: "old", shape: draftOf(ed.zone), color: "#6b7280", dashed: true, label: t("gzq_l_old") }] : [];
    return (reqs?.items ?? []).filter((r) => shown.size > 0 || r.geozone_id === card?.id).map((r) => ({ id: r.id, shape: (r.new ?? r.old)!, color: r.kind === "delete" ? "#dc2626" : "#ea580c", dashed: true,
      label: `${t("gze_pending")}: ${t(`gzq_k_${r.kind}` as MessageKey)} · ${r.name ?? ""}`, onClick: () => setReqView(true) }));
  }, [ed, reqs, shown, card, t]);

  const stick = (n: GzNode | null, f: ZoneFormState) => n?.kind === "mahalla" && f.kind === "line";
  const startEdit = (z: GzZoneCard) => { setFocus(`${z.id}-${Date.now()}`); setEd({ zone: z, folder: null,
    f: { name: z.name ?? "", kind: z.kind, draft: draftOf(z), width: z.width_m, note: "" } }); };
  const startCreate = (n: GzNode) => { focusFolder(n); setEd({ zone: null, folder: n, f: { name: "", kind: "polygon", draft: null, width: null, note: "" } }); };
  const saveEdit = async () => {
    if (!ed?.f.draft) return;
    const { zone, folder: fd, f } = ed, draft = f.draft!;
    setBusy(true);
    try {
      let id = zone?.id ?? null;
      if (zone?.layer === "contract" && zone.customer) {  // shartnoma — darhol, «Joylashuvni tasdiqlash» qoidalari
        const pts = (draft.coords as number[][]).map((p) => [p[1], p[0]] as [number, number]);
        const ring = pts.slice(0, -1), own: [number, number] | null = zone.customer.lat != null && zone.customer.lng != null ? [zone.customer.lat, zone.customer.lng] : null;
        const [lat, lng] = draft.kind === "circle" ? [(draft.coords as number[])[1], (draft.coords as number[])[0]]
          : own && inRing(own, ring) ? own : [ring.reduce((s, p) => s + p[0], 0) / ring.length, ring.reduce((s, p) => s + p[1], 0) / ring.length];
        await locationsApi.confirm(zone.customer.id, { lat, lng, geofence: draft.kind === "circle" ? { type: "circle", radius: draft.radius ?? 0 } : { type: "polygon", points: ring },
          comment: f.note.trim(), smartgps: true });
        toast(t("gze_contract_saved"), "success");
      } else {
        const r = await geozonesApi.saveChange({ kind: zone ? "update" : "create", geozone_id: zone?.id, folder_id: fd?.id, name: f.name, shape: draft, note: f.note,
          ...(zone || stick(fd, f) ? {} : { ztype: f.ztype }) });
        id = r.geozone_id;
        toast(t(r.state === "applied" ? "gz_saved" : "gze_sent"), "success");
      }
      setEd(null);
      const nd = zone?.node && byId.get(zone.node.id);
      if (nd && nd.level === "district") { resetBoundaries(); setMapV((v) => v + 1); }
      await Promise.all([load(), loadReqs()]);
      if (id != null) pickZone(id, false);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const removeZone = async (z: GzZoneCard, note: string) => {
    setBusy(true);
    try {
      if (z.layer === "contract" && z.customer) { await locationsApi.zoneDelete(z.customer.zone_id, note); toast(t(z.customer.linked ? "gze_unlinked" : "gze_contract_deleted"), "success"); }
      else { const r = await geozonesApi.saveChange({ kind: "delete", geozone_id: z.id, note }); toast(t(r.state === "applied" ? "gze_deleted" : "gze_sent"), "success"); }
      setDlg(null); setCard(null);
      await Promise.all([load(), loadReqs()]);
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const pickZone = useCallback((id: number, fly: boolean) => {
    setSelFolder(null); setVehId(null);
    geozonesApi.zone(id).then((c) => { setCard(c); if (fly) setFocus(`${id}-${Date.now()}`); }).catch(fail);
  }, [fail]);

  useEffect(() => {
    if (q.trim().length < 2) { setHits(null); return; }
    const h = setTimeout(() => geozonesApi.search(q.trim(), districtId).then(setHits).catch(fail), 250);
    return () => clearTimeout(h);
  }, [q, districtId, fail]);

  /** Papka bosildi: belgilanadi (xaritada ko'rinadi), xarita uning chizmasiga yoki ichidagilariga yaqinlashadi. */
  const focusFolder = (n: GzNode) => {
    setSelFolder(n.id); setCard(null); setVehId(null);
    setShown((s) => (s.has(n.id) ? s : new Set([...s, n.id])));
    geozonesApi.shapes([n.id], n.level === "district" && n.district_id ? [n.district_id] : []).then((r) => {
      const own = r.zones.filter((z) => z.node === n.id);
      if (layers && r.zones.length && !r.zones.some((z) => layers.has(z.layer))) setLayers(new Set([...layers, ...r.zones.map((z) => z.layer)]));  // papka tanlandi, lekin qatlami o'chiq
      if (r.zones.length) setFocusShapes({ zones: own.length ? own : r.zones, k: `f${n.id}-${Date.now()}` });
    }).catch(fail);
  };
  const openFolder = (id: number) => {
    setOpen((o) => { const x = new Set(o); for (let p = byId.get(id)?.parent_id ?? null; p != null; p = byId.get(p)?.parent_id ?? null) x.add(p); return x; });
    setHits(null); setQ("");
    const n = byId.get(id);
    if (n) focusFolder(n); else { setSelFolder(id); setCard(null); }
  };
  const openPlace = () => {
    if (districtId == null) return;
    setDlg({ kind: "place", data: null, off: new Set() });
    geozonesApi.placement(districtId).then((data) => setDlg((d) => (d?.kind === "place" ? { ...d, data } : d))).catch(fail);
  };
  useEffect(() => {  // chizma tanlash dialogida qidiruv
    if (dlg?.kind !== "shape" || dlg.q.trim().length < 2) return;
    const q2 = dlg.q.trim();
    const h = setTimeout(() => geozonesApi.search(q2, dlg.node.district_id ?? undefined)
      .then((hits) => setDlg((d) => (d?.kind === "shape" && d.q.trim() === q2 ? { ...d, hits } : d))).catch(fail), 250);
    return () => clearTimeout(h);
  }, [dlg, fail]);
  const toggleShown = (id: number) => setShown((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const run = async (fn: () => Promise<unknown>, ok: MessageKey) => {
    const area = dlg?.kind === "shape" && dlg.node.level === "district";
    try { await fn(); if (area) { resetBoundaries(); setMapV((v) => v + 1); } toast(t(ok), "success"); setDlg(null); await load(); if (card) pickZone(card.id, false); } catch (e) { fail(e); }
  };

  const rows: JSX.Element[] = [];
  const walk = (parent: number | null, depth: number) => {
    for (const n of kids.get(parent) ?? []) {
      const ch = kids.get(n.id) ?? [];
      const has = ch.length > 0 || (n.ungrouped ?? 0) > 0;
      const isOpen = open.has(n.id);
      rows.push(<Stack key={n.id} direction="row" alignItems="center" spacing={0.5} data-gz-node={n.name}
        sx={{ pl: `${4 + depth * 16}px`, pr: 0.5, minHeight: 32, bgcolor: selFolder === n.id ? "action.selected" : undefined }}>
        <IconButton size="small" sx={{ visibility: has ? "visible" : "hidden", p: 0.25 }} aria-label={isOpen ? t("gz_collapse") : t("gz_expand")}
          onClick={() => setOpen((o) => { const x = new Set(o); if (x.has(n.id)) x.delete(n.id); else x.add(n.id); return x; })}>
          <ChevronIcon fontSize="small" sx={{ transform: isOpen ? "rotate(90deg)" : "none", transition: "transform .15s" }} />
        </IconButton>
        <Checkbox size="small" sx={{ p: 0.25 }} checked={shown.has(n.id)} onChange={() => toggleShown(n.id)} inputProps={{ "aria-label": t("gz_show") }} />
        <FolderIcon fontSize="small" sx={{ color: n.kind === "sgroup" ? "success.main" : n.kind === "mahalla" ? "info.main" : "warning.main" }} />
        <Box component="button" onClick={() => focusFolder(n)} data-gz-name={n.name} sx={{ flex: 1, minWidth: 0, textAlign: "left", border: 0, bgcolor: "transparent",
          font: "inherit", fontSize: 13.5, fontWeight: 600, cursor: "pointer", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: "text.primary" }}>
          {n.name}</Box>
        {n.geozone_id != null && <Tooltip title={t("gz_has_shape")}><ShapeIcon sx={{ fontSize: 16, color: "primary.main" }} data-gz-shape={n.name} /></Tooltip>}
        {n.rules > 0 && <Tooltip title={t("gzr_has", { n: n.rules })}><LockIcon sx={{ fontSize: 16, color: "warning.main" }} data-gz-lock={n.name} /></Tooltip>}
        {n.kind === "sgroup" && <Tooltip title={t("gz_auto_hint")}><Chip size="small" label="SmartGPS" color="success" variant="outlined" sx={{ height: 20 }} /></Tooltip>}
        {n.kind === "mahalla" && <Tooltip title={t("gz_mahalla_hint")}><Chip size="small" label={t("gz_mfy")} color="info" variant="outlined" sx={{ height: 20 }} /></Tooltip>}
        {n.gone > 0 && <Tooltip title={t("gz_gone_hint")}><Chip size="small" label={t("gz_gone_n", { n: n.gone })} color="warning" sx={{ height: 20 }} /></Tooltip>}
        <Typography variant="caption" color="text.secondary" sx={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>
          {n.level === "group" ? `${fmt(n.own)} / ${fmt(n.total)}` : fmt(n.total)}</Typography>
        {(tree?.can_rules || (canGroups && (n.can_add || n.can_move || n.can_shape || n.can_delete))) && <IconButton size="small" sx={{ p: 0.25 }} aria-label={t("more")} data-gz-menu={n.name}
          onClick={(e) => setMenu({ el: e.currentTarget, node: n })}><MoreIcon fontSize="small" /></IconButton>}
      </Stack>);
      if (isOpen) {
        walk(n.id, depth + 1);
        if (n.level === "district" && n.district_id && (n.ungrouped ?? 0) > 0) {
          const u = U(n.district_id);
          rows.push(<Stack key={u} direction="row" alignItems="center" spacing={0.5} sx={{ pl: `${4 + (depth + 1) * 16 + 26}px`, minHeight: 32 }}>
            <Checkbox size="small" sx={{ p: 0.25 }} checked={shown.has(u)} onChange={() => toggleShown(u)} inputProps={{ "aria-label": t("gz_show") }} />
            <Typography variant="body2" sx={{ flex: 1, fontStyle: "italic" }} color="text.secondary">{t("gz_ungrouped")}</Typography>
            <Typography variant="caption" color="text.secondary">{fmt(n.ungrouped ?? 0)}</Typography>
          </Stack>);
        }
      }
    }
  };
  walk(null, 0);

  const folder = selFolder != null ? byId.get(selFolder) ?? null : null;
  const noBorder = (tree?.nodes ?? []).filter((n) => n.level === "district" && (n.geozone_id == null || n.shape_kind === "line"));
  const district = tree?.nodes.find((n) => n.level === "district" && n.district_id === districtId);
  // Ko'chirish / qo'shish uchun guruhlar ro'yxati (yo'li bilan)
  const targets = (pred: (n: GzNode) => boolean) => (tree?.nodes ?? []).filter(pred)
    .map((n) => ({ id: n.id, label: pathOf(n.id).slice(2).join(" › ") || n.name })).sort((a, b) => a.label.localeCompare(b.label));

  const onMap = veh.list.filter((v) => v.position).length;
  const header = (
      <Stack direction={{ xs: "column", sm: "row" }} alignItems={{ sm: "flex-end" }} spacing={1}>
        <Box sx={{ flex: 1 }}>
          <Typography variant="body2" color="text.secondary">
            {district ? t("gz_sub", { d: district.name, n: fmt(district.total) }) : t("gz_sub_all", { n: fmt(tree?.zones ?? 0) })}</Typography>
        </Box>
        {canGroups && districtId != null && <Tooltip title={t("gz_place_hint")}><Button variant="outlined" onClick={openPlace} data-action="gz-place">
          {t("gz_place")}</Button></Tooltip>}
        {canEdit && <Button variant="outlined" onClick={() => { setEd(null); setReqView(true); }} data-action="gz-requests">{t("gzq_btn", { n: reqs?.items.length ?? 0 })}</Button>}
      </Stack>
  );
  const layersBar = (
      <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" data-gz-layers>
        {(["all", ...LAYERS] as const).map((l) => <Chip key={l} clickable onClick={() => (l === "all" ? setLayers(null) : toggleLayer(l))}
          variant={(l === "all" ? !layers : layers?.has(l)) ? "filled" : "outlined"} color={(l === "all" ? !layers : layers?.has(l)) ? "primary" : "default"} data-layer={l}
          icon={l === "all" ? undefined : <Box component="span" sx={{ width: 10, height: 10, borderRadius: "3px", bgcolor: GZ_COLOR[l], ml: "8px !important" }} />}
          label={`${t(`gz_layer_${l}` as MessageKey)} ${counts[l] ?? 0}`} />)}
        {canLive && <Tooltip title={t("gz_veh_hint", { n: veh.list.length - onMap })}><Chip clickable data-gz-vehicles icon={<TruckIcon />}
          variant={showVeh ? "filled" : "outlined"} color={showVeh ? "success" : "default"} label={`${t("gz_veh")} ${onMap}/${veh.list.length}`}
          onClick={() => { localStorage.setItem("csw:gz-vehicles", showVeh ? "0" : "1"); setShowVeh(!showVeh); setVehId(null); }} /></Tooltip>}
      </Stack>
  );
  const districtName = (id: number) => tree?.nodes.find((n) => n.level === "district" && n.district_id === id)?.name;
  const pickVehicle = (v: LiveVehicle) => {
    if (vehId === v.id) { setVehId(null); return; }
    setCard(null); setSelFolder(null); setShowVeh(true); setVehId(v.id); setDay(localDay());
    if (v.position) setGo({ pts: [[v.position.lat, v.position.lng]], k: `v${v.id}-${Date.now()}` });
  };
  const treeBody = <>
          <Box sx={{ p: 1.25, borderBottom: 1, borderColor: "divider" }}>
            <TextField size="small" fullWidth label={t("gz_search")} value={q} onChange={(e) => setQ(e.target.value)} id="gz-search" />
          </Box>
          <Box sx={{ overflow: "auto", py: 0.5, flex: 1 }}>
            {!tree && <Box sx={{ p: 2, textAlign: "center" }}><CircularProgress size={24} /></Box>}
            {hits ? (hits.length ? hits.map((h) => <Box key={h.id} component="button" data-gz-hit={h.name} onClick={() => pickZone(h.id, true)}
              sx={{ display: "block", width: "100%", textAlign: "left", border: 0, bgcolor: card?.id === h.id ? "action.selected" : "transparent", px: 1.5, py: 0.75,
                font: "inherit", cursor: "pointer", "&:hover": { bgcolor: "action.hover" } }}>
              <Typography variant="body2" fontWeight={600}>{h.name ?? `#${h.id}`}</Typography>
              <Typography variant="caption" color="text.secondary">{h.folders.map((f) => f.path.slice(-2).join(" › ")).join(" · ") || t("gz_ungrouped")}</Typography>
            </Box>) : <Typography color="text.secondary" sx={{ p: 2 }}>{t("gz_nothing")}</Typography>) : rows}
          </Box>
  </>;
  const sideBody = <>
    {canLive && <Tabs value={side} onChange={(_, v) => setSide(v)} variant="fullWidth" sx={{ borderBottom: 1, borderColor: "divider", minHeight: 42, flexShrink: 0 }}>
      <Tab value="veh" label={`${t("map_side_veh")} · ${veh.list.length}`} data-map-side="veh" sx={{ minHeight: 42 }} />
      <Tab value="zones" label={t("gz_nav")} data-map-side="zones" sx={{ minHeight: 42 }} />
    </Tabs>}
    {side === "veh" ? <VehicleList list={veh.list} ready={veh.ready} staleMs={veh.staleMs} selected={vehId} onPick={pickVehicle}
      districtName={districtId == null ? districtName : undefined} /> : treeBody}
  </>;
  const vehicle = showVeh && vehId != null ? veh.list.find((v) => v.id === vehId) ?? null : null;
  const oldDraft = useMemo(() => (ed?.zone ? draftOf(ed.zone) : null), [ed?.zone]);
  const canContract = can("customers.location_confirm") && !closed("gps_locations", card?.district_id ?? undefined);
  const isContract = card?.layer === "contract" && !!card.customer;
  const cardBody = ed ? <ZoneForm title={ed.zone ? t("gze_edit_title", { z: ed.zone.name ?? "" }) : t("gze_new_title", { f: ed.folder?.name ?? "" })} value={ed.f}
    onChange={(f) => setEd({ ...ed, f })} old={ed.zone ? oldDraft : null} lockName={ed.zone?.layer === "contract"} noteMin={ed.zone ? tree?.note_min ?? 15 : 0}
    withType={!ed.zone && !stick(ed.folder, ed.f)} busy={busy} onSave={saveEdit} onCancel={() => setEd(null)}
    saveLabel={t(tree?.can_rules || ed.zone?.layer === "contract" || (ed.zone ? ed.zone.rights.auto && !ed.zone.once : false) ? "save" : "gze_send")}
    hint={ed.zone?.layer === "contract" ? t("gze_contract_hint") : ed.zone && (ed.zone.layer === "msp" || ed.zone.layer === "kon") ? t("gze_visits_hint") : ed.zone?.once ? t("gze_once_hint")
      : ed.folder?.kind === "mahalla" && ed.f.kind === "line" ? t("gze_stick_hint") : undefined} /> : vehicle ? <VehicleInfo v={vehicle} staleMs={veh.staleMs} district={districtName(vehicle.district_id)}
    onClose={() => setVehId(null)} day={day} onDay={(d) => { fitTrack.current = true; setDay(d); }} track={track} /> : (card || folder) ? <>
            <Stack direction="row" alignItems="flex-start">
              <Box sx={{ flex: 1, minWidth: 0 }}>
                <Typography variant="caption" color="text.secondary">
                  {card ? card.district : folder ? pathOf(folder.id).slice(0, -1).slice(-3).join(" › ") || t("gz_root") : ""}</Typography>
                <Typography variant="subtitle1" fontWeight={700} sx={{ wordBreak: "break-word" }}>{card ? card.name ?? `#${card.id}` : folder?.name}</Typography>
              </Box>
              <IconButton size="small" aria-label={t("close")} onClick={() => { setCard(null); setSelFolder(null); }}><CloseIcon fontSize="small" /></IconButton>
            </Stack>
            {card && <Stack spacing={1} sx={{ mt: 1 }}>
              {card.pending && <Alert severity="warning" sx={{ py: 0 }} data-gz-pending action={(card.pending.mine || tree?.can_rules) && canEdit
                ? <Button size="small" onClick={() => setReqView(true)}>{t("gze_open")}</Button> : undefined}>{t("gze_pending")}: {t(`gzq_k_${card.pending.kind}` as MessageKey)}</Alert>}
              {card.gone_at && <Alert severity="warning" sx={{ py: 0 }}>{t("gz_card_gone")}</Alert>}
              {card.node && <Alert severity="info" sx={{ py: 0 }} action={<Button size="small" onClick={() => openFolder(card.node!.id)} data-action="gz-open-node">
                {t("gz_open_folder")}</Button>}>{t("gz_is_node", { f: card.node.name })}</Alert>}
              <Box sx={{ display: "grid", gridTemplateColumns: "120px 1fr", gap: "4px 10px", fontSize: 13 }}>
                <Typography variant="body2" color="text.secondary">{t("gz_kind")}</Typography><Typography variant="body2">{card.kind_uz} · {t(`gz_layer_${card.layer}` as MessageKey)}</Typography>
                {card.area_m2 != null && <><Typography variant="body2" color="text.secondary">{t("gz_area")}</Typography>
                  <Typography variant="body2">{card.area_m2 >= 10000 ? `${(card.area_m2 / 10000).toFixed(2)} ga` : `${fmt(card.area_m2)} m²`}</Typography></>}
                {card.perimeter_m != null && <><Typography variant="body2" color="text.secondary">{card.kind === "line" ? t("gz_length") : t("gz_perimeter")}</Typography>
                  <Typography variant="body2">{card.perimeter_m >= 1000 ? `${(card.perimeter_m / 1000).toFixed(2)} km` : `${fmt(card.perimeter_m)} m`}</Typography></>}
                {card.radius_m != null && card.kind === "circle" && <><Typography variant="body2" color="text.secondary">{t("gz_radius")}</Typography>
                  <Typography variant="body2">{Math.round(card.radius_m)} m</Typography></>}
                {card.mahallas.length > 0 && <><Typography variant="body2" color="text.secondary">{t("gz_mahalla")}</Typography>
                  <Typography variant="body2">{card.mahallas.map((m) => m.name).join(", ")}</Typography></>}
                {card.customer && <><Typography variant="body2" color="text.secondary">{t("gz_customer")}</Typography>
                  <Typography variant="body2">{card.customer.name}{card.customer.linked ? ` · ${t("cz_linked")}` : ""}</Typography></>}
                <Typography variant="body2" color="text.secondary">{t("gz_versions")}</Typography><Typography variant="body2">{card.versions.length}</Typography>
              </Box>
              <Typography variant="body2" fontWeight={600}>{t("gz_groups_of", { n: card.folders.length })}</Typography>
              {card.folders.map((f) => { const node = byId.get(f.id); return <Stack key={f.id} direction="row" alignItems="center" spacing={0.5}>
                <Typography variant="body2" sx={{ flex: 1 }}>{f.path.slice(2).join(" › ")}</Typography>
                {canGroups && node && node.can_items && !f.locked && <Tooltip title={t("gz_remove_from")}><IconButton size="small" data-gz-unfile={f.id}
                  onClick={() => run(() => geozonesApi.setItems(f.id, [], [card.id]), "gz_removed")}><CloseIcon fontSize="small" /></IconButton></Tooltip>}
              </Stack>; })}
              {!card.folders.length && <Typography variant="body2" color="text.secondary">{t("gz_ungrouped")}</Typography>}
              {canGroups && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
                <Button size="small" variant="outlined" data-action="gz-add" onClick={() => setDlg({ kind: "add", zone: card, to: "" })}>{t("gz_add_to")}</Button>
                {!card.node && <Tooltip title={t("gz_make_node_hint")}><Button size="small" variant="outlined" data-action="gz-make-node" onClick={() => {
                  const first = card.folders.map((f) => byId.get(f.id)).find((n) => n && n.can_add && n.kind !== "sgroup");
                  const dn = tree?.nodes.find((n) => n.level === "district" && n.district_id === card.district_id);
                  setDlg({ kind: "node", zone: card, to: first?.id ?? dn?.id ?? "" });
                }}>{t("gz_make_node")}</Button></Tooltip>}
              </Stack>}
              {tree?.can_rules ? <Button size="small" variant="outlined" startIcon={<LockIcon />} sx={{ alignSelf: "flex-start" }} data-action="gz-rules"
                onClick={() => setRules({ geozone_id: card.id })}>{t("gzr_btn")}{card.rules ? ` · ${card.rules}` : ""}</Button>
                : <Box data-gz-rights><Typography variant="body2" fontWeight={600} sx={{ mb: 0.5 }}>{t("gzr_mine")}</Typography>
                  <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap">
                    {(["edit", "delete", "auto"] as const).map((a) => <Chip key={a} size="small" variant="outlined" color={card.rights[a] ? "success" : "default"}
                      label={`${t(`gzr_a_${a}` as MessageKey)}: ${card.rights[a] ? t("gzr_open") : t("gzr_closed")}`} />)}</Stack></Box>}
              {canEdit && !card.pending && (!isContract || canContract) && (card.rights.edit || card.once || card.rights.delete) && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
                {(card.rights.edit || card.once) && !(isContract && card.kind === "line") && <Button size="small" variant="contained" disableElevation data-action="gze-edit" onClick={() => startEdit(card)}>
                  {t("gze_edit")}{!card.rights.edit && card.once ? ` · ${t("gzr_once")}` : ""}</Button>}
                {card.rights.delete && <Button size="small" variant="outlined" color="error" data-action="gze-delete" onClick={() => setDlg({ kind: "zdel", zone: card, note: "" })}>
                  {t(isContract && card.customer!.linked ? "gze_unlink" : "gz_delete")}</Button>}
              </Stack>}
              {card.crm_only && <Typography variant="caption" color="text.secondary">{t("gze_crm_only")}</Typography>}
              {card.write && <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" data-gz-write={card.write.state}>
                <Typography variant="body2" color="text.secondary">SmartGPS</Typography>
                <Chip size="small" color={WRITE_COLOR[card.write.state]} label={t(`gzw_s_${card.write.state}` as MessageKey)} />
                {card.write.state === "error" && canEdit && <Button size="small" data-action="gzw-retry" onClick={() => geozonesApi.retryWrite(card.write!.id)
                  .then(() => { toast(t("gzw_queued"), "success"); pickZone(card.id, false); }).catch(fail)}>{t("gzw_retry")}</Button>}
                {card.write.state === "drift" && tree?.can_rules && <Button size="small" onClick={() => setReqView(true)}>{t("gze_open")}</Button>}
                {card.write.state !== "ok" && (card.write.error || !card.write.connected) && <Typography variant="caption" color="text.secondary" sx={{ width: "100%" }}>
                  {card.write.connected ? card.write.error : t("gzw_off")}</Typography>}
              </Stack>}
            </Stack>}
            {folder && <Stack spacing={1} sx={{ mt: 1 }}>
              <Box sx={{ display: "grid", gridTemplateColumns: "150px 1fr", gap: "4px 10px" }}>
                <Typography variant="body2" color="text.secondary">{t("gz_sub_groups")}</Typography><Typography variant="body2">{(kids.get(folder.id) ?? []).length}</Typography>
                <Typography variant="body2" color="text.secondary">{t("gz_own")}</Typography><Typography variant="body2">{fmt(folder.own)}</Typography>
                <Typography variant="body2" color="text.secondary">{t("gz_total")}</Typography><Typography variant="body2">{fmt(folder.total)}</Typography>
              </Box>
              {folder.kind === "sgroup" && <Alert severity="info" sx={{ py: 0 }}>{t("gz_auto_hint")}</Alert>}
              {folder.kind === "mahalla" && <Alert severity="info" sx={{ py: 0 }}>{t("gz_mahalla_hint")}</Alert>}
              <Stack direction="row" alignItems="center" spacing={1}>
                <ShapeIcon fontSize="small" color={folder.geozone_id ? "primary" : "disabled"} />
                <Typography variant="body2" sx={{ flex: 1 }}>{folder.geozone_id ? t("gz_shape_has") : t("gz_shape_none")}</Typography>
                {folder.geozone_id != null && <Button size="small" onClick={() => pickZone(folder.geozone_id!, true)} data-action="gz-shape-open">{t("gz_shape_open")}</Button>}
              </Stack>
              <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap">
                <Button size="small" variant="contained" disableElevation onClick={() => setShown(new Set([folder.id]))}>{t("gz_only_this")}</Button>
                {canEdit && folder.can_add && folder.district_id != null && folder.kind !== "sgroup" && <Button size="small" variant="outlined" data-action="gze-new"
                  onClick={() => startCreate(folder)}>{t("gze_new")}</Button>}
                {canGroups && folder.can_add && <Button size="small" variant="outlined" onClick={() => setDlg({ kind: "create", node: folder, name: "" })}>{t("gz_new_sub")}</Button>}
                {canGroups && folder.can_shape && <Button size="small" variant="outlined" data-action="gz-shape"
                  onClick={() => setDlg({ kind: "shape", node: folder, q: "", hits: null })}>{t("gz_shape_set")}</Button>}
                {tree?.can_rules && <Button size="small" variant="outlined" startIcon={<LockIcon />} data-action="gz-rules"
                  onClick={() => setRules({ folder_id: folder.id })}>{t("gzr_btn")}{folder.rules ? ` · ${folder.rules}` : ""}</Button>}
              </Stack>
            </Stack>}
  </> : null;
  const map = (
    <Suspense fallback={<Box sx={{ height: 640, display: "grid", placeItems: "center" }}><CircularProgress /></Box>}>
      <GeozoneMap key={mapV} live={canLive ? { scope: liveScope, show: showVeh, selected: vehId, onData: onVehData,
        onPick: (id) => { if (ed) return; setCard(null); setSelFolder(null); setDay(localDay()); setVehId(id); } } : undefined} districts={districtId != null ? [districtId] : undefined} ghosts={ghosts} track={vehicle ? trackPts : undefined} go={go}
        edit={ed ? { kind: ed.f.kind, value: ed.f.draft, width: ed.f.width, onChange: (draft) => setEd((x) => x && { ...x, f: { ...x.f, draft } }) } : undefined} zones={visible} selected={card?.id ?? null} onPick={(id) => pickZone(id, true)} focusKey={focus} focus={focusShapes}
        fitKey={fitKey} full={full} onFull={setFull} padRight={full ? 440 : ed ? 0 : 400}
        overlay={<>
          <Bento id="gz-bento" sx={{ top: 12, left: 56, width: 380, maxHeight: "calc(100% - 24px)", display: "flex", flexDirection: "column" }}>
            <Box sx={{ p: 1.25, pb: 0.75 }}>
              <Stack direction="row" alignItems="center" spacing={1}>
                <Typography fontWeight={700} sx={{ flex: 1 }}>{district?.name ?? t("map_nav")}</Typography>
                {canGroups && districtId != null && <Button size="small" variant="outlined" onClick={openPlace}>{t("gz_place")}</Button>}
              </Stack>
              <Box sx={{ mt: 1, "& .MuiChip-root": { height: 24 } }}>{layersBar}</Box>
            </Box>
            {sideBody}
          </Bento>
          {cardBody && <Paper elevation={8} sx={{ position: "absolute", top: 12, right: 56, width: 360, zIndex: 1100, p: 2, maxHeight: "calc(100% - 24px)", overflow: "auto" }}
            data-gz-card={vehicle ? "vehicle" : card ? "zone" : "folder"}>{cardBody}</Paper>}
        </>} />
    </Suspense>
  );

  if (reqView) return (
    <Stack spacing={1.5}>
      <Stack direction="row" spacing={1} alignItems="center"><Typography variant="h6" fontWeight={700} sx={{ flex: 1 }}>{t(tree?.can_rules ? "gzq_title" : "gzq_mine")}</Typography>
        <Button onClick={() => { setReqView(false); setCard(null); }} data-action="gzq-back">{t("gzq_back")}</Button></Stack>
      <GeozoneRequests districtId={districtId} onChanged={() => { resetBoundaries(); load(); loadReqs(); }} />
    </Stack>
  );
  return (
    <Stack spacing={1.5} id="geozones">
      {canLive && veh.ready && <LiveStale list={veh.list} staleMs={veh.staleMs} />}
      {header}
      {tree?.can_rules && noBorder.length > 0 && <Alert severity="warning" data-gz-noborder action={noBorder.length === 1 && canGroups && noBorder[0].can_shape
        ? <Button size="small" onClick={() => setDlg({ kind: "shape", node: noBorder[0], q: "", hits: null })}>{t("gz_shape_set")}</Button> : undefined}>
        {t("map_no_border", { list: noBorder.map((n) => n.name).join(", ") })}</Alert>}
      {layersBar}
      <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} alignItems="stretch">
        <Paper variant="outlined" sx={{ width: { md: 400 }, flexShrink: 0, display: "flex", flexDirection: "column", maxHeight: 720 }}>
          {ed && !full ? <Box sx={{ p: 2 }}>{cardBody}</Box> : sideBody}
        </Paper>
        <Box sx={{ flex: 1, minWidth: 0, position: "relative" }}>
          {truncated && <Alert severity="info" sx={{ mb: 1 }}>{t("gz_truncated")}</Alert>}
          {loading && <CircularProgress size={22} sx={{ position: "absolute", top: 12, left: 56, zIndex: 1000 }} />}
          {map}
          {cardBody && !full && !ed && <Paper elevation={6} sx={{ position: { md: "absolute" }, top: 12, right: 56, width: { md: 340 }, zIndex: 1000, p: 2, mt: { xs: 1.5, md: 0 },
            maxHeight: 600, overflow: "auto" }} data-gz-card={vehicle ? "vehicle" : card ? "zone" : "folder"}>{cardBody}</Paper>}
        </Box>
      </Stack>

      <Menu anchorEl={menu?.el} open={!!menu} onClose={() => setMenu(null)}>
        {menu && [
          menu.node.can_add && <MenuItem key="c" data-gz-act="create" onClick={() => { setDlg({ kind: "create", node: menu.node, name: "" }); setMenu(null); }}>{t("gz_new_sub")}</MenuItem>,
          menu.node.can_edit && <MenuItem key="r" data-gz-act="rename" onClick={() => { setDlg({ kind: "rename", node: menu.node, name: menu.node.name }); setMenu(null); }}>{t("gz_rename")}</MenuItem>,
          menu.node.can_shape && <MenuItem key="s" data-gz-act="shape" onClick={() => { setDlg({ kind: "shape", node: menu.node, q: "", hits: null }); setMenu(null); }}>{t("gz_shape_set")}</MenuItem>,
          menu.node.can_move && <MenuItem key="m" data-gz-act="move" onClick={() => { setDlg({ kind: "move", node: menu.node, to: "" }); setMenu(null); }}>{t("gz_move")}</MenuItem>,
          tree?.can_rules && <MenuItem key="p" data-gz-act="rules" onClick={() => { setRules({ folder_id: menu.node.id }); setMenu(null); }}>{t("gzr_btn")}</MenuItem>,
          menu.node.can_delete && <MenuItem key="d" data-gz-act="delete" sx={{ color: "error.main" }} onClick={() => { setDlg({ kind: "delete", node: menu.node, note: "" }); setMenu(null); }}>{t("gz_delete")}</MenuItem>,
        ].filter(Boolean)}
      </Menu>

      {rules && <ZoneRules target={rules} onClose={() => setRules(null)} onSaved={() => { load(); if (card) pickZone(card.id, false); }} />}

      <Dialog open={!!dlg} onClose={() => setDlg(null)} fullWidth maxWidth={dlg?.kind === "place" ? "md" : "sm"}>
        {dlg && (dlg.kind === "create" || dlg.kind === "rename") && <>
          <DialogTitle>{dlg.kind === "create" ? t("gz_new_sub_in", { f: dlg.node.name }) : t("gz_rename")}</DialogTitle>
          <DialogContent><TextField autoFocus fullWidth label={t("gz_name")} sx={{ mt: 1 }} value={dlg.name} inputProps={{ maxLength: 200 }}
            onChange={(e) => setDlg({ ...dlg, name: e.target.value })} id="gz-name" /></DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button variant="contained" disabled={!dlg.name.trim()} data-action="gz-save" onClick={() => run(() => dlg.kind === "create"
              ? geozonesApi.createFolder(dlg.node.id, dlg.name) : geozonesApi.updateFolder(dlg.node.id, { name: dlg.name }), "gz_saved")}>{t("save")}</Button></DialogActions>
        </>}
        {dlg?.kind === "move" && (() => { const sub = subtree(dlg.node.id); const opts = targets((n) => n.district_id === dlg.node.district_id && !sub.has(n.id)
          && n.id !== dlg.node.parent_id && n.can_add && (n.level === "group" || n.level === "district")); return <>
          <DialogTitle>{t("gz_move_title", { f: dlg.node.name })}</DialogTitle>
          <DialogContent><TextField select fullWidth sx={{ mt: 1 }} label={t("gz_move_to")} value={dlg.to} id="gz-move-to"
            onChange={(e) => setDlg({ ...dlg, to: Number(e.target.value) })}>
            {opts.map((o) => <MenuItem key={o.id} value={o.id}>{o.label}</MenuItem>)}</TextField></DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button variant="contained" disabled={dlg.to === ""} data-action="gz-save" onClick={() => run(() => geozonesApi.updateFolder(dlg.node.id,
              { parent_id: Number(dlg.to) }), "gz_saved")}>{t("gz_move")}</Button></DialogActions></>; })()}
        {dlg?.kind === "delete" && <>
          <DialogTitle>{t("gz_delete_title", { f: dlg.node.name })}</DialogTitle>
          <DialogContent>
            <Alert severity="warning" sx={{ mb: 1.5 }}>{t("gz_delete_hint", { g: (kids.get(dlg.node.id) ?? []).length, z: dlg.node.own,
              p: byId.get(dlg.node.parent_id ?? -1)?.name ?? "" })}</Alert>
            <TextField fullWidth multiline minRows={2} label={t("gz_note", { n: tree?.note_min ?? 15 })} value={dlg.note} id="gz-note"
              onChange={(e) => setDlg({ ...dlg, note: e.target.value })} />
          </DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button color="error" variant="contained" disabled={dlg.note.trim().length < (tree?.note_min ?? 15)} data-action="gz-delete"
              onClick={() => run(() => geozonesApi.deleteFolder(dlg.node.id, dlg.note), "gz_deleted")}>{t("gz_delete")}</Button></DialogActions>
        </>}
        {dlg?.kind === "zdel" && (() => { const c = dlg.zone.layer === "contract" && dlg.zone.customer; const min = tree?.note_min ?? 15; return <>
          <DialogTitle>{t("gze_del_title", { z: dlg.zone.name ?? "" })}</DialogTitle>
          <DialogContent>
            <Alert severity="warning" sx={{ mb: 1.5 }}>{t(c ? (c.linked ? "gze_del_unlink" : "gze_del_contract") : tree?.can_rules || dlg.zone.rights.auto ? "gze_del_now" : "gze_del_ask")}</Alert>
            <TextField autoFocus fullWidth multiline minRows={2} label={t("gz_note", { n: min })} value={dlg.note} id="gze-del-note" inputProps={{ maxLength: 500 }}
              onChange={(e) => setDlg({ ...dlg, note: e.target.value })} />
          </DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button color="error" variant="contained" disabled={busy || dlg.note.trim().length < min} data-action="gze-del-ok" onClick={() => removeZone(dlg.zone, dlg.note)}>
              {t(c || tree?.can_rules || dlg.zone.rights.auto ? (c && c.linked ? "gze_unlink" : "gz_delete") : "gze_send")}</Button></DialogActions></>; })()}
        {dlg?.kind === "add" && (() => { const have = new Set(dlg.zone.folders.map((f) => f.id)); const opts = targets((n) => n.can_items
          && (n.level === "group" || n.level === "district") && n.district_id === dlg.zone.district_id && !have.has(n.id) && n.geozone_id !== dlg.zone.id); return <>
          <DialogTitle>{t("gz_add_title", { z: dlg.zone.name ?? "" })}</DialogTitle>
          <DialogContent><TextField select fullWidth sx={{ mt: 1 }} label={t("gz_add_to")} value={dlg.to} id="gz-add-to"
            onChange={(e) => setDlg({ ...dlg, to: Number(e.target.value) })}>
            {opts.map((o) => <MenuItem key={o.id} value={o.id}>{o.label}</MenuItem>)}</TextField>
            {!opts.length && <Typography color="text.secondary" sx={{ mt: 1 }}>{t("gz_add_none")}</Typography>}</DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button variant="contained" disabled={dlg.to === ""} data-action="gz-save" onClick={() => run(() => geozonesApi.setItems(Number(dlg.to), [dlg.zone.id], []),
              "gz_added")}>{t("gz_add")}</Button></DialogActions></>; })()}
        {dlg?.kind === "node" && (() => { const opts = targets((n) => n.can_add && n.district_id === dlg.zone.district_id
          && (n.level === "group" || n.level === "district")); return <>
          <DialogTitle>{t("gz_make_node_title", { z: dlg.zone.name ?? "" })}</DialogTitle>
          <DialogContent>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("gz_make_node_hint")}</Typography>
            <TextField select fullWidth label={t("gz_move_to")} value={dlg.to} id="gz-node-to" onChange={(e) => setDlg({ ...dlg, to: Number(e.target.value) })}>
              {opts.map((o) => <MenuItem key={o.id} value={o.id}>{o.label}</MenuItem>)}</TextField></DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button variant="contained" disabled={dlg.to === ""} data-action="gz-save" onClick={async () => {
              try { const r = await geozonesApi.makeNode(dlg.zone.id, Number(dlg.to)); toast(t("gz_node_made"), "success"); setDlg(null); await load(); openFolder(r.id); }
              catch (e) { fail(e); }
            }}>{t("gz_make_node")}</Button></DialogActions></>; })()}
        {dlg?.kind === "shape" && <>
          <DialogTitle>{t("gz_shape_title", { f: dlg.node.name })}</DialogTitle>
          <DialogContent>
            <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("gz_shape_hint")}</Typography>
            <TextField autoFocus fullWidth size="small" label={t("gz_search")} value={dlg.q} id="gz-shape-q" onChange={(e) => setDlg({ ...dlg, q: e.target.value, hits: null })} />
            <Box sx={{ mt: 1, maxHeight: 320, overflow: "auto" }}>
              {(dlg.hits ?? []).filter((h) => h.kind !== "line").map((h) => <Box key={h.id} component="button" data-gz-shape-hit={h.name}
                onClick={() => run(() => geozonesApi.setShape(dlg.node.id, h.id), "gz_saved")}
                sx={{ display: "block", width: "100%", textAlign: "left", border: 0, bgcolor: "transparent", px: 1, py: 0.75, font: "inherit", cursor: "pointer",
                  borderRadius: 1, "&:hover": { bgcolor: "action.hover" } }}>
                <Typography variant="body2" fontWeight={600}>{h.name ?? `#${h.id}`}</Typography>
                <Typography variant="caption" color="text.secondary">{h.folders.map((f) => f.path.slice(-2).join(" › ")).join(" · ") || t("gz_ungrouped")}</Typography>
              </Box>)}
              {dlg.hits && !dlg.hits.length && <Typography color="text.secondary" sx={{ p: 1 }}>{t("gz_nothing")}</Typography>}
            </Box>
          </DialogContent>
          <DialogActions>
            {dlg.node.geozone_id != null && <Button color="error" sx={{ mr: "auto" }} data-action="gz-shape-clear"
              onClick={() => run(() => geozonesApi.setShape(dlg.node.id, null), "gz_saved")}>{t("gz_shape_clear")}</Button>}
            <Button onClick={() => setDlg(null)}>{t("cancel")}</Button></DialogActions>
        </>}
        {dlg?.kind === "place" && (() => { const items = dlg.data?.items ?? []; const n = items.filter((i) => !dlg.off.has(i.zone_id)).length; return <>
          <DialogTitle>{t("gz_place_title")}</DialogTitle>
          <DialogContent>
            {!dlg.data ? <Box sx={{ p: 3, textAlign: "center" }}><CircularProgress /></Box> : <>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 1 }}>{t("gz_place_sum", { c: dlg.data.candidates, m: items.length, u: dlg.data.unplaced })}</Typography>
              {items.length > 0 && <Stack direction="row" alignItems="center" sx={{ borderBottom: 1, borderColor: "divider", pb: 0.5 }}>
                <Checkbox size="small" checked={!dlg.off.size} indeterminate={dlg.off.size > 0 && dlg.off.size < items.length}
                  onChange={() => setDlg({ ...dlg, off: dlg.off.size ? new Set() : new Set(items.map((i) => i.zone_id)) })} inputProps={{ "aria-label": t("gz_place_all") }} />
                <Typography variant="caption" color="text.secondary" sx={{ flex: 1 }}>{t("gz_place_col_zone")}</Typography>
                <Typography variant="caption" color="text.secondary" sx={{ flex: 1 }}>{t("gz_place_col_to")}</Typography>
              </Stack>}
              <Box sx={{ maxHeight: 420, overflow: "auto" }}>
                {items.map((i) => <Stack key={i.zone_id} direction="row" alignItems="center" data-gz-place={i.name} sx={{ minHeight: 34 }}>
                  <Checkbox size="small" checked={!dlg.off.has(i.zone_id)} onChange={() => { const off = new Set(dlg.off); if (off.has(i.zone_id)) off.delete(i.zone_id); else off.add(i.zone_id); setDlg({ ...dlg, off }); }} />
                  <Stack direction="row" alignItems="center" spacing={0.75} sx={{ flex: 1, minWidth: 0 }}>
                    <Box component="span" sx={{ width: 10, height: 10, borderRadius: "3px", bgcolor: GZ_COLOR[i.layer], flexShrink: 0 }} />
                    <Typography variant="body2" noWrap>{i.name ?? `#${i.zone_id}`}</Typography>
                  </Stack>
                  <Typography variant="body2" sx={{ flex: 1, minWidth: 0 }} noWrap title={i.path.join(" › ")}>→ {i.path.join(" › ")}</Typography>
                </Stack>)}
              </Box>
            </>}
          </DialogContent>
          <DialogActions><Button onClick={() => setDlg(null)}>{t("cancel")}</Button>
            <Button variant="contained" disabled={!n} data-action="gz-place-apply" onClick={() => run(() => geozonesApi.place(items.filter((i) => !dlg.off.has(i.zone_id))
              .map((i) => ({ zone_id: i.zone_id, folder_id: i.folder_id }))), "gz_placed")}>{t("gz_place_apply", { n })}</Button></DialogActions></>; })()}
      </Dialog>
    </Stack>
  );
}

const draftOf = (z: GzZoneCard): GzDraft => ({ kind: z.kind, coords: z.coords, radius: z.radius_m, width: z.width_m });
function inRing([y, x]: [number, number], ring: [number, number][]) {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [yi, xi] = ring[i], [yj, xj] = ring[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}

/** Xaritada bosilgan mashina: holati, tezligi, haydovchisi, oxirgi signal (M2). */
