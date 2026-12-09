/** W2c: tuman kitobi › MFY qamrovi (wireframe «Tuman — MFY haftalik varaq») va «Соатлик» tabi.
 * Hafta — kitob tepasidagi «Hafta ‹ ›» dan (Oy rejimida — oy haftalari tugmalari); jadval — agent haftalik varag'i ustunlari
 * (coverage_view.weeks_data, Excel bilan bitta manba); tayoqcha raqamlari — jadval ostida «▸» bo'limlar. */
import { useCallback, useEffect, useState } from "react";
import { Alert, Box, Chip, CircularProgress, Collapse, Stack, Typography } from "@mui/material";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pct, XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { Hourly, MahName, SAME_W, cellPct, selSx, type Pick } from "@/pages/admin/stats/AgentMfy";
import type { AgMfy, AgWeek } from "@/types";

const dm = (s: string) => s.slice(8, 10) + "." + s.slice(5, 7);

/** MFY qamrovi: week — tanlangan hafta dushanbasi (Hafta rejimi) yoki null (Oy rejimi — oy haftalaridan tanlanadi). */
export function BookMfy({ district, month, week, sel, onPick }: { district: number; month: string; week: string | null } & Pick) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<AgMfy | null>(null);
  const [missing, setMissing] = useState(false);
  const [pick, setPick] = useState<string | null>(null);  // Oy rejimida tanlangan hafta
  const sheet = week ?? pick;
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => { setPick(null); }, [month, district]);
  useEffect(() => {
    let off = false;
    setMissing(false);
    setData(null);
    // Oy rejimi, hafta tanlanmagan: varaqlar ro'yxati olinadi va eng yangi hafta ochiladi
    gpsApi.bookAgentMfy(district, { month, sheet: sheet ?? "weeks" }).then((r) => {
      if (off) return;
      if (!sheet) { const w = r.sheets.find((x) => x.key !== "hourly"); if (w) setPick(w.key); else setData(r); return; }
      setData(r);
    }).catch((e) => { if (off) return; if (["not_found", "sheet_not_found"].includes(errorCode(e))) setMissing(true); else fail(e); });
    return () => { off = true; };
  }, [district, month, sheet, fail]);

  const weeks = data?.sheets.filter((x) => x.key !== "hourly") ?? [];
  return <Stack spacing={1.5} id="book-mfy">
    {week == null && weeks.length > 0 && <Stack direction="row" spacing={0.75} useFlexGap flexWrap="wrap" id="book-mfy-weeks">
      {[...weeks].reverse().map((w) => <Chip key={w.key} label={w.label} clickable data-week={w.key} onClick={() => setPick(w.key)}
        color={sheet === w.key ? "primary" : "default"} variant={sheet === w.key ? "filled" : "outlined"} sx={{ fontFamily: "ui-monospace, monospace" }} />)}
    </Stack>}
    {missing ? <Alert severity="info" id="book-mfy-missing">{t("bk_m_missing")}</Alert>
      : !data ? <CircularProgress size={24} />
      : data.week ? <MfyWeek w={data.week} vmax={data.vmax} sel={sel} onPick={onPick} />
      : <Typography color="text.secondary">{t("bk_m_missing")}</Typography>}
  </Stack>;
}

function MfyWeek({ w, vmax, sel, onPick }: { w: AgWeek; vmax: number } & Pick) {
  const { t } = useI18n();
  return <Stack spacing={1.5}>
    <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 700 }}>Иш якунларига бир хафталик эришилган қамров даражаси · {dm(w.from)}–{dm(w.to)}</Typography>
      <Typography variant="caption" color="text.secondary"><Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>—</Box> шу куни техника
        чиққан, лекин қамров ўзгармаган; бўш — техника чиқмаган</Typography>
    </Stack>
    <XTable id="book-mfy-week" big maxHeight="70vh">
      <thead>
        <tr><XTh rs={2} w={40}>№</XTh><XTh rs={2} w={200}>Қамраб олинган МФЙ</XTh>
          <XTh rs={2} num w={70}>{"Жами\nтайоқча"}</XTh><XTh rs={2} num w={70}>Ўтилган</XTh><XTh rs={2} num w={70}>{"Ўтил-\nмаган"}</XTh>
          <XTh rs={2} num w={70}>{"Тез\nўтилган"}</XTh><XTh rs={2} num w={80}>Қамров</XTh>
          <XTh cs={7}>Шу кунга кўра эришилган қамров даражаси, %</XTh></tr>
        <tr>{w.days.map((d) => <XTh key={d.date} num w={56}>{`${d.wd}\n${dm(d.date)}`}</XTh>)}</tr>
      </thead>
      <tbody>
        {w.rows.map((r) => <tr key={r.n} data-mfy={r.name}>
          <XTd num>{r.n}</XTd>
          <XTd sx={selSx(sel === r.id)}>{sel === r.id && <Box component="span" sx={{ color: "primary.main", fontWeight: 800, mr: 0.5 }}>▸</Box>}
            <MahName id={r.id} name={r.name} sel={sel} onPick={onPick} /></XTd>
          <XTd num>{r.jami}</XTd><XTd num>{r.cov}</XTd>
          <XTd num sx={r.unc ? { color: "error.main", fontWeight: 700 } : undefined}>{r.unc}</XTd>
          <XTd num sx={r.fast ? { color: "#8e24aa", fontWeight: 700 } : undefined}>{r.fast}</XTd>
          <XTd num><Pct v={r.pct} /></XTd>
          {r.days.map((c, j) => <XTd key={j} num>{cellPct(c, SAME_W)}</XTd>)}
        </tr>)}
        {!w.rows.length && <tr><XTd cs={14} sx={{ color: "text.secondary", textAlign: "center", py: 2 }}>{t("bk_m_missing")}</XTd></tr>}
        <tr className="xt-total"><XTd /><XTd>Жами</XTd>
          <XTd num>{w.total.jami}</XTd><XTd num>{w.total.cov}</XTd><XTd num>{w.total.unc}</XTd><XTd num>{w.total.fast}</XTd>
          <XTd num><Pct v={w.total.pct} /></XTd>{w.total.days.map((v, j) => <XTd key={j} num><Pct v={v} /></XTd>)}</tr>
      </tbody>
    </XTable>
    <IdList id="book-mfy-fast" title={`${vmax} км/с дан баланд ўтилган тайоқчалар №`} rows={w.rows.filter((r) => r.fast_ids).map((r) => [r.id, r.name, r.fast_ids!])}
      sel={sel} onPick={onPick} />
    <IdList id="book-mfy-unc" title="Қамраб олинмаган тайоқчалар №" rows={w.rows.filter((r) => r.unc_ids).map((r) => [r.id, r.name, r.unc_ids!])}
      sel={sel} onPick={onPick} />
  </Stack>;
}

/** Jadval ostidagi ochiladigan «▸» bo'lim: har mahalla bo'yicha tayoqcha raqamlari (agent varag'idagi ro'yxat ustuni). */
function IdList({ id, title, rows, sel, onPick }: { id: string; title: string; rows: [number, string, string][] } & Pick) {
  const [open, setOpen] = useState(false);
  return <Box id={id} sx={{ borderTop: 1, borderColor: "divider", pt: 0.75 }}>
    <Box component="button" type="button" onClick={() => setOpen(!open)} data-open={open ? 1 : 0}
      sx={{ all: "unset", cursor: "pointer", fontWeight: 700, fontSize: 14, color: rows.length ? "text.primary" : "text.disabled", "&:hover": { color: "primary.main" } }}>
      <Box component="span" sx={{ color: "primary.main", mr: 0.75 }}>{open ? "▾" : "▸"}</Box>{title}
      <Box component="span" sx={{ color: "text.secondary", fontWeight: 400, ml: 1 }}>({rows.length})</Box>
    </Box>
    <Collapse in={open}>
      <Stack spacing={0.5} sx={{ mt: 0.75, pl: 2.5 }}>
        {rows.map(([mid, name, ids]) => <Box key={mid} sx={{ display: "grid", gridTemplateColumns: "220px 1fr", gap: 1.5, fontSize: 14, ...selSx(sel === mid) }}>
          <Box sx={{ fontWeight: 600 }}><MahName id={mid} name={name} sel={sel} onPick={onPick} /></Box>
          <Box sx={{ fontFamily: "ui-monospace, monospace", color: "text.secondary", wordBreak: "break-word" }}>{ids}</Box>
        </Box>)}
      </Stack>
    </Collapse>
  </Box>;
}

/** «Соатлик» tabi: agentning soatlik varag'i (kunlar lentasi, nazorat soatlari) — oy bo'yicha. */
export function BookHourly({ district, name, month, sel, onPick }: { district: number; name: string; month: string } & Pick) {
  const { tErr } = useI18n();
  const [data, setData] = useState<AgMfy | null>(null);
  useEffect(() => {
    setData(null);
    gpsApi.bookAgentMfy(district, { month, sheet: "hourly" }).then(setData).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));
  }, [district, month, tErr]);
  if (!data) return <CircularProgress size={24} />;
  return <Hourly key={`${district}-${month}`} data={data} blocks={data.hourly ?? []} district={name} sel={sel} onPick={onPick} />;
}
