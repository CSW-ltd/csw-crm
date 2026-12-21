import { useCallback, useEffect, useState } from "react";
import { Box, Button, CircularProgress, Link, Paper, Stack, TextField, Typography } from "@mui/material";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useList } from "@/components/ListTools";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { getSocket } from "@/lib/socket";
import type { MessageKey } from "@/i18n/messages";
import type { GpsAlertItem, GpsAlertKind, GpsAlertList } from "@/types";

export const todayLocal = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 10);
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const NOTE_MIN = 10;
/** Shundan ko'p obyekt bo'lsa — «+N» bilan qisqartiriladi */
const PLACES = 6;
/** Rang ma'nosi wireframe v3 dagidek: kirmagan / o'zgarmagan — qizil, tashqarida — sariq, GPS yo'q — kulrang. */
const COLOR: Record<GpsAlertKind, string> = { no_entry: "error.main", cov_same: "error.main", out_long: "warning.main", no_gps: "grey.500",
  gps_missing: "warning.main", sv_missing: "warning.main", sv_letters: "info.main", zone_error: "error.main", zone_drift: "info.main" };

/**
 * «Ogohlantirishlar» (GPS PR-G1): gps-worker yozgan kun ogohlantirishlari. Ochiq va ko'rilmaganlar yuqorida; «Ko'rdim»ni hudud
 * manageri bosadi (izoh majburiy, oylik hisobotga tushadi) — pastga tushadi, kulrang, jurnalda qoladi. GPS xodimi va admin faqat ko'radi.
 * Har birida texnika raqami va obyekt (mahalla / МСП / konteyner). Bugun — socket `gps:alerts` bilan yangilanadi.
 */
export function AlertsTab({ district, title, canAck, onGo, compact, day: fixedDay }: { district: number; title?: string; canAck: boolean;
  onGo: (target: "mahalla" | "vehicle") => void; compact?: boolean; day?: string }) {
  const { t, tErr } = useI18n();
  const [ownDay, setDay] = useState(todayLocal());
  const day = fixedDay ?? ownDay;
  const [data, setData] = useState<GpsAlertList | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const load = useCallback(() => gpsApi.alerts(day, district).then(setData).catch(fail), [day, district, fail]);
  useEffect(() => { setData(null); load(); }, [load]);
  useEffect(() => {
    if (day !== todayLocal()) return;
    const s = getSocket();
    const on = (ev: { district_id: number }) => { if (ev.district_id === district) load(); };
    s.on("gps:alerts", on);
    const poll = window.setInterval(load, 60_000);  // zaxira: socket uzilsa ham; davom etayotganlar daqiqasi yangilanadi
    return () => { s.off("gps:alerts", on); window.clearInterval(poll); };
  }, [day, district, load]);

  const acked = (x: GpsAlertItem) => setData((d) => d && { ...d, items: [...d.items.filter((i) => i.id !== x.id), x],
    open: d.items.filter((i) => i.id !== x.id && i.active && !i.ack).length });
  const pg = useList(data?.items, { cols: {}, text: (x) => [x.plate, x.mahalla, x.note, ...x.vehicles, ...x.places, t(`al_kind_${x.kind}` as MessageKey)] });

  return (
    <Paper variant="outlined" sx={{ p: compact ? 1.5 : 2, ...(compact ? { maxHeight: 560, overflow: "auto" } : {}) }} data-alerts={district}>
      <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap" sx={{ mb: 1.5 }}>
        <Typography variant={compact ? "subtitle1" : "h6"} sx={{ fontWeight: 700 }}>{title ? `${title} — ` : ""}{t("al_title")}{compact ? "" : ` — ${dmy(day)}`}</Typography>
        {!compact && <TextField size="small" type="date" value={day} onChange={(e) => setDay(e.target.value || todayLocal())} sx={{ width: 160 }}
          inputProps={{ "aria-label": t("sch_day") }} />}
        {data && <Typography variant="body2" color="text.secondary" data-alerts-open>{t("al_open", { n: data.open })}</Typography>}
      </Stack>
      {!data ? <CircularProgress size={24} /> : data.items.length === 0
        ? <Typography color="text.secondary">{t("al_none")}</Typography>
        : <>{!compact && <Box sx={{ mb: 1 }}>{pg.search}</Box>}<Stack spacing={1}>{pg.rows.map((x) => <AlertRow key={x.id} x={x} canAck={canAck} onAcked={acked} onGo={onGo} fail={fail} />)}</Stack>{pg.pager}</>}
      {!compact && <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 1.5 }}>{t(canAck ? "al_hint_ack" : "al_hint")}</Typography>}
    </Paper>
  );
}

function AlertRow({ x, canAck, onAcked, onGo, fail }: { x: GpsAlertItem; canAck: boolean; onAcked: (x: GpsAlertItem) => void;
  onGo: (target: "mahalla" | "vehicle") => void; fail: (e: unknown) => void }) {
  const { t } = useI18n();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [all, setAll] = useState(false);
  const dim = !!x.ack || !x.active;
  const who = x.mahalla ?? x.note ?? x.plate ?? "";
  const text = t(`al_${x.kind}` as MessageKey, { who, t: x.started, min: x.minutes ?? 0, pct: x.pct ?? 0, plate: x.plate ?? "" });
  const ack = async () => {
    setBusy(true);
    try { onAcked(await gpsApi.ackAlert(x.id, note.trim())); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  return (
    <Box data-alert={x.kind} data-alert-id={x.id} sx={{ display: "grid", gridTemplateColumns: "4px 1fr auto", gap: 1.25, p: 1, pl: 0,
      borderRadius: 1, border: 1, borderStyle: x.ack ? "dashed" : "solid", borderColor: "divider", opacity: x.ack ? 0.7 : 1,
      bgcolor: dim ? "transparent" : "action.hover" }}>
      <Box sx={{ bgcolor: x.ack ? "grey.400" : COLOR[x.kind], borderRadius: "0 3px 3px 0" }} />
      <Box sx={{ minWidth: 0 }}>
        <Link component="button" underline="hover" color="inherit" onClick={() => onGo(x.mahalla_id ? "mahalla" : "vehicle")}
          sx={{ fontWeight: x.ack ? 400 : 600, textAlign: "left" }}>{text}</Link>
        <Typography variant="caption" color="text.secondary" component="div">
          {t(`al_kind_${x.kind}` as MessageKey)} · {x.active ? t("al_active") : x.ended ? t("al_ended", { t: x.ended }) : ""}
        </Typography>
        <Typography variant="body2" component="div" data-alert-vehicles sx={{ mt: 0.25 }}><Box component="span" sx={{ color: "text.secondary" }}>{t("al_vehicle")}: </Box>
          <Box component="span" sx={{ fontFamily: "ui-monospace, monospace", fontWeight: 600 }}>{x.vehicles.join(", ") || "—"}</Box></Typography>
        <Typography variant="body2" component="div" data-alert-places><Box component="span" sx={{ color: "text.secondary" }}>{t("al_place")}: </Box>
          {x.places.length > PLACES && !all ? <>{x.places.slice(0, PLACES).join(", ")} <Link component="button" onClick={() => setAll(true)}>+{x.places.length - PLACES}</Link></>
            : x.places.join(", ") || "—"}</Typography>
        {x.ack && <Typography variant="caption" color="text.secondary" component="div" data-alert-ack>
          {t("al_acked", { by: x.ack.by, t: x.ack.at })}{x.ack.note ? ` — ${x.ack.note}` : ""}</Typography>}
        {!x.ack && canAck && <Stack direction="row" spacing={1} sx={{ mt: 0.75 }}>
          <TextField size="small" value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("al_note")}
            helperText={note.trim() && note.trim().length < NOTE_MIN ? t("gr_reason_min", { n: NOTE_MIN - note.trim().length }) : undefined}
            inputProps={{ maxLength: 300, "aria-label": t("al_note") }} sx={{ flex: 1, maxWidth: 360 }} />
          <Button size="small" variant="outlined" onClick={ack} disabled={busy || note.trim().length < NOTE_MIN} data-alert-ack-btn sx={{ alignSelf: "flex-start", minHeight: 40 }}>{t("al_ack")}</Button>
        </Stack>}
      </Box>
      <Typography variant="caption" sx={{ fontFamily: "monospace", color: "text.secondary", pr: 1 }}>{x.started}</Typography>
    </Box>
  );
}
