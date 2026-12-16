/** Texnika paneli (Qamrovdan alohida) — dispatch «Texnika» bo'limi va admin Statistika › Texnika (tuman tanlanganda) uchun bitta komponent.
 * TexBook — tuman: agent Excel varaqlari kabi — «Жами» (standart, pastel qizil) va kunlar bitta qatorda; kun varag'i — A–AD,
 * qator bosilsa o'ng panel (smena chizig'i, turib qolgan sana — faqat GPS xodimi); davr — faqat Oy (oxirgi hisoblangan oy), Excel.
 * TexDistricts — 2+ tumanli xodim: tumanlar ro'yxati (chiqdi / jami, km, poligon, turib qolgan) → tuman. Manba — W1 matritsasi bilan bitta. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Box, Breadcrumbs, Button, Chip, CircularProgress, IconButton, Link, Paper, Stack, Tooltip, Typography } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi } from "@/api/endpoints";
import { MonthYearPicker, todayIso } from "@/components/PeriodFilter";
import { errorCode, errorMessage } from "@/api/client";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { BookMatrix, BookTex, BookTexDay, TexReport, TexRow } from "@/types";
import { IdleDialog, SheetStrip, TexDayPanel, TexDaySheet, TexJami } from "./BookTex";
import { type Drill, TexDetailDialog } from "./TexDetail";
import { TexKpis } from "./TexKpi";
import { useStatFmt } from "./statFmt";

type Crumb = { label: string; onClick: () => void };

function Head({ crumbs, name, children }: { crumbs: Crumb[]; name?: string; children?: React.ReactNode }) {
  return <Stack direction="row" spacing={1} alignItems="center" useFlexGap flexWrap="wrap">
    <Breadcrumbs id="tex-crumbs" sx={{ fontWeight: 600 }}>
      {crumbs.map((c) => <Link key={c.label} component="button" underline="hover" onClick={c.onClick}>{c.label}</Link>)}
      {name && <Typography fontWeight={800} color="text.primary">{name}</Typography>}
    </Breadcrumbs>
    <Box sx={{ flex: 1 }} />
    {children}
  </Stack>;
}

/** Texnika bo'limi davri — faqat Oy; boshlang'ich oy — texnika hisoblangan oxirgi kun oyi (bo'sh oyga tushib qolmaydi). */
export function useTexMonth(district?: number, enabled = true) {
  const [ym, setYm] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let on = true;
    const set = (d: string | null) => on && setYm((d ?? todayIso()).slice(0, 7));
    gpsApi.bookTexLastDay(district).then((r) => set(r.day)).catch(() => set(null));
    return () => { on = false; };
  }, [district, enabled]);
  const q = useMemo(() => (ym ? { period: "month", from: `${ym}-01` } : null), [ym]);
  return { ym, setYm, q };
}

/** params — tashqi davr (admin Statistika filtri); berilmasa — o'z Oy tanlagichi. Varaqlar: «Жами» (standart) va davr kunlari. */
export function TexBook({ district, name, crumbs = [], canEdit = false, onOpenVehicle, params, noKpi }: { district: number; name: string; crumbs?: Crumb[];
  canEdit?: boolean; onOpenVehicle?: (id: number) => void; params?: Record<string, string | number | undefined>;
  /** KPI kartalarisiz (admin Statistika, qaror 2026-12-15) */ noKpi?: boolean }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const own = useTexMonth(district, !params);
  const q = params ?? own.q;
  const qk = JSON.stringify(q);
  const [tex, setTex] = useState<BookTex | null>(null);
  const [sheet, setSheet] = useState("jami");
  const [rel, setRel] = useState(0);
  useEffect(() => { setTex(null); setSheet("jami"); if (q) gpsApi.bookTex(district, q).then(setTex).catch(fail); }, [qk, district]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (rel) gpsApi.bookTex(district, q ?? {}).then(setTex).catch(fail); }, [rel]); // eslint-disable-line react-hooks/exhaustive-deps
  const [rep, setRep] = useState<TexReport | null>(null);
  const [veh, setVeh] = useState<number | null>(null);
  useEffect(() => { setRep(null); if (sheet !== "jami") gpsApi.texnika(sheet, district).then(setRep).catch(fail); }, [sheet, district, rel, fail]);
  useEffect(() => { setVeh(null); }, [sheet, district]);
  const [day, setDay] = useState<BookTexDay | null>(null);
  useEffect(() => { setDay(null); if (veh && sheet !== "jami") gpsApi.bookTexDay(district, veh, sheet).then(setDay).catch(fail); }, [veh, sheet, district, rel, fail]);
  const [idleEdit, setIdleEdit] = useState<TexRow | null>(null);
  const [exporting, setExporting] = useState(false);
  const doExport = async () => {
    setExporting(true);
    try { await gpsApi.texnikaExport(tex?.to ?? todayIso(), district); } catch (e) { fail(e); } finally { setExporting(false); }
  };
  const [drill, setDrill] = useState<Drill | null>(null);
  const dq = sheet === "jami" ? q : { day: sheet };
  const panel = sheet !== "jami" && veh != null;
  return <Stack spacing={1.5} id="tex-book">
    <Head crumbs={crumbs} name={name}>
      {!params && own.ym && <MonthYearPicker value={own.ym} onChange={own.setYm} />}
      <Tooltip title={t("bk_xlsx_hint")}><span><Button size="small" variant="outlined" startIcon={<DownloadIcon />} disabled={exporting || !tex}
        onClick={doExport} id="tex-xlsx">{t("bk_xlsx")}</Button></span></Tooltip>
    </Head>
    {tex && <SheetStrip d={tex} sel={sheet} onSel={setSheet} />}
    {tex && !noKpi && <TexKpis key={`${sheet}-${rel}`} district={district} q={dq} />}
    <Box sx={{ display: "grid", gap: 1.5, alignItems: "start", gridTemplateColumns: { xs: "1fr", lg: panel ? "minmax(0,1fr) 360px" : "minmax(0,1fr)" } }}>
      <Paper variant="outlined" sx={{ p: 1.5, minWidth: 0 }}>
        {!tex ? <CircularProgress size={24} /> : sheet === "jami" ? <TexJami d={tex} onDrill={setDrill} /> : !rep ? <CircularProgress size={24} /> : <Stack spacing={1}>
          <Stack direction="row" spacing={1} alignItems="center">
            <Typography sx={{ fontWeight: 800 }}>{sheet.split("-").reverse().join(".")}</Typography>
            {rep.rows.some((x) => x.computed) && <Chip size="small" id="tex-day-final" color={rep.final ? "success" : "warning"} variant="outlined"
              label={t(rep.final ? "obj_final" : "obj_not_final")} />}
            <Typography variant="caption" color="text.secondary">{t("tx_day_hint")}</Typography>
          </Stack>
          <TexDaySheet rep={rep} sel={veh} onSel={setVeh} onDrill={setDrill} />
        </Stack>}
      </Paper>
      {panel && <Paper variant="outlined" id="book-panel" sx={{ p: 1.5, position: { lg: "sticky" }, top: { lg: 80 } }}>
        <Stack direction="row" alignItems="center" sx={{ mb: 1 }}>
          <Typography sx={{ fontWeight: 800, flex: 1, fontFamily: "ui-monospace, monospace" }}>{rep?.rows.find((x) => x.vehicle_id === veh)?.plate}</Typography>
          <IconButton size="small" onClick={() => setVeh(null)} aria-label="close" id="book-panel-close"><CloseIcon fontSize="small" /></IconButton>
        </Stack>
        <TexDayPanel x={day} canEdit={canEdit} onEditIdle={setIdleEdit} onOpenVehicle={onOpenVehicle} />
      </Paper>}
    </Box>
    {drill && dq && <TexDetailDialog key={JSON.stringify(drill)} district={district} q={dq} drill={drill} onClose={() => setDrill(null)} />}
    {idleEdit && <IdleDialog row={idleEdit} onClose={() => setIdleEdit(null)} onSave={async (dd) => {
      try { await gpsApi.setIdle(idleEdit.vehicle_id, dd, district); setIdleEdit(null); toast(t("saved")); setRel((x) => x + 1); } catch (e) { fail(e); }
    }} />}
  </Stack>;
}

/** 2+ tumanli xodim: tumanlar ro'yxati (W1 matritsasi texnika ustunlari) → tuman bosilsa — TexBook. */
export function TexDistricts({ onDistrict }: { onDistrict: (id: number) => void }) {
  const { t, tErr } = useI18n();
  const fmt = useStatFmt();
  const p = useTexMonth();
  const [m, setM] = useState<BookMatrix | null>(null);
  useEffect(() => { setM(null); if (p.q) gpsApi.bookMatrix(p.q).then(setM).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error")); }, [p.q, tErr]);
  const sum = (k: string) => (m?.districts ?? []).reduce((a, r) => a + (r.values[k] ?? 0), 0);
  const row = (v: Record<string, number | null>) => <>
    <XTd num>{fmt(v.went_avg, "n1")} / {fmt(v.fleet, "n1")}</XTd><XTd num>{fmt(v.km, "km")}</XTd><XTd num>{fmt(v.poligon, "cnt")}</XTd>
    <XTd num sx={(v.stuck ?? 0) > 0 ? { color: "error.main", fontWeight: 700 } : undefined}>{fmt(v.stuck, "cnt")}</XTd>
    <XTd num sx={(v.nogps ?? 0) > 0 ? { color: "error.main", fontWeight: 700 } : undefined}>{fmt(v.nogps, "cnt")}</XTd></>;
  return <Stack spacing={1.5} id="tex-districts">
    <Head crumbs={[]}>{p.ym && <MonthYearPicker value={p.ym} onChange={p.setYm} />}</Head>
    <Paper variant="outlined" sx={{ p: 1.5 }}>
      {!m ? <CircularProgress size={24} /> : <XTable big id="tex-matrix">
        <thead><tr><XTh w={200}>{t("district")}</XTh><XTh num w={140}>{t("bk_tex")}</XTh><XTh num w={100}>{t("bk_t_km")}</XTh>
          <XTh num w={90}>{t("tex_c_pol")}</XTh><XTh num w={110}>{t("bk_stuck")}</XTh><XTh num w={90}>{t("bk_t_nogps")}</XTh></tr></thead>
        <tbody>
          {m.districts.map((r) => <tr key={r.district_id} data-row={r.district_id}>
            <XTd><Link component="button" underline="hover" onClick={() => onDistrict(r.district_id!)} sx={{ fontWeight: 600 }}>{r.name}</Link></XTd>
            {row(r.values)}</tr>)}
          {m.districts.length > 1 && <tr className="xt-total"><XTd>{t("st3_total")}</XTd>
            {row({ went_avg: Math.round(sum("went_avg") * 10) / 10, fleet: Math.round(sum("fleet") * 10) / 10, km: sum("km"), poligon: sum("poligon"),
              stuck: sum("stuck"), nogps: sum("nogps") })}</tr>}
        </tbody>
      </XTable>}
    </Paper>
  </Stack>;
}
