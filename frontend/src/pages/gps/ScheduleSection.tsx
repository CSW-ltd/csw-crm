import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Autocomplete, Box, Button, ButtonBase, Checkbox, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle,
  FormControlLabel, IconButton, InputAdornment, Menu, MenuItem, Paper, Popover, Select, Stack, Table, TableBody, TableCell, TableContainer,
  TableHead, TableRow, TextField, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import CopyIcon from "@mui/icons-material/ContentCopy";
import DeleteIcon from "@mui/icons-material/DeleteOutline";
import EditIcon from "@mui/icons-material/EditOutlined";
import PrevIcon from "@mui/icons-material/ChevronLeft";
import NextIcon from "@mui/icons-material/ChevronRight";
import GroupsIcon from "@mui/icons-material/Workspaces";
import SearchIcon from "@mui/icons-material/Search";
import UploadIcon from "@mui/icons-material/UploadFile";
import FullIcon from "@mui/icons-material/OpenInFull";
import RecalcIcon from "@mui/icons-material/Autorenew";
import { gpsApi } from "@/api/endpoints";
import { WaybillPile } from "@/components/gps/Waybills";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { GpsObjectKind, MahallaGroup, MapLayers, RecalcState, ScheduleDay, ScheduleFact, ScheduleRow, ScheduleWeekDay, Service, SvodkaPreview } from "@/types";

const localDay = (offset = 0, from?: string) => {
  const base = from ? Date.parse(from + "T12:00:00Z") : Date.now() + 5 * 3600_000;
  return new Date(base + offset * 86_400_000).toISOString().slice(0, 10);
};
const dmy = (iso: string) => iso.split("-").reverse().join(".");

/** Qator holati: jismoniy (mahallalar bilan) / yuridik (korxonalar) / chiqmaydi (sabab bilan, W3a) / belgilanmagan. */
type Mode = Service | "off" | "repair" | "none";
/** G2: wasRepair — kun ochilganda nosoz edi (repairFrom dan); closeReason — «Nosozdan chiqarish» izohi. */
interface Line { vehicle_id: number; plate: string; driver_id: number | null; mode: Mode; mahalla_ids: number[]; object_ids: number[];
  note: string | null; reason: string; driver_text?: string | null; task?: string | null;
  wasRepair?: boolean; repairFrom?: string; closeReason?: string }
const REASON_MIN = 10;
const sorted = (a: number[]) => [...a].sort((x, y) => x - y);
const snap = (l: Line) => JSON.stringify([l.driver_id, l.mode, sorted(l.mahalla_ids), sorted(l.object_ids), l.note,
  l.mode === "off" || (l.mode === "repair" && !l.wasRepair) ? l.reason : "", l.wasRepair && l.mode !== "repair" ? l.closeReason : ""]);
const working = (l: Line) => l.mode === "individual" || l.mode === "legal";
const WD = ["Du", "Se", "Ch", "Pa", "Ju", "Sh", "Ya"];
const monday = (iso: string) => { const d = new Date(iso + "T12:00:00Z"); return localDay(-((d.getUTCDay() + 6) % 7), iso); };
/** Shu sondan ko'p obyekt biriktirilsa — katakda bitta «N ta» chip (v3 kabi). */
const MANY = 6;

/** Tumanning barcha faol mashinalari — qator: ishlaydiganlar (jadval tartibida), «Chiqmaydi», keyin belgilanmaganlar. */
function toLines(d: ScheduleDay): Line[] {
  const by = new Map(d.rows.map((r) => [r.vehicle_id, r]));
  const off = new Map((d.off ?? []).map((o) => [o.vehicle_id, o.reason]));
  const rep = new Map((d.repairs ?? []).map((o) => [o.vehicle_id, o]));
  const ids = new Set(d.vehicles.map((v) => v.id));
  const on = d.rows.filter((r) => ids.has(r.vehicle_id)).map((r) => r.vehicle_id);
  const rest = d.vehicles.map((v) => v.id).filter((id) => !by.has(id));
  const order = [...on, ...rest.filter((id) => rep.has(id)), ...rest.filter((id) => !rep.has(id) && off.has(id)),
    ...rest.filter((id) => !rep.has(id) && !off.has(id))];
  return order.map((id) => {
    const r = by.get(id), v = d.vehicles.find((x) => x.id === id)!, rp = rep.get(id);
    return { vehicle_id: id, plate: v.plate, driver_id: r?.driver_id ?? null,
      mode: r ? r.service : rp ? "repair" : off.has(id) ? "off" : "none",
      mahalla_ids: r?.mahalla_ids ?? [], object_ids: r?.object_ids ?? [], note: r?.mahallas ?? null, reason: rp ? rp.reason : off.get(id) ?? "",
      driver_text: r?.driver_text ?? null, task: r?.task ?? null, wasRepair: !!rp, repairFrom: rp?.from_day, closeReason: "" };
  });
}

// mavzu ranglari — yorug' va qorong'i mavzuda ham o'qiladi
const MODE_COLOR: Record<Mode, string> = { individual: "success.main", legal: "info.main", off: "text.secondary", repair: "warning.main",
  none: "text.disabled" };
const KIND_COLOR: Record<GpsObjectKind, "error" | "warning"> = { msp: "error", kon: "warning" };

/** Chapda qotirilgan ustunlar (T/r, Davlat raqami): jadval yonga surilsa ham mashina raqami ko'rinadi. */
const STICK = (left: number) => ({ position: "sticky", left, zIndex: 2 }) as const;
const EDGE = { borderRight: 1, borderRightColor: "divider" } as const;

type Pop = { el: HTMLElement; vid: number; kind: "mfy" | GpsObjectKind };
/** Biriktirilmagan chip yoki xaritadagi mahalla bosilganda — qaysi mashinaga (W3a/W3b). */
type Assign = { el?: HTMLElement; pos?: { x: number; y: number }; kind: "mfy" | "obj"; id: number };
/** W3b: sudralayotgan chip — biriktirilmagan (from yo'q) yoki boshqa mashinadan ko'chirish. */
type Drag = { kind: "mfy" | "obj"; id: number; from?: number };
const LiveMap = lazy(() => import("@/components/LiveMap"));
/** Mashina ranglari (xarita va legenda) — yorug' / qorong'i mavzuda ham farqlanadi. */
const VCOLORS = ["#1e88e5", "#43a047", "#fb8c00", "#8e24aa", "#00897b", "#e53935", "#3949ab", "#c0ca33", "#6d4c41", "#d81b60", "#00acc1", "#5e35b1"];

/**
 * Kunlik ish jadvali (bitta tuman) — v3 wireframe «Jadval»: T/r · Davlat raqami · Holat · Haydovchi · Mahallalar · МСП · Konteynerlar
 * (Holat raqamdan keyin — kichik ekranda ham surmasdan ko'rinadi).
 * Mahallalar, МСП va konteynerlar chip'lar va qidiruvli oyna bilan; oynada guruhlar: mahalla — GPS xodimi tuzgan to'plamlar,
 * konteyner — SmartGPS guruhlari («N ta · hammasi»). Bitta mahalla / obyekt bir nechta mashinada bo'lishi mumkin.
 * O'zgargan qator sariq; «Saqlash» faqat o'zgarish bo'lsa yonadi.
 */
export function ScheduleSection({ district, title }: { district: number; title?: string }) {
  const { t, tErr } = useI18n();
  const [day, setDay] = useState(localDay());
  const [data, setData] = useState<ScheduleDay | null>(null);
  const [lines, setLines] = useState<Line[]>([]);
  const [orig, setOrig] = useState<Map<number, string>>(new Map());
  const [busy, setBusy] = useState(false);
  const [importing, setImporting] = useState(false);
  const [groupsOpen, setGroupsOpen] = useState(false);
  const [pop, setPop] = useState<Pop | null>(null);
  const [assign, setAssign] = useState<Assign | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);  // legenda bosilganda belgilangan qator
  const [weekKey, setWeekKey] = useState(0);
  const [why, setWhy] = useState<string | null>(null);  // G1: saqlangan kunni o'zgartirish izohi (oyna ochiq — string)
  const [hist, setHist] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const reset = (d: ScheduleDay) => { const ls = toLines(d); setData(d); setLines(ls); setOrig(new Map(ls.map((l) => [l.vehicle_id, snap(l)]))); };
  const load = useCallback(async () => {
    try { reset(await gpsApi.schedule(day, district)); } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [day, district]);
  useEffect(() => { load(); }, [load]);

  const mahallas = useMemo(() => data?.mahallas ?? [], [data]);
  const mGroups = useMemo(() => data?.mahalla_groups ?? [], [data]);
  const objects = useMemo(() => data?.objects ?? [], [data]);
  const mName = useMemo(() => new Map(mahallas.map((m) => [m.id, m.name])), [mahallas]);
  const oById = useMemo(() => new Map(objects.map((o) => [o.id, o])), [objects]);
  const owners = useMemo(() => {  // mahalla → shu kuni biriktirilgan mashinalar
    const o = new Map<number, string[]>();
    lines.filter((l) => l.mode === "individual").forEach((l) => l.mahalla_ids.forEach((id) => o.set(id, [...(o.get(id) ?? []), l.plate])));
    return o;
  }, [lines]);
  const objOwners = useMemo(() => {  // МСП / konteyner → mashinalar
    const o = new Map<number, string[]>();
    lines.filter(working).forEach((l) => l.object_ids.forEach((id) => o.set(id, [...(o.get(id) ?? []), l.plate])));
    return o;
  }, [lines]);
  const unassigned = mahallas.filter((m) => !owners.has(m.id));
  const freeList = (k: GpsObjectKind) => objects.filter((o) => o.kind === k && !objOwners.has(o.id));
  const freeObj = (k: GpsObjectKind) => freeList(k).length;
  const ro = !data?.can_edit || !!data?.too_old;  // W3a: admin / manager — faqat ko'radi; G2: 15 kundan eski — admin ochmaguncha
  const conflicts = useMemo(() => {
    const drv = new Map<number, string[]>();
    lines.filter((l) => working(l) && l.driver_id).forEach((l) => drv.set(l.driver_id!, [...(drv.get(l.driver_id!) ?? []), l.plate]));
    const errs = [...drv].filter(([, ps]) => ps.length > 1).map(([id, ps]) =>
      t("gr_c_driver", { name: (data?.drivers ?? []).find((d) => d.id === id)?.full_name ?? `#${id}`, plates: ps.join(", ") }));
    lines.filter((l) => l.mode === "off" && !l.reason.trim()).forEach((l) => errs.push(t("gr_c_reason", { plate: l.plate })));
    lines.filter((l) => l.mode === "repair" && !l.wasRepair && l.reason.trim().length < REASON_MIN)
      .forEach((l) => errs.push(t("gr_c_repair", { plate: l.plate })));
    lines.filter((l) => l.wasRepair && l.mode !== "repair" && (l.closeReason ?? "").trim().length < REASON_MIN)
      .forEach((l) => errs.push(t("gr_c_repair_close", { plate: l.plate })));
    const infos = [...owners].filter(([, ps]) => ps.length > 1).map(([id, ps]) => t("gr_c_mfy", { name: mName.get(id) ?? `#${id}`, plates: ps.join(", ") }));
    return { errs, infos };
  }, [lines, owners, mName, data, t]);
  const hasKind = (k: GpsObjectKind) => objects.some((o) => o.kind === k);
  const changed = (l: Line) => orig.get(l.vehicle_id) !== snap(l);
  const dirty = lines.some(changed);
  const nChanged = lines.filter(changed).length;
  const set = (vid: number, patch: Partial<Line>) => setLines((ls) => ls.map((l) => (l.vehicle_id === vid ? { ...l, ...patch } : l)));
  const setMode = (vid: number, mode: Mode) => set(vid, mode === "individual" ? { mode }
    : mode === "legal" ? { mode, mahalla_ids: [] } : { mode, mahalla_ids: [], object_ids: [], driver_id: null,
      ...(mode === "repair" ? { reason: lines.find((l) => l.vehicle_id === vid)?.wasRepair
        ? (data?.repairs ?? []).find((r) => r.vehicle_id === vid)?.reason ?? "" : "" } : {}) });
  const drivers = data?.drivers ?? [];
  const phone = (id: number | null) => drivers.find((d) => d.id === id)?.phone ?? null;

  const save = async (reason?: string) => {
    const core = lines.some((l) => changed(l) && l.mode !== "repair" && !l.wasRepair);  // G2: faqat «Nosoz» o'zgarsa — o'z izohi yetarli
    if (data?.locked && core && reason === undefined) { setWhy(""); return; }  // G1: avval izoh
    setBusy(true);
    try {
      const rows: ScheduleRow[] = lines.filter(working).map((l) => ({ vehicle_id: l.vehicle_id, driver_id: l.driver_id,
        service: l.mode as Service, mahalla_ids: l.mode === "individual" ? l.mahalla_ids : [], object_ids: l.object_ids, mahallas: l.note }));
      const off = lines.filter((l) => l.mode === "off").map((l) => ({ vehicle_id: l.vehicle_id, reason: l.reason }));
      const repairs = lines.filter((l) => l.mode === "repair").map((l) => ({ vehicle_id: l.vehicle_id, reason: l.reason }));
      const closes = lines.filter((l) => l.wasRepair && l.mode !== "repair").map((l) => ({ vehicle_id: l.vehicle_id, reason: l.closeReason ?? "" }));
      await gpsApi.saveSchedule(rows, day, district, off, reason, repairs, closes);
      setWhy(null); await load(); setWeekKey((k) => k + 1); toast(t("saved"));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  /** Kechagi biriktirishlar — saqlanmagan o'zgarish sifatida (keyin «Saqlash»). */
  const copy = async () => {
    setBusy(true);
    try {
      const y = await gpsApi.schedule(localDay(-1, day), district);
      if (!y.rows.length) { toast(t("sch_copy_none"), "warning"); return; }
      const prev = new Map(toLines(y).map((l) => [l.vehicle_id, l]));
      const ok = new Set(mahallas.map((m) => m.id));
      setLines((ls) => ls.map((l) => { const p = prev.get(l.vehicle_id);
        return p && p.mode !== "repair" && l.mode !== "repair" ? { ...l, driver_id: p.driver_id, mode: p.mode, mahalla_ids: p.mahalla_ids.filter((id) => ok.has(id)),
          object_ids: p.object_ids.filter((id) => oById.has(id)), note: p.note, reason: p.reason } : l; }));
      toast(t("sch_copied_unsaved", { d: dmy(localDay(-1, day)) }));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };

  const status = (l: Line) => l.mode === "none" ? { label: t("gr_st_none"), color: MODE_COLOR.none }
    : l.mode === "off" ? { label: t("sch_st_off"), color: MODE_COLOR.off }
    : l.mode === "repair" ? { label: t("gr_st_repair"), color: MODE_COLOR.repair }
    : l.mode === "legal" ? { label: t("sch_st_legal"), color: MODE_COLOR.legal }
    : l.mahalla_ids.length ? { label: t("sch_st_assigned"), color: MODE_COLOR.individual } : { label: t("sch_st_unassigned"), color: "error.main" };
  const popLine = lines.find((l) => l.vehicle_id === pop?.vid) ?? null;
  const open = (e: React.MouseEvent<HTMLElement>, vid: number, kind: Pop["kind"]) => setPop({ el: e.currentTarget, vid, kind });

  /** МСП / konteyner katagi: ko'p bo'lsa — «N ta» chip va «Tahrirlash». */
  const objCell = (l: Line, kind: GpsObjectKind) => {
    const ids = l.object_ids.filter((id) => oById.get(id)?.kind === kind);
    if (!working(l)) return <Typography variant="body2" color="text.secondary" sx={{ pt: 0.5 }}>—</Typography>;
    const chipSx = { bgcolor: (th: import("@mui/material").Theme) => alpha(th.palette[KIND_COLOR[kind]].main, 0.14), fontWeight: 600 };
    return (
      <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" alignItems="center" data-objects={kind}>
        {ids.length > MANY ? <Chip size="small" sx={chipSx} label={t(kind === "msp" ? "sch_n_msp" : "sch_n_kon", { n: ids.length })} />
          : ids.map((id) => <Chip key={id} size="small" sx={chipSx} label={oById.get(id)?.name ?? `#${id}`} {...dragProps({ kind: "obj", id, from: l.vehicle_id })}
            onDelete={ro ? undefined : () => set(l.vehicle_id, { object_ids: l.object_ids.filter((x) => x !== id) })} />)}
        {!ro && <Chip size="small" variant="outlined" clickable disabled={!hasKind(kind)} data-add-obj={kind}
          label={ids.length > MANY ? t("edit") : t(kind === "msp" ? "sch_add_msp" : "sch_add_kon")} onClick={(e) => open(e, l.vehicle_id, kind)} />}
        {ro && !ids.length && <Typography variant="body2" color="text.secondary">—</Typography>}
      </Stack>
    );
  };

  const pickerProps = (() => {
    if (!pop || !popLine) return null;
    const who = (plates: string[] | undefined) => {
      const others = (plates ?? []).filter((p) => p !== popLine.plate);
      return others.length ? others.join(", ") : t("sch_free");
    };
    if (pop.kind === "mfy") {
      return { selected: popLine.mahalla_ids, grouped: false,
        groups: mGroups.map((g) => ({ key: `g${g.id}`, label: g.name, ids: g.mahalla_ids.filter((id) => mName.has(id)) })).filter((g) => g.ids.length),
        items: mahallas.map((m) => { const n = (owners.get(m.id) ?? []).length; return { id: m.id, label: m.name, sub: n ? t("sch_n_trucks", { n }) : t("sch_free") }; }),
        onChange: (ids: number[]) => set(popLine.vehicle_id, { mahalla_ids: ids }) };
    }
    const kind = pop.kind;
    const own = popLine.object_ids.filter((id) => oById.get(id)?.kind === kind);
    const rest = popLine.object_ids.filter((id) => oById.get(id)?.kind !== kind);
    const list = objects.filter((o) => o.kind === kind);
    return { selected: own, grouped: kind === "kon",
      groups: kind === "kon" ? [...new Set(list.map((o) => o.group))].map((g) => ({ key: g, label: g, ids: list.filter((o) => o.group === g).map((o) => o.id) })) : [],
      items: list.map((o) => ({ id: o.id, label: o.mahalla_id && mName.get(o.mahalla_id) ? `${o.name} · ${mName.get(o.mahalla_id)}` : o.name,
        sub: who(objOwners.get(o.id)), group: o.group })),
      onChange: (ids: number[]) => set(popLine.vehicle_id, { object_ids: [...rest, ...ids] }) };
  })();

  const freeMsp = freeObj("msp"), freeKon = freeObj("kon");
  const nMsp = objects.filter((o) => o.kind === "msp").length, nKon = objects.filter((o) => o.kind === "kon").length;
  const nOn = lines.filter(working).length;
  const facts = data?.facts ?? {};
  const assignTo = (vid: number) => {
    if (!assign) return;
    const l = lines.find((x) => x.vehicle_id === vid)!;
    set(vid, assign.kind === "mfy" ? { mahalla_ids: [...l.mahalla_ids, assign.id] } : { object_ids: [...l.object_ids, assign.id] });
    setAssign(null);
  };
  const canDrop = (d: Drag | null, l: Line) => !!d && d.from !== l.vehicle_id && (d.kind === "mfy" ? l.mode === "individual" : working(l));
  const drop = (l: Line) => {
    const d = drag; setDrag(null); setOver(null);
    if (!d || d.from === l.vehicle_id) return;
    if (!canDrop(d, l)) { toast(t(d.kind === "mfy" ? "gr_drop_mfy" : "gr_drop_obj"), "warning"); return; }
    const key = d.kind === "mfy" ? "mahalla_ids" : "object_ids";
    setLines((ls) => ls.map((x) => x.vehicle_id === l.vehicle_id ? { ...x, [key]: x[key].includes(d.id) ? x[key] : [...x[key], d.id] }
      : x.vehicle_id === d.from ? { ...x, [key]: x[key].filter((i) => i !== d.id) } : x));
  };
  const dragProps = (d: Drag) => ro ? {} : { draggable: true, onDragStart: (e: React.DragEvent) => { e.dataTransfer.setData("text/plain", String(d.id));
    e.dataTransfer.effectAllowed = "move"; setDrag(d); }, onDragEnd: () => { setDrag(null); setOver(null); }, style: { cursor: "grab" } };
  const rowDrop = (l: Line) => ro ? {} : {
    onDragOver: (e: React.DragEvent) => { if (canDrop(drag, l)) { e.preventDefault(); if (over !== l.vehicle_id) setOver(l.vehicle_id); } },
    onDragLeave: () => setOver((o) => (o === l.vehicle_id ? null : o)),
    onDrop: (e: React.DragEvent) => { e.preventDefault(); drop(l); } };
  const colorOf = useMemo(() => {
    const m = new Map<number, string>();
    lines.filter(working).forEach((l, i) => m.set(l.vehicle_id, VCOLORS[i % VCOLORS.length]));
    return m;
  }, [lines]);
  const freeChip = (key: string, label: string, kind: Assign["kind"], id: number) => <Chip key={key} size="small" label={label} variant="outlined"
    clickable={!ro} onClick={ro ? undefined : (e) => setAssign({ el: e.currentTarget, kind, id })} data-free={label} {...dragProps({ kind, id })} />;
  const kpi = (label: string, v: string, bad?: boolean) => <Box sx={{ px: 1.5, py: 0.75, border: 1, borderColor: bad ? "error.main" : "divider",
    borderRadius: 1, minWidth: 110 }}><Typography variant="caption" color="text.secondary" component="div">{label}</Typography>
    <Typography sx={{ fontWeight: 700, color: bad ? "error.main" : undefined }}>{v}</Typography></Box>;

  return (
    <Paper variant="outlined" sx={{ p: 2 }} id={`schedule-${district}`} data-schedule>
      {data?.closed_reason && <Alert severity="warning" sx={{ mb: 1 }} id="schedule-closed">{t("fn_action_closed", { reason: data.closed_reason })}</Alert>}
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1 }}>
        <Typography variant="h6">{title ? `${title} — ` : ""}{t("gps_tab_schedule")} — {dmy(day)}</Typography>
        <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || localDay())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />
        {ro && <Chip size="small" label={t("gr_readonly")} id="grafik-ro" />}
        <Box sx={{ flex: 1 }} />
        {!ro && <>
          <Button variant="outlined" startIcon={<CopyIcon />} onClick={copy} disabled={busy} id={`sch-copy-${district}`}>{t("sch_copy_yesterday")}</Button>
          <Button variant="outlined" startIcon={<GroupsIcon />} onClick={() => setGroupsOpen(true)} disabled={!mahallas.length}
            data-mahalla-groups>{t("mg_btn")}</Button>
          <Button variant="outlined" startIcon={<UploadIcon />} onClick={() => setImporting(true)} data-svodka-import>{t("svk_import_btn")}</Button>
          <Button variant="contained" disableElevation onClick={() => save()} disabled={busy || !dirty} id={`sch-save-${district}`}>
            {t("save")}{nChanged ? ` (${nChanged})` : ""}</Button>
        </>}
      </Stack>
      <WeekStrip district={district} day={day} setDay={setDay} refresh={weekKey} />
      {data && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ my: 1.5 }} id="grafik-kpis">
        {kpi(t("gr_k_on"), `${nOn} / ${lines.length}`)}
        {mahallas.length > 0 && kpi(t("gr_k_unc"), `${unassigned.length} / ${mahallas.length}`, unassigned.length > 0)}
        {nMsp > 0 && kpi("МСП", `${nMsp - freeMsp} / ${nMsp}`, freeMsp > 0)}
        {nKon > 0 && kpi(t("obj_kind_kon"), `${nKon - freeKon} / ${nKon}`, freeKon > 0)}
        {kpi(t("gr_k_conf"), String(conflicts.errs.length), conflicts.errs.length > 0)}
      </Stack>}
      {!ro && data?.locked && <Alert severity="warning" sx={{ mb: 1.5 }} id="grafik-locked">{t("gr_locked")}</Alert>}
      {data?.too_old && <Alert severity="info" sx={{ mb: 1.5 }} id="grafik-too-old" action={data.can_unlock ? <Button size="small" color="inherit"
        id="grafik-unlock" onClick={() => gpsApi.scheduleUnlock(day, district).then(() => { toast(t("gr_unlocked")); load(); }).catch(fail)}>
        {t("gr_unlock")}</Button> : undefined}>{t("gr_too_old", { n: data.window_days ?? 15 })}</Alert>}
      {data?.can_edit && <RecalcBox district={district} refresh={weekKey} />}
      <WaybillPile district={district} day={day} refresh={weekKey} />
      {!ro && <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("sch_hint_e1")}</Typography>}
      {data && mahallas.length === 0 && <Alert severity="info" sx={{ mb: 1.5 }}>{t("sch_no_mahalla_list")}</Alert>}
      {data && objects.length === 0 && <Alert severity="info" sx={{ mb: 1.5 }} data-no-objects>{t("sch_no_objects")}</Alert>}
      {!data ? <CircularProgress size={24} /> : lines.length === 0 ? <Alert severity="info">{t("sch_no_vehicles")}</Alert> :
      <Box sx={{ display: "grid", gap: 1.5, alignItems: "start", gridTemplateColumns: { xs: "1fr", xl: "minmax(0,1fr) 300px" } }}>
        <Box sx={{ minWidth: 0 }}>
        <TableContainer sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
          <Table size="small" sx={{ minWidth: 1160 }}>
            <TableHead><TableRow sx={{ "& th": { fontWeight: 700, bgcolor: "background.paper",
              backgroundImage: (th) => `linear-gradient(${th.palette.action.hover}, ${th.palette.action.hover})` } }}>
              <TableCell sx={{ width: 44, ...STICK(0) }}>{t("sch_col_n")}</TableCell>
              <TableCell sx={{ width: 120, ...STICK(44), ...EDGE }}>{t("sch_col_plate")}</TableCell>
              <TableCell sx={{ width: 170 }}>{t("sch_col_status")}</TableCell>
              <TableCell sx={{ width: 180 }}>{t("live_driver")}</TableCell><TableCell sx={{ minWidth: 200 }}>{t("sch_col_mahallas")}</TableCell>
              <TableCell sx={{ width: 190 }}>{t("sch_col_msp")}</TableCell><TableCell sx={{ width: 220 }}>{t("sch_col_kon")}</TableCell>
              <TableCell sx={{ width: 120 }}>{t("gr_col_fact")}</TableCell>
            </TableRow></TableHead>
            <TableBody>
              {lines.map((l, n) => {
                const st = status(l);
                return (
                  <TableRow key={l.vehicle_id} data-sch-row={l.plate} data-changed={changed(l) || undefined} id={`grafik-row-${l.vehicle_id}`}
                    {...rowDrop(l)} sx={{ outline: (th) => over === l.vehicle_id ? `2px solid ${th.palette.primary.main}` : focus === l.vehicle_id
                      ? `2px solid ${colorOf.get(l.vehicle_id) ?? th.palette.primary.main}` : undefined, outlineOffset: -2,
                      "& td": { verticalAlign: "top", bgcolor: "background.paper", // qotirilgan ustunlar ostidan matn ko'rinmasin — fon shaffof emas
                      backgroundImage: (th) => changed(l) ? `linear-gradient(${alpha(th.palette.warning.main, 0.12)}, ${alpha(th.palette.warning.main, 0.12)})` : "none" },
                      "& td:first-of-type": { boxShadow: (th) => changed(l) ? `inset 3px 0 0 ${th.palette.warning.main}` : undefined },
                      opacity: working(l) ? 1 : 0.75 }}>
                    <TableCell sx={{ color: "text.secondary", ...STICK(0) }}>{n + 1}</TableCell>
                    <TableCell sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, whiteSpace: "nowrap", ...STICK(44), ...EDGE }}>{l.plate}</TableCell>
                    <TableCell>
                      <Select size="small" fullWidth value={l.mode} onChange={(e) => setMode(l.vehicle_id, e.target.value as Mode)} data-mode={l.mode}
                        disabled={ro} renderValue={() => <Stack direction="row" spacing={1} alignItems="center">
                          <Box sx={{ width: 10, height: 10, borderRadius: "50%", bgcolor: st.color, flexShrink: 0 }} />
                          <Typography variant="body2" sx={{ color: st.color, fontWeight: 600 }} noWrap>{st.label}</Typography></Stack>}>
                        <MenuItem value="individual">{t("sch_mode_individual")}</MenuItem>
                        <MenuItem value="legal">{t("sch_mode_legal")}</MenuItem>
                        <MenuItem value="off">{t("sch_mode_off")}</MenuItem>
                        <MenuItem value="repair" data-mode-repair>{t("gr_st_repair")}</MenuItem>
                        <MenuItem value="none">{t("gr_st_none")}</MenuItem>
                      </Select>
                      {l.mode === "off" && <TextField size="small" fullWidth placeholder={t("gr_reason")} value={l.reason} disabled={ro}
                        onChange={(e) => set(l.vehicle_id, { reason: e.target.value })} inputProps={{ maxLength: 200, "data-reason": l.plate }}
                        error={!l.reason.trim()} sx={{ mt: 0.5 }} />}
                      {l.mode === "repair" && (l.wasRepair
                        ? <Typography variant="caption" color="warning.main" component="div" sx={{ mt: 0.5 }} data-repair-since={l.plate}>
                          {t("gr_repair_since", { d: dmy(l.repairFrom ?? day), reason: l.reason })}</Typography>
                        : <TextField size="small" fullWidth placeholder={t("gr_repair_reason")} value={l.reason} disabled={ro}
                          onChange={(e) => set(l.vehicle_id, { reason: e.target.value })} inputProps={{ maxLength: 1000, "data-repair-reason": l.plate }}
                          error={l.reason.trim().length < REASON_MIN} sx={{ mt: 0.5 }} />)}
                      {l.wasRepair && l.mode !== "repair" && <TextField size="small" fullWidth placeholder={t("gr_repair_close")} value={l.closeReason ?? ""}
                        disabled={ro} onChange={(e) => set(l.vehicle_id, { closeReason: e.target.value })}
                        inputProps={{ maxLength: 1000, "data-repair-close": l.plate }} error={(l.closeReason ?? "").trim().length < REASON_MIN} sx={{ mt: 0.5 }} />}
                    </TableCell>
                    <TableCell>
                      <Select size="small" fullWidth displayEmpty value={l.driver_id ?? ""} disabled={ro || !working(l)}
                        onChange={(e) => set(l.vehicle_id, { driver_id: e.target.value === "" ? null : Number(e.target.value) })}>
                        <MenuItem value="">{t("sch_no_driver")}</MenuItem>
                        {drivers.map((d) => <MenuItem key={d.id} value={d.id}
                          disabled={lines.some((x) => x.vehicle_id !== l.vehicle_id && working(x) && x.driver_id === d.id)}>{d.full_name}</MenuItem>)}
                      </Select>
                      {phone(l.driver_id) && <Typography variant="caption" color="text.secondary" sx={{ fontFamily: "ui-monospace, monospace" }}>
                        {phone(l.driver_id)}</Typography>}
                      {l.driver_id == null && l.driver_text && <Typography variant="caption" color="warning.main" component="div" data-driver-text>
                        {t("sch_driver_text", { name: l.driver_text })}</Typography>}
                    </TableCell>
                    <TableCell>
                      {l.mode === "individual" ? <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" alignItems="center" data-mahallas>
                        {l.mahalla_ids.map((id) => <Chip key={id} size="small" label={mName.get(id) ?? `#${id}`} {...dragProps({ kind: "mfy", id, from: l.vehicle_id })}
                          onDelete={ro ? undefined : () => set(l.vehicle_id, { mahalla_ids: l.mahalla_ids.filter((x) => x !== id) })}
                          sx={{ bgcolor: (th) => alpha(th.palette.primary.main, 0.12), color: "primary.main", fontWeight: 600,
                            "& .MuiChip-deleteIcon": { color: "primary.main" } }} />)}
                        {!ro && <Chip size="small" variant="outlined" clickable label={t("sch_add_mfy")} data-add-mfy
                          onClick={(e) => open(e, l.vehicle_id, "mfy")} disabled={!mahallas.length} />}
                      </Stack>
                        : <Typography variant="body2" color="text.secondary" sx={{ pt: 0.5 }}>
                          {l.mode === "legal" ? t("sch_legal_no_mahalla") : "—"}</Typography>}
                      {l.task && <Chip size="small" color="info" variant="outlined" sx={{ mt: 0.5, mr: 0.5, maxWidth: "100%" }} data-task
                        label={t("sch_task", { name: l.task })} />}
                      {l.note && <Chip size="small" color="warning" variant="outlined" sx={{ mt: 0.5, maxWidth: "100%" }} data-note
                        label={t("sch_note", { text: l.note })} onDelete={ro ? undefined : () => set(l.vehicle_id, { note: null })} />}
                    </TableCell>
                    <TableCell>{objCell(l, "msp")}</TableCell>
                    <TableCell>{objCell(l, "kon")}</TableCell>
                    <TableCell><FactCell f={facts[String(l.vehicle_id)]} /></TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </TableContainer>
        <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1 }}>
          {!ro && <>{t("sch_changed_note")} </>}{t("gr_fact_hint")}</Typography>
        {!!data.unlinked?.length && <UnlinkedBlock rows={data.unlinked} district={district} canAdd={!!data.can_edit} onLinked={load} />}
        {!!data.changes?.length && <Box sx={{ mt: 1.5 }} id="grafik-history">
          <Button size="small" onClick={() => setHist(!hist)} sx={{ fontWeight: 700 }}>{hist ? "▾" : "▸"} {t("gr_history", { n: data.changes.length })}</Button>
          {hist && <Stack spacing={1} sx={{ mt: 0.5 }}>{data.changes.map((c, i) => <Paper key={i} variant="outlined" sx={{ p: 1.25 }} data-change>
            <Typography variant="caption" color="text.secondary">{c.at.replace("T", " ").slice(0, 16)} · {c.by}</Typography>
            <Typography variant="body2" sx={{ fontWeight: 600 }}>{c.reason}</Typography>
            <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: "pre-wrap" }}>{c.summary.split("; ").join("\n")}</Typography>
          </Paper>)}</Stack>}
        </Box>}
        </Box>
        <Stack spacing={1.5} id="grafik-side">
          {(unassigned.length > 0 || freeMsp > 0 || freeKon > 0) && <Paper variant="outlined" sx={{ p: 1.25 }} data-unassigned={unassigned.length}>
            <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{t("gr_free")}</Typography>
            {mahallas.length > 0 && unassigned.length > 0 && <Box sx={{ mb: 1 }}>
              <Typography variant="caption" color="text.secondary">{t("sch_unassigned_mfy")} {unassigned.length}</Typography>
              <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap">{unassigned.map((m) => freeChip(`m${m.id}`, m.name, "mfy", m.id))}</Stack>
            </Box>}
            {([["msp", freeMsp, "sch_unassigned_msp"], ["kon", freeKon, "sch_unassigned_kon"]] as [GpsObjectKind, number, MessageKey][]).map(([k, n, lbl]) =>
              n > 0 && <Box key={k} sx={{ mb: 1 }}>
                <Typography variant="caption" color="text.secondary">{t(lbl)} <b data-free-msp={k === "msp" ? "" : undefined}
                  data-free-kon={k === "kon" ? "" : undefined}>{n}</b></Typography>
                <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap">
                  {freeList(k).slice(0, 40).map((o) => freeChip(`o${o.id}`, o.name, "obj", o.id))}
                  {n > 40 && <Typography variant="caption" color="text.secondary">… +{n - 40}</Typography>}</Stack>
              </Box>)}
            {!ro && <Typography variant="caption" color="text.secondary">{t("gr_free_hint")}</Typography>}
          </Paper>}
          {(conflicts.errs.length > 0 || conflicts.infos.length > 0) && <Paper variant="outlined" sx={{ p: 1.25 }} id="grafik-conflicts">
            <Typography variant="subtitle2" sx={{ mb: 0.5 }}>{t("gr_conf")}</Typography>
            {conflicts.errs.map((x, i) => <Typography key={`e${i}`} variant="body2" color="error.main">⚠ {x}</Typography>)}
            {conflicts.infos.map((x, i) => <Typography key={`i${i}`} variant="body2" color="text.secondary">ⓘ {x}</Typography>)}
          </Paper>}
          {mahallas.length > 0 && <GrafikMap district={district} lines={lines} colorOf={colorOf} owners={owners} ro={ro}
            onPick={(id, pos) => setAssign({ pos, kind: "mfy", id })}
            onFocus={(vid) => { setFocus(vid); document.getElementById(`grafik-row-${vid}`)?.scrollIntoView({ behavior: "smooth", block: "center" }); }} />}
        </Stack>
      </Box>}
      {why !== null && <Dialog open onClose={() => !busy && setWhy(null)} fullWidth maxWidth="sm">
        <DialogTitle>{t("gr_reason_title", { d: dmy(day) })}</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("gr_reason_hint")}</Typography>
          <TextField autoFocus fullWidth multiline minRows={3} value={why} onChange={(e) => setWhy(e.target.value)} id="grafik-why"
            inputProps={{ maxLength: 1000 }} helperText={t("gr_reason_min", { n: Math.max(0, 10 - why.trim().length) })} />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setWhy(null)} disabled={busy}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation disabled={busy || why.trim().length < 10} onClick={() => save(why.trim())} id="grafik-why-save">
            {t("save")}</Button>
        </DialogActions>
      </Dialog>}
      {assign && <Menu open anchorEl={assign.el} anchorReference={assign.pos ? "anchorPosition" : "anchorEl"}
        anchorPosition={assign.pos ? { top: assign.pos.y, left: assign.pos.x } : undefined} onClose={() => setAssign(null)} id="grafik-assign">
        <MenuItem disabled dense>{t("gr_assign_to")}</MenuItem>
        {lines.filter((l) => assign.kind === "mfy" ? l.mode === "individual" : working(l)).map((l) =>
          <MenuItem key={l.vehicle_id} onClick={() => assignTo(l.vehicle_id)} sx={{ fontFamily: "ui-monospace, monospace" }}>{l.plate}</MenuItem>)}
      </Menu>}
      {pop && popLine && pickerProps && <Picker anchor={pop.el} id={`picker-${pop.kind}`} onClose={() => setPop(null)}
        right={pop.kind === "kon"} groupHint={pop.kind === "mfy" ? "mg" : "obj"} {...pickerProps} />}
      {groupsOpen && <MahallaGroupsDialog district={district} mahallas={mahallas} groups={mGroups} onClose={() => setGroupsOpen(false)}
        onChange={(gs) => setData((d) => d && { ...d, mahalla_groups: gs })} />}
      {importing && <SvodkaDialog district={district} title={title} onClose={() => setImporting(false)}
        onDone={(days) => { setImporting(false); setWeekKey((k) => k + 1); if (days.includes(day)) load(); }} />}
    </Paper>
  );
}

/** W3b: «Kim qayerga» — mahalla chegarasi biriktirilgan mashina rangida (saqlanmagan o'zgarishlar bilan), biriktirilmagan — qizil uzuq,
 * bir nechta mashinada — uzuq chiziq; legenda bosilsa jadval qatori belgilanadi; tahrirda mahalla bosilsa — «Qaysi mashinaga?». */
function GrafikMap({ district, lines, colorOf, owners, ro, onPick, onFocus }: {
  district: number; lines: Line[]; colorOf: Map<number, string>; owners: Map<number, string[]>; ro: boolean;
  onPick: (id: number, pos: { x: number; y: number }) => void; onFocus: (vid: number) => void;
}) {
  const { t } = useI18n();
  const [layers, setLayers] = useState<MapLayers | null>(null);
  const [big, setBig] = useState(false);
  useEffect(() => { gpsApi.map({ district_id: district }).then(setLayers).catch(() => setLayers(null)); }, [district]);
  const first = useMemo(() => {  // mahalla → birinchi mashina
    const m = new Map<number, number>();
    lines.filter((l) => l.mode === "individual").forEach((l) => l.mahalla_ids.forEach((id) => { if (!m.has(id)) m.set(id, l.vehicle_id); }));
    return m;
  }, [lines]);
  const color = (id: number) => { const v = first.get(id); return v ? colorOf.get(v) : "#d32f2f"; };
  const dash = (id: number) => !first.has(id) ? "6 4" : (owners.get(id)?.length ?? 0) > 1 ? "2 6" : undefined;
  const tip = (id: number) => owners.get(id)?.join(", ") ?? t("gr_free");
  const map = (h: number | string) => <Suspense fallback={<Box sx={{ height: h, display: "grid", placeItems: "center" }}><CircularProgress size={24} /></Box>}>
    <LiveMap viewKey={`grafik-${district}-${big}`} layers={layers} vehicles={[]} now={0} staleMs={0} selected={null} onSelect={() => undefined} track={null}
      height={h} hideSticks mahallaColor={color} mahallaDash={dash} mahallaTip={tip} onMahallaClick={ro ? undefined : onPick} /></Suspense>;
  const legend = <Stack direction="row" spacing={0.5} useFlexGap flexWrap="wrap" sx={{ mt: 1 }}>
    {lines.filter((l) => l.mode === "individual").map((l) => <Chip key={l.vehicle_id} size="small" clickable onClick={() => onFocus(l.vehicle_id)}
      label={l.plate} sx={{ fontFamily: "ui-monospace, monospace", borderLeft: 6, borderColor: colorOf.get(l.vehicle_id) }} variant="outlined" />)}
    <Chip size="small" variant="outlined" label={t("gr_free")} sx={{ borderLeft: 6, borderColor: "#d32f2f", borderStyle: "dashed" }} />
  </Stack>;
  return <Paper variant="outlined" sx={{ p: 1.25 }} id="grafik-map">
    <Stack direction="row" alignItems="center"><Typography variant="subtitle2" sx={{ flex: 1 }}>{t("gr_map")}</Typography>
      <IconButton size="small" onClick={() => setBig(true)} aria-label={t("gr_map_big")}><FullIcon fontSize="small" /></IconButton></Stack>
    {layers && !layers.mahallas.some((m) => m.boundary.length) ? <Typography variant="body2" color="text.secondary">{t("gr_map_none")}</Typography> : map(320)}
    {legend}
    {!ro && <Typography variant="caption" color="text.secondary" component="div" sx={{ mt: 0.5 }}>{t("gr_map_hint")}</Typography>}
    {big && <Dialog open onClose={() => setBig(false)} fullWidth maxWidth="lg">
      <DialogTitle sx={{ display: "flex", alignItems: "center" }}><Box sx={{ flex: 1 }}>{t("gr_map")}</Box>
        <Button onClick={() => setBig(false)}>{t("close")}</Button></DialogTitle>
      <DialogContent>{map("70vh")}{legend}</DialogContent>
    </Dialog>}
  </Paper>;
}

/** «Kecha fakt» — kechagi agent ko'rsatkichi: MFY — kunlik qamrov %, МСП/konteyner — borilgan / rejada, yuridik — yopilgan arizalar. */
function FactCell({ f }: { f?: ScheduleFact }) {
  const { t } = useI18n();
  if (!f) return <Typography variant="body2" color="text.secondary">—</Typography>;
  const parts: React.ReactNode[] = [];
  if (f.mfy != null) parts.push(<b key="m" style={{ color: f.mfy >= 80 ? "#2e7d32" : f.mfy >= 50 ? "#ed6c02" : "#d32f2f" }}>{f.mfy}%</b>);
  if (f.obj) parts.push(<span key="o">{t("gr_f_obj", { x: f.obj[0], y: f.obj[1] })}</span>);
  if (f.req != null) parts.push(<span key="r">{t("gr_f_req", { n: f.req })}</span>);
  if (f.service === "individual" && f.gps === false) parts.push(<Box key="g" component="span" sx={{ color: "error.main" }}>{t("gr_f_nogps")}</Box>);
  return <Stack spacing={0.25} sx={{ fontSize: 13 }} data-fact>{parts.length ? parts : "—"}</Stack>;
}

/** G2: «15 kunni qayta hisoblash» — kech to'ldirilgan / o'zgargan grafik kunlari uchun qamrov (worker navbati). */
function RecalcBox({ district, refresh }: { district: number; refresh: number }) {
  const { t, tErr } = useI18n();
  const [st, setSt] = useState<RecalcState | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => gpsApi.recalcState(district).then(setSt).catch(() => setSt(null)), [district]);
  useEffect(() => { load(); }, [load, refresh]);
  const open = st?.job && (st.job.status === "queued" || st.job.status === "running");
  useEffect(() => { if (!open) return; const id = window.setInterval(load, 20_000); return () => window.clearInterval(id); }, [open, load]);
  if (!st) return null;
  const n = st.candidates.length;
  const run = async () => {
    setBusy(true);
    try { setSt(await gpsApi.recalc(district)); toast(t("gr_recalc_queued")); }
    catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }} id="grafik-recalc">
    <Button variant="outlined" size="small" startIcon={<RecalcIcon />} disabled={busy || !n || !!open} onClick={run} id="grafik-recalc-btn">
      {t("gr_recalc", { n: st.window_days })}{n ? ` (${t("gr_recalc_days", { n })})` : ""}</Button>
    {open && <Chip size="small" color="info" icon={<CircularProgress size={12} />} label={t("gr_recalc_running", { n: st.job!.days.length })} />}
    {st.job?.status === "done" && !open && <Typography variant="caption" color="text.secondary">
      {t("gr_recalc_done", { n: st.job.result?.days ?? 0, e: st.job.result?.errors ?? 0, at: (st.job.finished_at ?? "").replace("T", " ").slice(0, 16) })}</Typography>}
    {st.job?.status === "error" && !open && <Typography variant="caption" color="error.main">{t("gr_recalc_error")}</Typography>}
    {!n && !open && <Typography variant="caption" color="text.secondary">{t("gr_recalc_none")}</Typography>}
  </Stack>;
}

/** Hafta lentasi (Du–Ya): saqlangan / bo'sh, «Chiqmaydi» soni, kunlik MFY qamrovi %; bosilgan kun ochiladi. */
function WeekStrip({ district, day, setDay, refresh }: { district: number; day: string; setDay: (d: string) => void; refresh: number }) {
  const { t } = useI18n();
  const w0 = monday(day);
  const [w, setW] = useState<ScheduleWeekDay[] | null>(null);
  useEffect(() => { gpsApi.scheduleWeek(w0, district).then(setW).catch(() => setW(null)); }, [w0, district, refresh]);
  return <Stack direction="row" spacing={0.75} alignItems="stretch" id="grafik-week" sx={{ overflowX: "auto", pb: 0.5 }}>
    <IconButton size="small" onClick={() => setDay(localDay(-7, day))} aria-label="prev"><PrevIcon /></IconButton>
    {(w ?? WD.map((_, i): ScheduleWeekDay => ({ day: localDay(i, w0), rows: 0, off: 0, pct: null, today: false }))).map((x, i) => {
      const on = x.day === day;
      return <ButtonBase key={x.day} onClick={() => setDay(x.day)} data-wd={x.day} data-missed={x.missed || undefined}
        sx={{ display: "block", textAlign: "left", minWidth: 104, px: 1.25, py: 0.75, opacity: x.old && !x.missed && !on ? 0.6 : 1,
        borderRadius: 1, border: 1, borderColor: on ? "primary.main" : "divider", color: x.missed ? "common.white" : undefined,
        bgcolor: x.missed ? "grey.800" : on ? (th) => alpha(th.palette.primary.main, 0.08) : undefined }}>
        <Typography variant="body2" sx={{ fontWeight: 700 }}>{WD[i]} {dmy(x.day).slice(0, 5)}{x.today && <Box component="span"
          sx={{ ml: 0.5, color: "primary.main", fontWeight: 600, fontSize: 11 }}>· {t("gr_today")}</Box>}</Typography>
        <Typography variant="caption" color={x.missed ? "inherit" : x.rows ? "success.main" : "text.secondary"} component="div">
          {x.missed ? t("gr_missed") : x.rows ? `✓ ${t("gr_saved", { n: x.rows })}` : t("gr_empty")}{x.off ? ` · ${t("gr_off_n", { n: x.off })}` : ""}
          {x.repair ? ` · ${t("gr_repair_n", { n: x.repair })}` : ""}</Typography>
        {x.pct != null && <Typography variant="caption" sx={{ fontWeight: 700 }} component="div">{x.pct}%</Typography>}
      </ButtonBase>;
    })}
    <IconButton size="small" onClick={() => setDay(localDay(7, day))} aria-label="next"><NextIcon /></IconButton>
  </Stack>;
}

interface PickItem { id: number; label: string; sub: string; group?: string }
interface PickGroup { key: string; label: string; ids: number[] }

/**
 * Tanlash oynasi («+ MFY», «+ МСП», «+ Konteyner»): qidiruv, belgilash; guruh belgisi guruhning hammasini qo'shadi/olib tashlaydi.
 * grouped=false — guruhlar ro'yxat tepasida (mahalla to'plamlari); grouped=true — obyektlar o'z guruhi ostida (konteynerlar).
 */
function Picker({ anchor, id, selected, items, groups, grouped, right, groupHint, onChange, onClose }: {
  anchor: HTMLElement; id: string; selected: number[]; items: PickItem[]; groups: PickGroup[]; grouped: boolean; right?: boolean;
  groupHint: "mg" | "obj"; onChange: (ids: number[]) => void; onClose: () => void;
}) {
  const { t } = useI18n();
  const [q, setQ] = useState("");
  const sel = new Set(selected);
  const needle = q.trim().toLowerCase();
  const hit = (s: string) => s.toLowerCase().includes(needle);
  const byId = new Map(items.map((i) => [i.id, i]));
  const toggle = (ids: number[], on: boolean) => {
    const next = new Set(sel);
    ids.forEach((i) => (on ? next.add(i) : next.delete(i)));
    onChange([...next]);
  };
  const row = (it: PickItem) => (
    <Box key={it.id} component="label" data-pick={it.label} sx={{ display: "flex", alignItems: "center", gap: 1, px: 0.5, pl: grouped ? 2.5 : 0.5,
      borderRadius: 1, cursor: "pointer", fontSize: 14, "&:hover": { bgcolor: "action.hover" } }}>
      <Checkbox size="small" checked={sel.has(it.id)} onChange={(e) => toggle([it.id], e.target.checked)} sx={{ p: 0.5 }} />
      <span>{it.label}</span>
      <Typography variant="caption" color="text.secondary" sx={{ ml: "auto", pl: 1, textAlign: "right" }}>{it.sub}</Typography>
    </Box>
  );
  const groupRow = (g: PickGroup) => {
    const n = g.ids.filter((i) => sel.has(i)).length;
    return (
      <Box key={`g-${g.key}`} component="label" data-pick-group={g.label} sx={{ display: "flex", alignItems: "center", gap: 1, px: 0.5, borderRadius: 1,
        cursor: "pointer", fontSize: 14, fontWeight: 700, bgcolor: "action.hover", mt: 0.5 }}>
        <Checkbox size="small" checked={n === g.ids.length && n > 0} indeterminate={n > 0 && n < g.ids.length}
          onChange={(e) => toggle(g.ids, e.target.checked)} sx={{ p: 0.5 }} />
        <span>{g.label}</span>
        <Typography variant="caption" color="text.secondary" sx={{ ml: "auto", pl: 1 }}>
          {t(groupHint === "mg" ? "mg_n_mfy" : "sch_n_all", { n: g.ids.length })}</Typography>
      </Box>
    );
  };
  const shownGroups = groups.filter((g) => !needle || hit(g.label) || g.ids.some((i) => hit(byId.get(i)?.label ?? "")));
  return (
    <Popover open anchorEl={anchor} onClose={onClose} anchorOrigin={{ vertical: "bottom", horizontal: right ? "right" : "left" }}
      transformOrigin={{ vertical: "top", horizontal: right ? "right" : "left" }} slotProps={{ paper: { sx: { width: 360, p: 1 } } }}>
      <TextField size="small" fullWidth autoFocus placeholder={t("search")} value={q} onChange={(e) => setQ(e.target.value)}
        InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />
      <Box sx={{ maxHeight: 340, overflow: "auto", mt: 0.5 }} id={id}>
        {grouped
          ? shownGroups.map((g) => [groupRow(g), ...g.ids.map((i) => byId.get(i)!).filter((it) => it && (!needle || hit(it.label) || hit(g.label))).map(row)])
          : <>{shownGroups.map(groupRow)}
            {shownGroups.length > 0 && <Box sx={{ borderBottom: 1, borderColor: "divider", my: 0.5 }} />}
            {items.filter((it) => hit(it.label)).map(row)}</>}
        {!items.some((it) => hit(it.label)) && !shownGroups.length && <Typography variant="body2" color="text.secondary" sx={{ p: 1 }}>—</Typography>}
      </Box>
    </Popover>
  );
}

/** Mahalla guruhlari (GPS xodimining to'plamlari): ro'yxat, qo'shish, tahrirlash, o'chirish. Jadvaldagi saqlanmagan o'zgarishlar saqlanib qoladi. */
function MahallaGroupsDialog({ district, mahallas, groups, onChange, onClose }: {
  district: number; mahallas: { id: number; name: string }[]; groups: MahallaGroup[]; onChange: (gs: MahallaGroup[]) => void; onClose: () => void;
}) {
  const { t, tErr } = useI18n();
  const [edit, setEdit] = useState<{ id?: number; name: string; ids: number[] } | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const mName = new Map(mahallas.map((m) => [m.id, m.name]));
  const byName = (a: MahallaGroup, b: MahallaGroup) => a.name.localeCompare(b.name);
  const save = async () => {
    if (!edit) return;
    setBusy(true);
    try {
      const body = { name: edit.name.trim(), mahalla_ids: edit.ids };
      const g = edit.id ? await gpsApi.updateMahallaGroup(edit.id, body, district) : await gpsApi.createMahallaGroup(body, district);
      onChange([...groups.filter((x) => x.id !== g.id), g].sort(byName));
      setEdit(null); toast(t("saved"));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const remove = async (g: MahallaGroup) => {
    if (!window.confirm(t("mg_delete_confirm", { name: g.name }))) return;
    try { await gpsApi.deleteMahallaGroup(g.id, district); onChange(groups.filter((x) => x.id !== g.id)); } catch (e) { fail(e); }
  };
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm" data-mg-dialog>
      <DialogTitle>{t("mg_title")}</DialogTitle>
      <DialogContent>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("mg_hint")}</Typography>
        {!edit && <>
          {groups.map((g) => <Stack key={g.id} direction="row" spacing={1} alignItems="flex-start" data-mg={g.name}
            sx={{ py: 0.75, borderBottom: 1, borderColor: "divider" }}>
            <Box sx={{ flex: 1, minWidth: 0 }}>
              <Typography variant="body2" sx={{ fontWeight: 700 }}>{g.name} <Typography component="span" variant="caption" color="text.secondary">
                · {t("mg_n_mfy", { n: g.mahalla_ids.length })}</Typography></Typography>
              <Typography variant="caption" color="text.secondary">{g.mahalla_ids.map((i) => mName.get(i) ?? `#${i}`).join(", ")}</Typography>
            </Box>
            <IconButton size="small" aria-label={t("edit")} onClick={() => setEdit({ id: g.id, name: g.name, ids: g.mahalla_ids })}><EditIcon fontSize="small" /></IconButton>
            <IconButton size="small" aria-label={t("delete")} onClick={() => remove(g)}><DeleteIcon fontSize="small" /></IconButton>
          </Stack>)}
          {!groups.length && <Typography variant="body2" color="text.secondary">{t("mg_empty")}</Typography>}
        </>}
        {edit && <Stack spacing={2} sx={{ mt: 1 }}>
          <TextField label={t("mg_name")} value={edit.name} autoFocus inputProps={{ maxLength: 100 }} id="mg-name"
            onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
          <Autocomplete multiple disableCloseOnSelect options={mahallas.map((m) => m.id)} value={edit.ids}
            getOptionLabel={(id) => mName.get(id) ?? `#${id}`} onChange={(_, v) => setEdit({ ...edit, ids: v })}
            renderInput={(p) => <TextField {...p} label={t("sch_col_mahallas")} id="mg-mahallas" />} />
        </Stack>}
      </DialogContent>
      <DialogActions>
        {edit ? <>
          <Button onClick={() => setEdit(null)}>{t("cancel")}</Button>
          <Button variant="contained" disableElevation onClick={save} disabled={busy || !edit.name.trim() || !edit.ids.length}>{t("save")}</Button>
        </> : <>
          <Button onClick={onClose}>{t("close")}</Button>
          <Button variant="contained" disableElevation onClick={() => setEdit({ name: "", ids: [] })} data-mg-add>{t("mg_add")}</Button>
        </>}
      </DialogActions>
    </Dialog>
  );
}


/** ТЕХ СВОДКА importi: fayl → tekshirish (har kun: qatorlar, topilmaganlar) → kunlarni tanlash → import. */
function SvodkaDialog({ district, title, onClose, onDone }: { district: number; title?: string; onClose: () => void; onDone: (days: string[]) => void }) {
  const { t, tErr } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<SvodkaPreview | null>(null);
  const [pick, setPick] = useState<Set<string>>(new Set());
  const [replace, setReplace] = useState(false);
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const fail = (e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error");
  const check = async (f: File) => {
    setFile(f); setPreview(null); setBusy(true);
    try {
      const p = await gpsApi.svodkaPreview(f, district);
      setPreview(p); setPick(new Set(p.days.filter((d) => !d.exists).map((d) => d.day)));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const run = async () => {
    if (!file || !pick.size) return;
    setBusy(true);
    try {
      const r = await gpsApi.svodkaApply(file, [...pick], replace, district, replace ? reason.trim() : undefined);
      toast(t("svk_done", { n: r.written.length, s: r.skipped_existing.length }));
      onDone(r.written.map((w) => w.day));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const [added, setAdded] = useState<Set<string>>(new Set());
  const addNoGps = async (plate: string) => {
    setBusy(true);
    try {
      const r = await gpsApi.unmatchedAddVehicle(district, plate);
      setAdded((x) => new Set(x).add(plate));
      toast(t("svk_added_n", { plate: r.plate, n: r.linked }));
      if (file) setPreview(await gpsApi.svodkaPreview(file, district));
    } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const anyExisting = preview?.days.some((d) => d.exists && pick.has(d.day));
  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="md">
      <DialogTitle>{t("svk_import")}{title ? ` — ${title}` : ""}</DialogTitle>
      <DialogContent>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>{t("svk_hint")}</Typography>
        <Button component="label" variant="outlined" startIcon={<UploadIcon />} disabled={busy}>
          {file ? file.name : t("svk_pick_file")}
          <input hidden type="file" accept=".xlsx,.xlsm" onChange={(e) => { const f = e.target.files?.[0]; if (f) check(f); e.target.value = ""; }} />
        </Button>
        {busy && !preview && <CircularProgress size={22} sx={{ ml: 2 }} />}
        {preview && <Table size="small" sx={{ mt: 2 }} id="svodka-preview">
          <TableHead><TableRow>
            <TableCell padding="checkbox" /><TableCell>{t("sch_day")}</TableCell><TableCell>{t("svk_rows")}</TableCell>
            <TableCell>{t("svk_problems")}</TableCell><TableCell />
          </TableRow></TableHead>
          <TableBody>
            {preview.days.map((d) => {
              const probs = d.unknown_vehicles.length + d.unmatched_mahallas.length + d.unknown_drivers.length;
              return [
                <TableRow key={d.day} hover data-day={d.day}>
                  <TableCell padding="checkbox"><Checkbox size="small" checked={pick.has(d.day)}
                    onChange={(e) => setPick((s) => { const n = new Set(s); if (e.target.checked) n.add(d.day); else n.delete(d.day); return n; })} /></TableCell>
                  <TableCell>{d.day.split("-").reverse().join(".")}{d.exists && <Chip size="small" sx={{ ml: 1 }} label={t("svk_exists")} />}</TableCell>
                  <TableCell>{d.rows.length}</TableCell>
                  <TableCell>{probs ? <Chip size="small" color="warning" label={t("svk_problems_n", { n: probs })} /> : <Chip size="small" color="success" label="OK" />}</TableCell>
                  <TableCell align="right"><Button size="small" onClick={() => setOpen(open === d.day ? null : d.day)}>{t("svk_details")}</Button></TableCell>
                </TableRow>,
                open === d.day && <TableRow key={`${d.day}-x`}><TableCell colSpan={5} sx={{ bgcolor: "action.hover" }}>
                  {[...d.rows, ...d.unlinked].map((r) => <Typography key={r.vehicle_id ?? `u${r.raw_plate}`} variant="body2">
                    <b style={{ fontFamily: "ui-monospace, monospace" }}>{r.plate ?? r.raw_plate}</b>
                    {r.vehicle_id == null && <Box component="span" sx={{ color: "warning.main" }}> · {t("svk_not_found")}</Box>} · {t(`svc_${r.service}`)}
                    {r.task ? ` · ${t("sch_task", { name: r.task })}` : ""}
                    {r.driver_name ? ` · ${r.driver_name}` : r.driver_text ? ` · ${r.driver_text}?` : ""}{r.mahalla_names.length ? ` · ${r.mahalla_names.join(", ")}` : ""}
                    {r.mahallas && <Box component="span" sx={{ color: "warning.main" }}> · {t("sch_note", { text: r.mahallas })}</Box>}</Typography>)}
                  {d.unknown_vehicles.length > 0 && <Alert severity="warning" sx={{ mt: 1 }} data-svk-unknown>
                    {t("svk_unknown_vehicles")}:
                    <Stack spacing={0.5} sx={{ mt: 0.5 }}>{d.unknown_vehicles.map((p) => <Stack key={p} direction="row" spacing={1} alignItems="center">
                      <b style={{ fontFamily: "ui-monospace, monospace" }}>{p}</b>
                      <Button size="small" variant="outlined" disabled={busy || added.has(p)} onClick={() => addNoGps(p)} data-svk-add={p}>
                        {added.has(p) ? t("svk_added") : t("svk_add_nogps")}</Button></Stack>)}</Stack>
                  </Alert>}
                  {d.letter_warnings?.length > 0 && <Alert severity="info" sx={{ mt: 1 }}>{d.letter_warnings.map((w) => <div key={w.texnika}>{w.text}</div>)}</Alert>}
                  {d.unmatched_mahallas.length > 0 && <Alert severity="warning" sx={{ mt: 1 }}>{t("svk_unmatched_mahallas")}: {d.unmatched_mahallas.join(", ")}</Alert>}
                  {d.unknown_drivers.length > 0 && <Alert severity="info" sx={{ mt: 1 }}>{t("svk_unknown_drivers")}: {d.unknown_drivers.join(", ")}</Alert>}
                </TableCell></TableRow>,
              ];
            })}
          </TableBody>
        </Table>}
        {preview && anyExisting && <FormControlLabel sx={{ mt: 1 }} control={<Checkbox checked={replace} onChange={(e) => setReplace(e.target.checked)} />}
          label={t("svk_replace")} />}
        {preview && anyExisting && replace && <TextField fullWidth multiline minRows={2} sx={{ mt: 1 }} label={t("gr_reason_svk")} value={reason}
          onChange={(e) => setReason(e.target.value)} inputProps={{ maxLength: 1000 }} id="svodka-reason" />}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{t("cancel")}</Button>
        <Button variant="contained" disableElevation onClick={run} disabled={busy || !preview || !pick.size} id="svodka-apply">
          {t("svk_apply", { n: pick.size })}</Button>
      </DialogActions>
    </Dialog>
  );
}


/** Grafik: ТЕХ СВОДКА'dagi bog'lanmagan qatorlar (mashinasi CRM'da topilmagan) — saqlangan; «GPS'siz mashina sifatida qo'shish». */
function UnlinkedBlock({ rows, district, canAdd, onLinked }: { rows: NonNullable<ScheduleDay["unlinked"]>; district: number; canAdd: boolean;
  onLinked: () => void }) {
  const { t, tErr } = useI18n();
  const [busy, setBusy] = useState(false);
  const add = async (plate: string) => {
    setBusy(true);
    try {
      const r = await gpsApi.unmatchedAddVehicle(district, plate);
      toast(t("svk_added_n", { plate: r.plate, n: r.linked }));
      onLinked();
    } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); }
  };
  return (
    <Paper variant="outlined" sx={{ p: 1.25, mt: 1.5, borderColor: "warning.main" }} id="grafik-unlinked">
      <Typography variant="subtitle2">{t("sch_unlinked_title", { n: rows.length })}</Typography>
      <Typography variant="caption" color="text.secondary" component="div" sx={{ mb: 1 }}>{t("sch_unlinked_hint")}</Typography>
      <Stack spacing={0.75}>{rows.map((r) => <Stack key={r.id} direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap"
        data-unlinked={r.raw_plate}>
        <Typography sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 700, color: "text.secondary" }}>{r.raw_plate}</Typography>
        <Chip size="small" color="warning" label={t("svk_not_found")} />
        <Typography variant="body2" color="text.secondary">{t(`svc_${r.service}`)}
          {r.task ? ` · ${t("sch_task", { name: r.task })}` : ""}{r.driver_name ? ` · ${r.driver_name}` : r.driver_text ? ` · ${r.driver_text}?` : ""}
          {r.mahalla_names.length ? ` · ${r.mahalla_names.join(", ")}` : ""}{r.mahallas ? ` · ${r.mahallas}` : ""}</Typography>
        {canAdd && <Button size="small" variant="outlined" disabled={busy} onClick={() => add(r.raw_plate)}>{t("svk_add_nogps")}</Button>}
      </Stack>)}</Stack>
    </Paper>
  );
}
