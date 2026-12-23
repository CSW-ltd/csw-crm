/** Texnika jadvalidagi son bosilganda (3-bosqich, 2026-12-16): chapda ro'yxat, o'ngda xarita. Tezlik — qator bosilsa faqat o'sha nuqta
 * (hover'da vaqti); poligon — har reysning izi; masofa — kunlik iz («Жами»da avval kunlar). Server: services/gps/tex_detail.py. */
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Alert, Box, CircularProgress, Dialog, DialogContent, DialogTitle, IconButton, Link, Stack, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import type { TrackDot, TrackLine } from "@/components/TrackMap";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { TexDetail, TexDetailItem } from "@/types";

const TrackMap = lazy(() => import("@/components/TrackMap"));  // Leaflet — alohida bo'lak
const BANDS = ["65–75", "76–90", "91+"];
const mono = { fontFamily: "ui-monospace, monospace", fontWeight: 700 } as const;
const dmy = (s: string) => s.slice(0, 10).split("-").reverse().join(".");
const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString("ru-RU", { timeZone: "Asia/Tashkent", hour: "2-digit", minute: "2-digit", second: "2-digit" });
const dur = (s: number) => `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;

export type Drill = { kind: "speed" | "poligon" | "km"; band?: number; vehicle?: { id: number; plate: string } };
/** Jadval katagi: son bosiladigan bo'ladi (0 va bo'sh — oddiy matn); qator bosilishi ishga tushmaydi. */
export function DrillNum({ n, children, onClick, k }: { n: number | null | undefined; children: React.ReactNode; onClick?: () => void; k: string }) {
  if (!onClick || !n) return <>{children}</>;
  return <Link component="button" type="button" underline="hover" data-drill={k} onClick={(e: React.MouseEvent) => { e.stopPropagation(); onClick(); }}
    sx={{ font: "inherit", color: "inherit", textDecoration: "underline", textDecorationStyle: "dotted", textUnderlineOffset: 3,
      "&:hover": { color: "primary.main" } }}>{children}</Link>;
}

const keyOf = (x: TexDetailItem) => `${x.vehicle_id}-${x.day}-${x.n ?? x.at ?? 0}`;

export function TexDetailDialog({ district, q, drill, onClose }: { district: number; q: Record<string, string | number | undefined>; drill: Drill; onClose: () => void }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const { kind, band, vehicle } = drill;
  const [d, setD] = useState<TexDetail | null>(null);
  const [sel, setSel] = useState<TexDetailItem | null>(null);
  const [map, setMap] = useState<{ lines: TrackLine[]; dots: TrackDot[]; exact: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => {
    let on = true;
    gpsApi.bookTexDetail(district, { ...q, kind, band, vehicle_id: vehicle?.id }).then((r) => {
      if (!on) return;
      setD(r);
      if (r.items.length === 1) setSel(r.items[0]);  // bitta qator (kun izi) — darhol xaritada
    }).catch((e) => { if (on) { fail(e); onClose(); } });
    return () => { on = false; };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    setMap(null);
    if (!sel) return;
    if (kind === "speed") {
      setMap({ lines: [], exact: true, dots: sel.lat == null || sel.lng == null ? [] : [{ lat: sel.lat, lng: sel.lng, color: "#d32f2f",
        label: `${clock(sel.at!)} · ${sel.v} km/h` }] });
      return;
    }
    let on = true;
    setLoading(true);
    gpsApi.bookTexTrack(district, sel.vehicle_id, sel.day, sel.from, sel.to).then((r) => { if (!on) return;
      const p = r.points, a = p[0], b = p[p.length - 1];
      setMap({ exact: r.exact, lines: [{ points: p.map((x) => [x[0], x[1]] as [number, number]), color: "#1565c0" }],
        dots: p.length > 1 ? [{ lat: a[0], lng: a[1], color: "#2e7d32", label: `${t("td_start")} · ${clock(a[3])}` },
          { lat: b[0], lng: b[1], color: "#d32f2f", label: `${t("td_end")} · ${clock(b[3])}` }] : [] });
    }).catch((e) => on && fail(e)).finally(() => on && setLoading(false));
    return () => { on = false; };
  }, [sel, kind, district, fail, t]);

  const pg = useList(d?.items, { searchId: "td-search", reset: "",
    cols: { plate: (x) => x.plate, day: (x) => `${x.day} ${String(x.at ?? x.from ?? 0).padStart(12, "0")}`, v: (x) => x.v, km: (x) => x.km, travel: (x) => x.travel_s, inside: (x) => x.inside_s },
    text: (x) => [x.plate, x.plate.replace(/\s/g, ""), dmy(x.day), x.driver?.name] });
  const one = !!d && d.from === d.to;
  const th = (k: string, label: string, num = true) => <XTh num={num}><SortLabel s={pg.s} k={k}>{label}</SortLabel></XTh>;
  const name = kind === "speed" ? `${t("tk_speed")}${band == null ? "" : ` ${BANDS[band]} km/h`}` : t(kind === "poligon" ? "td_pol" : "td_km");
  const found = d?.items.length ?? 0;
  const note = !d || kind === "km" ? null : !d.poligon_set && !found ? t("td_pol_unset") : d.pending || d.gone
    ? [d.pending ? t("td_pending", { n: d.pending }) : "", d.gone ? t("td_gone", { n: d.gone }) : ""].filter(Boolean).join(" · ")
    : found !== Math.round(d.total) ? t("td_diff", { a: Math.round(d.total), b: found }) : null;

  return <Dialog open onClose={onClose} fullWidth maxWidth="lg" id="tex-detail">
    <DialogTitle sx={{ display: "flex", alignItems: "center", gap: 1, pr: 1 }}>
      <Box sx={{ flex: 1 }}>{name}{vehicle && <> · <Box component="span" sx={mono}>{vehicle.plate}</Box></>}
        {d && <Typography component="span" color="text.secondary"> · {one ? dmy(d.from) : `${dmy(d.from)} – ${dmy(d.to)}`}</Typography>}</Box>
      <IconButton onClick={onClose} aria-label="close" id="tex-detail-close"><CloseIcon /></IconButton>
    </DialogTitle>
    <DialogContent dividers>{!d ? <CircularProgress size={24} /> : <>
      {note && <Alert severity="info" sx={{ mb: 1.5 }} id="td-note">{note}</Alert>}
      <Box sx={{ display: "grid", gap: 2, gridTemplateColumns: { xs: "1fr", md: "minmax(0,1fr) minmax(0,1.1fr)" }, alignItems: "start" }}>
        <Box>{!found ? <Typography color="text.secondary">{t("td_empty")}</Typography> : <>
          {found > 10 && <Box sx={{ mb: 1 }}>{pg.search}</Box>}
          <XTable maxHeight="60vh" id="td-table">
            <thead><tr><XTh w={32}>№</XTh>
              {th("day", kind === "speed" ? t("tk_time") : kind === "km" ? t("td_day") : t("td_out"))}
              {kind === "speed" && <>{th("v", t("tk_speed_v"))}{th("plate", t("bk_t_vehicle"), false)}</>}
              {kind === "poligon" && <>{!vehicle && th("plate", t("bk_t_vehicle"), false)}{th("travel", t("td_travel"))}<XTh num>{t("td_enter")}</XTh>{th("inside", t("td_inside"))}<XTh num>{t("td_left")}</XTh></>}
              {kind === "km" && <>{!vehicle && th("plate", t("bk_t_vehicle"), false)}{th("km", t("tex_c_km"))}</>}
            </tr></thead>
            <tbody>{pg.rows.map((x) => { const on = !!sel && keyOf(sel) === keyOf(x), bg = on ? { bgcolor: "action.selected" } : undefined;
              const day = one ? "" : `${dmy(x.day).slice(0, 5)} `;
              const plate = <XTd sx={{ ...bg, ...mono, whiteSpace: "nowrap" }}>{x.plate}</XTd>;
              return <tr key={keyOf(x)} data-td={keyOf(x)} onClick={() => setSel(x)} style={{ cursor: "pointer" }}>
                <XTd num sx={bg}>{pg.shown.indexOf(x) + 1}</XTd>
                {kind === "speed" && <><XTd num sx={bg}>{day}{x.t}</XTd><XTd num sx={{ ...bg, fontWeight: 700, color: x.band === 2 ? "error.main" : undefined }}>{x.v}</XTd>{plate}</>}
                {kind === "poligon" && <><XTd num sx={bg}>{day}{x.start}</XTd>{!vehicle && plate}<XTd num sx={{ ...bg, fontWeight: 700 }}>{dur(x.travel_s!)}</XTd>
                  <XTd num sx={bg}>{x.enter}</XTd><XTd num sx={{ ...bg, fontWeight: 700 }}>{Math.round(x.inside_s! / 60)}</XTd><XTd num sx={bg}>{x.left}</XTd></>}
                {kind === "km" && <><XTd num sx={bg}>{dmy(x.day)}</XTd>{!vehicle && plate}<XTd num sx={{ ...bg, fontWeight: 700 }}>{x.km!.toLocaleString("ru-RU")}</XTd></>}
              </tr>; })}</tbody>
          </XTable>
          {pg.pager}
          {kind === "poligon" && <Typography variant="caption" color="text.secondary" sx={{ display: "block", mt: 0.75 }}>{t("td_travel_hint")}</Typography>}
        </>}</Box>
        <Box sx={{ position: { md: "sticky" }, top: 0 }} id="td-map">
          {!sel ? found > 0 && <Typography color="text.secondary">{t("td_pick")}</Typography> : loading || !map ? <CircularProgress size={22} />
            : !map.dots.length ? <Typography color="text.secondary">{t("td_no_point")}</Typography>
            : <Suspense fallback={<CircularProgress size={22} />}><TrackMap districts={[district]} lines={map.lines} dots={map.dots} height={440} /></Suspense>}
          {sel && map && !map.exact && !!map.dots.length && <Typography variant="caption" color="warning.main" sx={{ display: "block", mt: 0.5 }}>{t("td_rough")}</Typography>}
          {sel && <Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" sx={{ mt: 1 }}><Typography variant="body2" sx={mono}>{sel.plate}</Typography>
            <Typography variant="body2">{sel.driver?.name ?? t("tk_no_driver")}</Typography>
            {sel.driver?.phone && <Link variant="body2" href={`tel:${sel.driver.phone.replace(/\s/g, "")}`} sx={mono}>{sel.driver.phone}</Link>}</Stack>}
        </Box>
      </Box></>}
    </DialogContent>
  </Dialog>;
}
