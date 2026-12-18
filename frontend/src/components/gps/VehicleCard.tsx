/** Texnika pasporti — bento kartalar (5-bosqich, wireframe 2026-12-16). Firma faqat GPS rahbari / admin'ga, narx managerdan boshqalarga keladi (server). */
import { useEffect, useState, type ReactNode } from "react";
import { Alert, Box, Button, Chip, CircularProgress, Dialog, DialogActions, DialogContent, DialogTitle, Link, MenuItem, Stack, TextField, Typography, type SxProps } from "@mui/material";
import BackIcon from "@mui/icons-material/ArrowBack";
import { gpsApi, passportApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import { fmtCol, hmm, num0 } from "@/lib/fleet";
import { formatDateTime } from "@/lib/format";
import { openBlob } from "@/lib/openBlob";
import type { VehiclePassport } from "@/types";

const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const MONO = "ui-monospace, monospace";
const WIDE = { gridColumn: { xs: "auto", sm: "span 2" } };

function Card({ title, children, sx, id }: { title?: string; children: ReactNode; sx?: SxProps; id?: string }) {
  return <Box component="section" id={id} sx={{ bgcolor: "background.paper", border: 1, borderColor: "divider", borderRadius: 3, p: 2.25, display: "flex", flexDirection: "column", gap: 0.75, minWidth: 0, ...(sx as object) }}>
    {title && <Typography component="h3" variant="body2" fontWeight={600} sx={{ opacity: 0.8 }}>{title}</Typography>}{children}</Box>;
}
const Val = ({ children, sub, mono, size = 22 }: { children: ReactNode; sub?: ReactNode; mono?: boolean; size?: number }) => <>
  <Typography component="div" sx={{ fontSize: size, fontWeight: 700, lineHeight: 1.25, overflowWrap: "anywhere", fontFamily: mono ? MONO : undefined }}>{children ?? "—"}</Typography>
  {sub && <Typography variant="body2" color="text.secondary">{sub}</Typography>}</>;
const Rows = ({ items }: { items: [string, string][] }) => <Stack component="dl" spacing={0.75} sx={{ m: 0 }}>{items.map(([a, b]) => <Stack key={a} direction="row" justifyContent="space-between" spacing={1}>
  <Typography component="dt" variant="body2" color="text.secondary">{a}</Typography><Typography component="dd" variant="body2" fontWeight={700} sx={{ m: 0, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>{b}</Typography></Stack>)}</Stack>;

/** Boshqa tumanga ko'chirish — faqat GPS rol rahbari / admin (server `can_transfer` beradi), sabab ≥10. */
function TransferDialog({ p, onClose, onDone }: { p: VehiclePassport; onClose: () => void; onDone: () => void }) {
  const { t, tErr } = useI18n();
  const [list, setList] = useState<{ id: number; name: string }[]>([]);
  const [to, setTo] = useState<number | "">("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { gpsApi.districts().then((d) => setList(d.filter((x) => x.id !== p.district_id))).catch(() => undefined); }, [p.district_id]);
  const ok = to !== "" && reason.trim().length >= 10 && !busy;
  const go = () => {
    if (to === "") return;
    setBusy(true);
    passportApi.transfer(p.id, to, reason.trim()).then(() => { toast(t("vt_done", { d: list.find((x) => x.id === to)?.name ?? "" }), "success"); onDone(); })
      .catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error")).finally(() => setBusy(false));
  };
  return <Dialog open onClose={onClose} fullWidth maxWidth="sm" id="vt-dialog">
    <DialogTitle>{t("vt_transfer")}: {p.plate}</DialogTitle>
    <DialogContent><Stack spacing={2} sx={{ pt: 1 }}>
      <Alert severity="info">{t("vt_hint")}</Alert>
      <Typography variant="body2">{p.district} →</Typography>
      <TextField select id="vt-to" label={t("vt_to")} value={to} onChange={(e) => setTo(Number(e.target.value))}>
        {list.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}</TextField>
      <TextField id="vt-reason" label={t("vt_reason")} value={reason} onChange={(e) => setReason(e.target.value)} multiline minRows={2}
        helperText={`${reason.trim().length}/10`} error={reason.length > 0 && reason.trim().length < 10} />
    </Stack></DialogContent>
    <DialogActions><Button onClick={onClose}>{t("cancel")}</Button>
      <Button variant="contained" disableElevation id="vt-go" disabled={!ok} onClick={go}>{t("vt_transfer")}</Button></DialogActions>
  </Dialog>;
}

export function VehicleCard({ id, year, canEdit, bump, onBack, onEdit, onMap }: { id: number; year?: number; canEdit: (district: number) => boolean; bump: number;
  onBack: () => void; onEdit: () => void; onMap?: (id: number) => void }) {
  const { t, tErr } = useI18n();
  const [p, setP] = useState<VehiclePassport | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [photo, setPhoto] = useState<string | null>(null);
  const [moving, setMoving] = useState(false);
  const [mine, setMine] = useState(0);
  useEffect(() => {
    let live = true;
    passportApi.get(id, year).then((d) => { if (live) { setP(d); setErr(null); } }).catch((e) => live && setErr(tErr(errorCode(e), errorMessage(e))));
    return () => { live = false; };
  }, [id, year, bump, mine]);  // eslint-disable-line react-hooks/exhaustive-deps
  const photoId = p?.files.photo?.id;
  useEffect(() => {
    if (!photoId) { setPhoto(null); return; }
    let url: string | null = null, live = true;
    passportApi.file(id, photoId).then((b) => { if (live) { url = URL.createObjectURL(b); setPhoto(url); } }).catch(() => undefined);
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  }, [id, photoId]);
  const back = <Button startIcon={<BackIcon />} onClick={onBack} id="vc-back">{t("mv_nav")}</Button>;
  if (!p) return <Stack spacing={1.5} alignItems="flex-start">{back}{err ? <Alert severity="error">{err}</Alert> : <CircularProgress size={24} />}</Stack>;
  const v = p.total.values, max = Math.max(1, ...p.total.km_months.map((x) => x ?? 0));
  const months = t("vc_months").split(" ");
  const tech = p.files.tech, last = p.events[0];

  return <Stack spacing={1.5} id="vehicle-card">
    <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">{back}<Box sx={{ flex: 1 }} />
      {onMap && p.has_gps && p.is_active && <Button variant="outlined" onClick={() => onMap(p.id)}>{t("mv_on_map")}</Button>}
      {p.can_transfer && <Button variant="outlined" id="vc-transfer" onClick={() => setMoving(true)}>{t("vt_transfer")}</Button>}
      {p.is_active && canEdit(p.district_id) && <Button variant="contained" disableElevation id="vc-edit" onClick={onEdit}>{t("edit")}</Button>}</Stack>
    {moving && <TransferDialog p={p} onClose={() => setMoving(false)} onDone={() => { setMoving(false); setMine((x) => x + 1); }} />}
    {err && <Alert severity="error">{err}</Alert>}
    {p.broken && <Alert severity="warning">{t("vp_broken")}: {dmy(p.broken.from_day)} · {p.broken.reason}</Alert>}
    <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "minmax(0,1fr)", sm: "repeat(2, minmax(0,1fr))", md: "repeat(4, minmax(0,1fr))" } }}>
      <Card sx={{ ...WIDE, gridRow: { md: "span 2" } }}>
        <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center" justifyContent="space-between">
          <Typography component="h2" sx={{ fontFamily: MONO, fontWeight: 700, fontSize: { xs: 28, md: 36 }, lineHeight: 1.2 }}>{p.plate}</Typography>
          <Stack direction="row" spacing={0.75}><Chip size="small" color={p.broken ? "error" : "success"} label={t(p.broken ? "vp_broken" : "vp_ok")} />
            <Chip size="small" color={p.has_gps ? "success" : "warning"} label={t(p.has_gps ? "vp_gps_yes" : "vp_gps_no")} /></Stack></Stack>
        <Box sx={{ mt: 1, flex: 1, minHeight: 200, borderRadius: 2, bgcolor: "action.hover", display: "grid", placeItems: "center", overflow: "hidden", position: "relative" }}>
          {photo ? <Box component="img" src={photo} alt={p.plate} sx={{ position: "absolute", inset: 0, width: "100%", height: "100%", objectFit: "cover" }} />
            : <Typography color="text.secondary">{t(p.files.photo ? "loading" : "vc_no_photo")}</Typography>}</Box>
      </Card>
      <Card title={t("vp_kind")}><Val sub={p.year ? `${t("vp_year")}: ${p.year}` : p.model}>{p.kind}</Val></Card>
      <Card title={t("vp_fuel")}><Val sub={`${t("fy_total")}: ${fmtCol(v.fuel, "l")}`}>{p.fuel && t(`vp_fuel_${p.fuel}` as MessageKey)}</Val></Card>
      {p.firm !== undefined && <Card id="vc-firm" title={t("fm_firm")}><Val size={18} sub={p.firm && `${t("stir")} ${p.firm.stir}`}>{p.firm?.name ?? t("fm_none")}</Val></Card>}
      <Card title={t("vc_place")} sx={p.firm === undefined ? WIDE : undefined}><Val size={18} sub={p.driver ? `${p.driver.name}${p.driver.phone ? ` · ${p.driver.phone}` : ""}` : t("vc_no_driver")}>{p.district}</Val></Card>
      <Card title={t("vc_km", { y: p.total.year })} id="vc-km" sx={{ ...WIDE, bgcolor: "#1d6b4f", color: "#fff", borderColor: "#1d6b4f" }}>
        <Typography sx={{ fontSize: 38, fontWeight: 700, letterSpacing: "-.02em", lineHeight: 1.15 }}>{num0(v.km)}</Typography>
        {!p.total.started && <Typography variant="body2">{t("fy_not_started", { d: dmy(p.total.from) })}</Typography>}
        <Stack direction="row" spacing={0.75} alignItems="flex-end" sx={{ mt: "auto", height: 140 }}>
          {p.total.km_months.map((x, i) => <Box key={i} title={x == null ? undefined : `${num0(x)} km`} sx={{ flex: 1, minWidth: 0, textAlign: "center", fontSize: { xs: 9, md: 11 } }}>
            {x != null && <b>{num0(x)}</b>}<Box sx={{ height: x ? `${Math.max(3, (x / max) * 90)}px` : "2px", bgcolor: x ? "#fff" : "rgba(255,255,255,.3)", borderRadius: 1, my: 0.5 }} />{months[i]}</Box>)}</Stack>
      </Card>
      <Card title={t("vc_work")}><Rows items={[[t("st3_k_days"), num0(v.days)], [t("st3_k_poligon"), num0(v.poligon)], [t("st3_k_gaz"), num0(v.gaz)],
        [t("vc_motor"), hmm(v.t_motor)], [t("vc_move"), hmm(v.t_move)], [t("fy_stuck"), num0(v.stuck ?? 0)]]} /></Card>
      <Card title={t("fy_speed")}><Val>{num0(v.speed_n)}</Val><Rows items={[["65–75 km/h", num0(v.sp1)], ["76–90 km/h", num0(v.sp2)], ["91+ km/h", num0(v.sp3)]]} /></Card>
      <Card title={t("vp_engine_no")}><Val mono size={18}>{p.engine_no}</Val></Card>
      <Card title={t("vp_chassis_no")}><Val mono size={18}>{p.chassis_no}</Val></Card>
      <Card title={t("vp_tech_no")}><Val mono size={18}>{p.tech_no}</Val>
        {tech && <Link component="button" variant="body2" sx={{ textAlign: "left" }} onClick={() => openBlob(() => passportApi.file(id, tech.id)).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"))}>{t("vc_scan")}</Link>}</Card>
      <Card title={t("vp_camera")}><Val size={18}>{p.camera == null ? "—" : t(p.camera ? "vp_has" : "vp_hasnt")}</Val></Card>
      {p.sees_price && <Card id="vc-price" title={t("vp_price")} sx={WIDE}><Val size={26} sub={p.price_on && dmy(p.price_on)}>{p.price == null ? "—" : p.price.toLocaleString("ru-RU")}</Val></Card>}
      <Card title={t("vc_last")} sx={p.sees_price ? WIDE : { gridColumn: "1 / -1" }}>{last ? <><Typography sx={{ whiteSpace: "pre-wrap" }} fontWeight={600}>{last.summary}</Typography>
        <Typography variant="body2" color="text.secondary">{formatDateTime(new Date(last.at + "Z"))} · {last.by ?? "—"}</Typography></> : "—"}</Card>
      {!!p.transfers?.length && <Card id="vc-transfers" title={t("vt_history")} sx={{ gridColumn: "1 / -1" }}>
        {p.transfers.map((x, i) => <Box key={i}><Typography fontWeight={600}>{dmy(x.day)} · {x.from ?? "—"} → {x.to ?? "—"}
          {x.origin === "gps" && <Chip size="small" color="warning" label={t("vt_origin_gps")} sx={{ ml: 1 }} />}</Typography>
          <Typography variant="body2" color="text.secondary">{x.by ?? "SmartGPS"} · {x.reason}</Typography></Box>)}</Card>}
    </Box>
  </Stack>;
}
