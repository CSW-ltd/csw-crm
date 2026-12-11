/** Texnika KPI kartalari (2026-12-11): kun varag'i — tanlangan kun, «Жами» — davr (oy boshidan). Har karta bosilsa — oyna:
 * chiqqan / chiqmagan (haydovchi, telefon, km, mahalla qamrovi; harakatsiz kunlar, dispetcher), km va poligon (hover — xaritada iz),
 * tezlik 65–75 / 76–90 / 91+ (vaqtlari, haydovchi), uzoq turib qolganlar (dispetcher), GPS o'rnatilmagan — faqat son. */
import { Fragment, lazy, Suspense, useEffect, useState } from "react";
import { Box, CircularProgress, Dialog, DialogContent, DialogTitle, IconButton, Link, Paper, Stack, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import PhoneIcon from "@mui/icons-material/Phone";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pct, XTable, XTd, XTh } from "@/components/XTable";
import type { TrackLine } from "@/components/TrackMap";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { TexKpi, TexPerson } from "@/types";

const TrackMap = lazy(() => import("@/components/TrackMap"));  // Leaflet — alohida bo'lak
const RED = "#d32f2f", GREEN = "#2e7d32";
const TRIP_COLORS = ["#1565c0", "#d81b60", "#ef6c00", "#6a1b9a", "#00897b", "#c62828", "#558b2f", "#4e342e"];
const BANDS = ["65–75", "76–90", "91+"];
const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const n1 = (v: number | null | undefined) => (v == null ? "—" : (Math.round(v * 10) / 10).toLocaleString("ru-RU"));
const mono = { fontFamily: "ui-monospace, monospace", fontWeight: 700 } as const;

type Open = null | "went" | "km" | "pol" | "idle" | { band: number };

function Person({ p, label }: { p: TexPerson | null | undefined; label: string }) {
  const { t } = useI18n();
  return <Stack spacing={0.25}>
    <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>{label}</Typography>
    <Typography sx={{ fontWeight: 600 }}>{p?.name || t("tk_no_driver")}</Typography>
    {p && (p.phone ? <Link href={`tel:${p.phone.replace(/\s/g, "")}`} sx={{ display: "inline-flex", alignItems: "center", gap: 0.5, ...mono }}>
      <PhoneIcon sx={{ fontSize: 16 }} />{p.phone}</Link>
      : <Typography variant="body2" color="text.secondary">{t("tk_no_phone")}</Typography>)}
  </Stack>;
}

function Dispatchers({ list }: { list: TexPerson[] }) {
  const { t } = useI18n();
  return <Paper variant="outlined" sx={{ p: 1.25, bgcolor: "action.hover" }} id="tk-dispatchers">
    {list.length ? <Stack direction="row" spacing={3} useFlexGap flexWrap="wrap">
      {list.map((d, i) => <Person key={i} p={d} label={t("tk_dispatcher")} />)}</Stack>
      : <Typography variant="body2" color="text.secondary">{t("tk_no_dispatcher")}</Typography>}
  </Paper>;
}

function Card({ label, children, onClick, id, sub }: { label: string; children: React.ReactNode; onClick?: () => void; id: string; sub?: string }) {
  return <Paper variant="outlined" id={id} onClick={onClick}
    sx={{ p: 1.25, cursor: onClick ? "pointer" : "default", transition: "border-color .15s", "&:hover": onClick ? { borderColor: "primary.main" } : undefined }}>
    <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700, display: "block", lineHeight: 1.3 }}>{label}</Typography>
    {children}
    {sub && <Typography variant="caption" color="text.secondary">{sub}</Typography>}
  </Paper>;
}

function Big({ children, color }: { children: React.ReactNode; color?: string }) {
  return <Typography sx={{ ...mono, fontSize: 24, color, lineHeight: 1.3 }}>{children}</Typography>;
}

/** Jadval + o'ngda xarita: qator ustiga kelinganda (hover) — o'sha mashinaning izi. */
function MapSide({ lines, loading, empty, note }: { lines: TrackLine[] | null; loading: boolean; empty: string; note?: string }) {
  return <Box sx={{ position: { md: "sticky" }, top: 0 }}>
    {loading ? <CircularProgress size={22} /> : lines == null ? <Typography variant="body2" color="text.secondary">{empty}</Typography>
      : !lines.some((l) => l.points.length) ? <Typography variant="body2" color="text.secondary">{note}</Typography>
        : <Suspense fallback={<CircularProgress size={22} />}><TrackMap lines={lines} /></Suspense>}
  </Box>;
}

export function TexKpis({ district, q }: { district: number; q: Record<string, string | number | undefined> | null }) {
  const { t, tErr } = useI18n();
  const [k, setK] = useState<TexKpi | null>(null);
  const [open, setOpen] = useState<Open>(null);
  const qk = JSON.stringify(q);
  useEffect(() => {
    setK(null);
    if (q) gpsApi.bookTexKpi(district, q).then(setK).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));
  }, [district, qk]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!k) return <CircularProgress size={22} />;
  const day = k.mode === "day";
  return <>
    <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "repeat(2,1fr)", md: "repeat(3,1fr)", xl: "repeat(6,1fr)" } }} id="book-tex-cards">
      <Card id="tk-went" label={t(day ? "tk_went" : "tk_went_avg")} onClick={() => setOpen("went")} sub={t("tk_fleet", { n: k.fleet })}>
        <Big>{day ? <><span style={{ color: GREEN }}>{k.went.length}</span> / <span style={{ color: k.not_went.length ? RED : undefined }}>{k.not_went.length}</span></>
          : `${n1(k.went_avg)} / ${k.fleet}`}</Big>
      </Card>
      <Card id="tk-km" label={t(day ? "tk_km" : "tk_km_p")} onClick={() => setOpen("km")}><Big>{n1(k.km_total)}</Big></Card>
      <Card id="tk-pol" label={t(day ? "tk_pol" : "tk_pol_p")} onClick={() => setOpen("pol")}><Big>{k.poligon_total}</Big></Card>
      <Card id="tk-speed" label={t("tk_speed")}>
        <Stack direction="row" spacing={0.5} sx={{ mt: 0.25 }}>
          {BANDS.map((b, i) => <Box key={b} data-band={i} onClick={() => setOpen({ band: i })}
            sx={{ flex: 1, textAlign: "center", borderRadius: 1, cursor: "pointer", py: 0.25, "&:hover": { bgcolor: "action.hover" } }}>
            <Typography sx={{ fontSize: 10.5, color: "text.disabled", fontWeight: 600, lineHeight: 1.1 }}>{b}</Typography>
            <Typography sx={{ ...mono, fontSize: 24, lineHeight: 1.15, color: i === 2 && k.speed.bands[i] ? RED : undefined }}>{k.speed.bands[i] ?? 0}</Typography>
            <Typography sx={{ fontSize: 10.5, color: "text.disabled", lineHeight: 1.1 }}>{t("tk_times")}</Typography>
          </Box>)}
        </Stack>
      </Card>
      <Card id="tk-idle" label={t("tk_long_idle", { n: k.long_idle_days })} onClick={() => setOpen("idle")}>
        <Big color={k.long_idle.length ? RED : undefined}>{k.long_idle.length}</Big></Card>
      <Card id="tk-nogps" label={t("tex_no_gps")}><Big color={k.nogps ? RED : undefined}>{k.nogps}</Big></Card>
    </Box>
    {open === "went" && <WentDialog k={k} onClose={() => setOpen(null)} />}
    {(open === "km" || open === "pol") && <TableMapDialog k={k} kind={open} district={district} onClose={() => setOpen(null)} />}
    {open && typeof open === "object" && <SpeedDialog k={k} band={open.band} onClose={() => setOpen(null)} />}
    {open === "idle" && <IdleDialog k={k} onClose={() => setOpen(null)} />}
  </>;
}

function Shell({ title, onClose, children, id, wide }: { title: React.ReactNode; onClose: () => void; children: React.ReactNode; id: string; wide?: boolean }) {
  return <Dialog open onClose={onClose} fullWidth maxWidth={wide ? "lg" : "md"} id={id}>
    <DialogTitle sx={{ display: "flex", alignItems: "center", gap: 1, pr: 1 }}><Box sx={{ flex: 1 }}>{title}</Box>
      <IconButton onClick={onClose} aria-label="close"><CloseIcon /></IconButton></DialogTitle>
    <DialogContent dividers>{children}</DialogContent>
  </Dialog>;
}

const period = (k: TexKpi) => (k.mode === "day" ? dmy(k.from) : `${dmy(k.from)} – ${dmy(k.to)}`);

function WentDialog({ k, onClose }: { k: TexKpi; onClose: () => void }) {
  const { t } = useI18n();
  const [sel, setSel] = useState<string | null>(null);
  const day = k.mode === "day";
  const item = (key: string, plate: string, right: React.ReactNode, color: string, body: React.ReactNode) =>
    <Paper key={key} variant="outlined" data-veh={plate} sx={{ mb: 0.75, borderColor: sel === key ? color : undefined }}>
      <Box component="button" type="button" onClick={() => setSel(sel === key ? null : key)}
        sx={{ all: "unset", cursor: "pointer", display: "flex", alignItems: "center", width: "100%", boxSizing: "border-box", px: 1.25, py: 0.9, gap: 1,
          "&:hover": { bgcolor: "action.hover" } }}>
        <Typography sx={{ ...mono, flex: 1 }}>{plate}</Typography>{right}
      </Box>
      {sel === key && <Box sx={{ px: 1.25, pb: 1.25 }}>{body}</Box>}
    </Paper>;
  return <Shell id="tk-went-dlg" onClose={onClose} wide title={<Stack direction="row" spacing={2} alignItems="baseline" useFlexGap flexWrap="wrap">
    <span>{t("tk_went_title")} · {period(k)}</span>
    <Typography component="span" sx={{ fontWeight: 700 }}>{t("tk_fleet", { n: k.fleet })}</Typography></Stack>}>
    <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "1fr 1fr" } }}>
      <Box id="tk-not-went">
        <Typography sx={{ fontWeight: 800, color: RED, mb: 1 }}>{t("tk_not_went_n", { n: k.not_went.length })}</Typography>
        {k.not_went.map((r) => item(`n${r.vehicle_id}`, r.plate,
          <Typography variant="body2" sx={{ color: RED, fontWeight: 700 }}>{!r.has_gps ? t("bk_t_nogps") : r.days ? t("tex_idle_days", { n: r.days }) : ""}</Typography>, RED,
          <Stack spacing={1}>
            {!r.has_gps ? <Typography variant="body2">{t("tex_no_gps")}</Typography>
              : day && <Typography variant="body2" sx={{ fontWeight: 600 }}>{r.since ? t("tk_idle_since", { n: r.days ?? "?", d: dmy(r.since) })
                : t(r.computed ? "tk_idle_unknown" : "tk_not_computed")}</Typography>}
            <Dispatchers list={k.dispatchers} />
          </Stack>))}
        {!k.not_went.length && <Typography color="text.secondary">—</Typography>}
      </Box>
      <Box id="tk-went-list">
        <Typography sx={{ fontWeight: 800, color: GREEN, mb: 1 }}>{t("tk_went_n", { n: k.went.length })}</Typography>
        {k.went.map((r) => item(`w${r.vehicle_id}`, r.plate,
          <Typography variant="body2" sx={{ ...mono }}>{day ? (r.km == null ? t("bk_t_nogps") : `${n1(r.km)} km`) : t("tk_days", { n: r.days ?? 0 })}</Typography>, GREEN,
          <Stack spacing={1.25}>
            {day && <Person p={r.driver} label={t("f_driver")} />}
            <Stack direction="row" spacing={3}>
              <Box><Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>{t(day ? "tk_km" : "tk_km_p")}</Typography>
                <Typography sx={mono}>{n1(r.km)}</Typography></Box>
              {!day && <Box><Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>{t("st3_k_days")}</Typography>
                <Typography sx={mono}>{r.days}</Typography></Box>}
            </Stack>
            {day && <Box>
              <Typography variant="caption" color="text.secondary" sx={{ fontWeight: 700 }}>{t("tk_mahallas")}</Typography>
              {r.mahallas.length ? r.mahallas.map((m) => <Stack key={m.name} direction="row" alignItems="center" spacing={1} sx={{ py: 0.25 }}>
                <Typography variant="body2" sx={{ flex: 1 }}>{m.name}</Typography>
                {m.pct == null ? <Typography variant="body2" color="text.secondary">—</Typography> : <Pct v={m.pct / 100} />}</Stack>)
                : <Typography variant="body2" color="text.secondary">{r.task || (r.service === "legal" ? t("tx_legal") : "—")}</Typography>}
            </Box>}
          </Stack>))}
        {!k.went.length && <Typography color="text.secondary">—</Typography>}
      </Box>
    </Box>
  </Shell>;
}

function TableMapDialog({ k, kind, district, onClose }: { k: TexKpi; kind: "km" | "pol"; district: number; onClose: () => void }) {
  const { t } = useI18n();
  const day = k.mode === "day";
  const [hov, setHov] = useState<number | null>(null);
  const [lines, setLines] = useState<TrackLine[] | null>(null);
  const [note, setNote] = useState<string>("");
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    if (!day || hov == null) return;
    let on = true;
    setLoading(true);
    const done = (l: TrackLine[], n = "") => { if (on) { setLines(l); setNote(n); setLoading(false); } };
    const fail = () => on && (setLines([]), setLoading(false));
    if (kind === "km") gpsApi.track(hov, k.from).then((r) => done([{ points: r.points.map((p) => [p[0], p[1]] as [number, number]), color: "#1565c0" }])).catch(fail);
    else gpsApi.bookTexPoligon(district, hov, k.from).then((r) => done(r.trips.map((x, i) => ({ points: x.points, color: TRIP_COLORS[i % TRIP_COLORS.length],
      label: `${x.n} · ${x.from}–${x.to}` })), r.trips.length !== r.report_n ? t("tk_trips_diff", { a: r.trips.length, b: r.report_n }) : "")).catch(fail);
    return () => { on = false; };
  }, [hov, kind, day, district, k.from, t]);
  const rows = kind === "km" ? k.km.map((r) => ({ ...r, val: `${n1(r.km)}` })) : k.poligon.map((r) => ({ ...r, val: String(r.n) }));
  const title = t(kind === "km" ? (day ? "tk_km" : "tk_km_p") : (day ? "tk_pol" : "tk_pol_p"));
  return <Shell id={`tk-${kind}-dlg`} onClose={onClose} wide={day} title={`${title} · ${period(k)}`}>
    <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: day ? "minmax(0,1fr) minmax(0,1.3fr)" : "1fr" }, alignItems: "start" }}>
      <Box>
        {day && <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 0.75 }}>{t("tk_hover_hint")}</Typography>}
        <XTable big maxHeight="60vh" id={`tk-${kind}-table`}>
          <thead><tr><XTh w={36}>№</XTh><XTh>{t("bk_t_vehicle")}</XTh><XTh num>{kind === "km" ? t("tex_c_km") : t("tk_pol_n")}</XTh></tr></thead>
          <tbody>
            {rows.map((r, i) => <tr key={r.vehicle_id} data-veh={r.plate} onMouseEnter={() => setHov(r.vehicle_id)}
              style={{ cursor: day ? "pointer" : undefined }}>
              <XTd num sx={hov === r.vehicle_id ? { bgcolor: "action.selected" } : undefined}>{i + 1}</XTd>
              <XTd><Typography sx={mono}>{r.plate}</Typography>{r.model && <Typography variant="caption" color="text.secondary">{r.model}</Typography>}</XTd>
              <XTd num sx={{ fontWeight: 700 }}>{r.val}</XTd></tr>)}
            <tr className="xt-total"><XTd /><XTd>{t("st3_total")}</XTd><XTd num>{kind === "km" ? n1(k.km_total) : k.poligon_total}</XTd></tr>
          </tbody>
        </XTable>
      </Box>
      {day && <Box>
        <MapSide lines={hov == null ? null : lines} loading={loading} empty={t("tk_hover_hint")} note={t("tk_no_track")} />
        {note && !loading && <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.5 }}>{note}</Typography>}
      </Box>}
    </Box>
  </Shell>;
}

function SpeedDialog({ k, band, onClose }: { k: TexKpi; band: number; onClose: () => void }) {
  const { t } = useI18n();
  const [sel, setSel] = useState<number | null>(null);
  const ev = k.speed.events.filter((e) => e.band === band);
  return <Shell id="tk-speed-dlg" onClose={onClose} title={`${t("tk_speed")} ${BANDS[band]} km/h · ${period(k)} · ${k.speed.bands[band] ?? 0} ${t("tk_times")}`}>
    {k.speed.no_times && <Typography variant="body2" color="warning.dark" sx={{ mb: 1 }}>{t("tk_no_times")}</Typography>}
    {!ev.length ? <Typography color="text.secondary">—</Typography> : <XTable big maxHeight="60vh" id="tk-speed-table">
      <thead><tr><XTh w={36}>№</XTh><XTh>{t("bk_t_vehicle")}</XTh><XTh num>{t("tk_time")}</XTh><XTh num>{t("tk_speed_v")}</XTh></tr></thead>
      <tbody>
        {ev.map((e, i) => <Fragment key={i}>
          <tr data-veh={e.plate} onClick={() => setSel(sel === i ? null : i)} style={{ cursor: "pointer" }}>
            <XTd num>{i + 1}</XTd><XTd><Link component="button" underline="hover" sx={mono}>{e.plate}</Link></XTd>
            <XTd num>{e.t}</XTd><XTd num sx={{ fontWeight: 700, color: band === 2 ? RED : undefined }}>{e.v}</XTd>
          </tr>
          {sel === i && <tr><XTd cs={4} sx={{ bgcolor: "action.hover" }}><Person p={e.driver} label={t("f_driver")} /></XTd></tr>}
        </Fragment>)}
      </tbody>
    </XTable>}
  </Shell>;
}

function IdleDialog({ k, onClose }: { k: TexKpi; onClose: () => void }) {
  const { t } = useI18n();
  return <Shell id="tk-idle-dlg" onClose={onClose}
    title={`${t("tk_long_idle", { n: k.long_idle_days })} · ${dmy(k.long_idle_on ?? k.from)}`}>
    <Stack spacing={1.5}>
      {!k.long_idle.length ? <Typography color="text.secondary">{t("tk_no_long_idle")}</Typography> : <XTable big maxHeight="55vh" id="tk-idle-table">
        <thead><tr><XTh w={36}>№</XTh><XTh>{t("bk_t_vehicle")}</XTh><XTh num>{t("tex_c_since")}</XTh><XTh num>{t("tk_idle_days_h")}</XTh></tr></thead>
        <tbody>{k.long_idle.map((r, i) => <tr key={r.vehicle_id} data-veh={r.plate}>
          <XTd num>{i + 1}</XTd><XTd><Typography sx={mono}>{r.plate}</Typography>{r.model && <Typography variant="caption" color="text.secondary">{r.model}</Typography>}</XTd>
          <XTd num>{r.since ? dmy(r.since) : "—"}</XTd><XTd num sx={{ color: RED, fontWeight: 800 }}>{r.days}</XTd></tr>)}</tbody>
      </XTable>}
      <Dispatchers list={k.dispatchers} />
    </Stack>
  </Shell>;
}
