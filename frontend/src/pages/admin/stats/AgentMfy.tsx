/** S6a: MFY qamrovi — Windows agenti Excel'idagi varaqlar brauzerda: «Соатлик» (kun bloklari) va haftalik varaqlar tab ko'rinishida.
 * Ustunlar ketma-ketligi, sarlavhalar (kirill — Excel'dagidek), «Жами» qatorlari va ranglar Excel bilan bir xil; ma'lumot serverda
 * Excel bilan bitta manbadan (coverage_view.hourly_table / weeks_data). KPI — faqat shu varaqning «Жами» qatoridan. */
import { useEffect, useState, type ReactNode } from "react";
import { Alert, Box, Button, CircularProgress, MenuItem, Paper, Stack, Tab, Tabs, TextField, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import { gpsApi, topicsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import type { AgCell, AgHourlyBlock, AgMfy, AgWeek } from "@/types";

const HDR = "#DDEBF7", TOT = "#F2F2F2", NOCHG = "#FF4B4B", BORDER = "1px solid #999", INK = "#1b1b1b";  // rangli katakda matn — doim qora (qorong'i mavzuda ham)
/** Excel'dagi shartli formatlash: < 50% — qizg'ish, 50–90% — sariq, ≥ 90% — yashil. */
const pctBg = (v: number | null | undefined) => v == null ? undefined : v < 0.5 ? "#F8CBAD" : v < 0.9 ? "#FFE699" : "#C6EFCE";
const pct = (v: number | null | undefined) => v == null ? "" : `${Math.round(v * 100)}%`;
const hm = (s: number | null | undefined) => {
  if (s == null) return "";
  const m = Math.round(s / 60);
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
};
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const thisMonth = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 7);

const cellSx = { border: BORDER, px: 0.75, py: 0.4, fontSize: 12.5, lineHeight: 1.3, verticalAlign: "middle" } as const;
const hSx = { ...cellSx, bgcolor: HDR, color: INK, fontWeight: 700, textAlign: "center", whiteSpace: "pre-line", fontSize: 12 } as const;

function Th({ children, rs, cs, w, sx }: { children?: ReactNode; rs?: number; cs?: number; w?: number; sx?: object }) {
  return <Box component="th" rowSpan={rs} colSpan={cs} sx={{ ...hSx, minWidth: w, ...sx }}>{children}</Box>;
}
function Td({ children, rs, cs, bg, bold, left, sx }: { children?: ReactNode; rs?: number; cs?: number; bg?: string; bold?: boolean; left?: boolean; sx?: object }) {
  return <Box component="td" rowSpan={rs} colSpan={cs}
    sx={{ ...cellSx, bgcolor: bg, color: bg ? INK : undefined, fontWeight: bold ? 700 : 400, textAlign: left ? "left" : "center", ...sx }}>{children}</Box>;
}
function PctTd({ c, rs, bold, bg }: { c: AgCell | number | null | undefined; rs?: number; bold?: boolean; bg?: string }) {
  if (c != null && typeof c === "object" && "same" in c) return <Td rs={rs} bg={NOCHG} bold={bold} />;
  const v = c == null ? null : typeof c === "number" ? c : c.v;
  return <Td rs={rs} bg={pctBg(v) ?? bg} bold={bold}>{pct(v)}</Td>;
}
const tableSx = { borderCollapse: "collapse", width: "max-content", minWidth: "100%", bgcolor: "background.paper",
  "& thead": { position: "sticky", top: 0, zIndex: 2 } } as const;

function Kpis({ items }: { items: [string, string, string?][] }) {
  return <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "repeat(2, minmax(0,1fr))", md: `repeat(${Math.min(items.length, 6)}, minmax(0,1fr))` } }}>
    {items.map(([label, value, bg]) => <Paper key={label} variant="outlined" sx={{ p: 1.25, bgcolor: bg, color: bg ? INK : undefined }} data-agkpi={label}>
      <Typography variant="caption" sx={{ display: "block", lineHeight: 1.3, whiteSpace: "pre-line", color: bg ? INK : "text.secondary", opacity: bg ? 0.75 : 1 }}>{label}</Typography>
      <Typography sx={{ fontFamily: "ui-monospace, monospace", fontSize: 22, fontWeight: 700 }}>{value || "—"}</Typography>
    </Paper>)}
  </Box>;
}

export function AgentMfy({ districts, initialDistrict }: { districts: { id: number; name: string }[]; initialDistrict?: number }) {
  const { t, tErr } = useI18n();
  const [district, setDistrict] = useState<number | "">(initialDistrict ?? districts[0]?.id ?? "");
  const [month, setMonth] = useState(thisMonth());
  const [sheet, setSheet] = useState("hourly");
  const [data, setData] = useState<AgMfy | null>(null);
  const [loading, setLoading] = useState(false);
  useEffect(() => { if (initialDistrict) setDistrict(initialDistrict); }, [initialDistrict]);
  useEffect(() => {
    if (district === "") return;
    setLoading(true);
    topicsApi.agentMfy({ district_id: district, month, sheet })
      .then((r) => { setData(r); if (r.sheet !== sheet) setSheet(r.sheet); })
      .catch((e) => {
        if (errorCode(e) === "not_found" && sheet !== "hourly") { setSheet("hourly"); return; }
        toast(tErr(errorCode(e), errorMessage(e)), "error");
      })
      .finally(() => setLoading(false));
  }, [district, month, sheet, tErr]);
  const dName = districts.find((d) => d.id === district)?.name ?? "";
  const download = () => data && gpsApi.coverageExport(data.day, data.district_id).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));

  return (
    <Stack spacing={1.5} id="ag-mfy">
      <Stack direction="row" spacing={1} alignItems="center" flexWrap="wrap" useFlexGap>
        <TextField select size="small" label={t("ag_district")} value={district} sx={{ minWidth: 200 }} id="ag-district"
          onChange={(e) => { setDistrict(Number(e.target.value)); setSheet("hourly"); }}>
          {districts.map((d) => <MenuItem key={d.id} value={d.id}>{d.name}</MenuItem>)}
        </TextField>
        <TextField size="small" type="month" label={t("ag_month")} value={month} id="ag-month" InputLabelProps={{ shrink: true }}
          inputProps={{ max: thisMonth() }} onChange={(e) => { if (e.target.value) { setMonth(e.target.value); setSheet("hourly"); } }} />
        {loading && <CircularProgress size={18} />}
        <Box sx={{ flex: 1 }} />
        <Button variant="outlined" size="small" startIcon={<DownloadIcon />} onClick={download} disabled={!data} id="ag-xlsx">{t("ag_download")}</Button>
      </Stack>
      {district === "" ? <Alert severity="info">{t("ag_pick_district")}</Alert> : !data ? <CircularProgress size={24} /> : <>
        <Tabs value={data.sheets.some((s) => s.key === sheet) ? sheet : false} onChange={(_, v: string) => setSheet(v)} variant="scrollable"
          scrollButtons="auto" id="ag-sheets" sx={{ borderBottom: 1, borderColor: "divider", minHeight: 36,
            "& .MuiTab-root": { minHeight: 36, textTransform: "none", fontFamily: "ui-monospace, monospace", fontSize: 13 } }}>
          {data.sheets.map((s) => <Tab key={s.key} value={s.key} label={s.label} data-sheet={s.key} />)}
        </Tabs>
        <Box sx={{ opacity: loading ? 0.55 : 1, transition: "opacity .2s" }}>
          {data.sheet === "hourly" && data.hourly ? <Hourly data={data} blocks={data.hourly} district={dName} />
            : data.week ? <Week w={data.week} vmax={data.vmax} /> : null}
        </Box>
      </>}
    </Stack>
  );
}

function Hourly({ data, blocks, district }: { data: AgMfy; blocks: AgHourlyBlock[]; district: string }) {
  const { t } = useI18n();
  const cps = data.checkpoints;
  const last = blocks[0];
  return <Stack spacing={2}>
    {last && <Kpis items={[
      [`${dmy(last.day)} — МФЙ`, String(last.mahallas)],
      ["Кечаги якун %", pct(last.total.yesterday), pctBg(last.total.yesterday)],
      ["Кунлик қамров %", pct(last.total.day), pctBg(last.total.day)],
      [`МФЙ ҳудудидан ташқари вақт\n(${last.workday})`, hm(last.total.outside_s)],
      ["МФЙ ҳудудида бўлган вақт", hm(last.total.inside_s)],
    ]} />}
    <Typography variant="body2" sx={{ fontWeight: 700, whiteSpace: "pre-line" }}>
      {`${district}: кун давомида соатма-соат эришилган қамров даражаси, %\n`}
      <Typography component="span" variant="caption" color="text.secondary">
        (МФЙ га шу хафтада олдин чиқилган бўлса — олдинги кун якунидан давом этади; GPS вақти бўйича) · Қизил бўш катак — олдинги соатга нисбатан қамров ўзгармаган</Typography>
    </Typography>
    {!blocks.length && <Typography color="text.secondary">{t("ag_empty")}</Typography>}
    {blocks.map((b) => <Box key={b.day} sx={{ overflowX: "auto" }} data-day={b.day}>
      <Box component="table" sx={tableSx}>
        <thead>
          <tr><Th rs={3} w={36}>Т/р</Th><Th rs={3} w={170}>Бириктирилган техника</Th><Th rs={3} w={170}>МФЙ</Th>
            <Th rs={3} w={80}>МФЙ га биринчи кирган вақт</Th><Th rs={3} w={70}>Кечаги якун %</Th>
            <Th cs={cps.length}>{`${dmy(b.day)} (${b.wd})`}</Th><Th rs={3} w={90}>Кунлик қамров %</Th>
            <Th rs={3} w={110}>{`МФЙ ҳудудидан ташқари вақт\n(${b.workday})`}</Th><Th rs={3} w={90}>МФЙ ҳудудида бўлган вақт</Th></tr>
          <tr><Th cs={cps.length} sx={{ fontWeight: 400 }}>{`ҳисоб: ${b.computed_at ? new Date(b.computed_at + "Z").toLocaleString("ru-RU",
            { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", "") : "—"}`}
            {!b.final && " · ЯКУНЛАНМАГАН"}</Th></tr>
          <tr>{cps.map((c) => <Th key={c} w={52}>{c}</Th>)}</tr>
        </thead>
        <tbody>
          {b.rows.map((r, i) => <tr key={i}>
            {r.vehicle && <><Td rs={r.vehicle.span}>{r.vehicle.n}</Td>
              <Td rs={r.vehicle.span} left sx={{ color: r.vehicle.linked ? undefined : "#C00000" }}>
                {r.vehicle.plate}{r.vehicle.linked ? "" : "  (SmartGPS'да йўқ)"}</Td></>}
            {r.mahalla && <Td rs={r.mahalla.span} left>{r.mahalla.name}</Td>}
            <Td>{r.first_in ?? ""}</Td>
            {r.mahalla && <><PctTd rs={r.mahalla.span} c={r.mahalla.yesterday} />
              {r.mahalla.cps.map((c, q) => <PctTd key={q} rs={r.mahalla!.span} c={c} />)}
              <PctTd rs={r.mahalla.span} c={r.mahalla.day} /></>}
            {r.vehicle && <Td rs={r.vehicle.span}>{hm(r.vehicle.outside_s)}</Td>}
            <Td>{hm(r.inside_s)}</Td>
          </tr>)}
          {!b.rows.length && <tr><Td /><Td /><Td left>Бу кун учун ТЕХ СВОДКА да МФЙ йўқ</Td><Td cs={cps.length + 5} /></tr>}
          <tr><Td cs={3} left bold bg={TOT}>Жами (туман)</Td><Td bg={TOT} /><PctTd bold bg={TOT} c={b.total.yesterday} />
            {b.total.cps.map((v, q) => <PctTd key={q} bold bg={TOT} c={v} />)}<PctTd bold bg={TOT} c={b.total.day} />
            <Td bold bg={TOT}>{hm(b.total.outside_s)}</Td><Td bold bg={TOT}>{hm(b.total.inside_s)}</Td></tr>
        </tbody>
      </Box>
    </Box>)}
  </Stack>;
}

function Week({ w, vmax }: { w: AgWeek; vmax: number }) {
  const sticky = (left: number, z = 1) => ({ position: "sticky", left, zIndex: z }) as const;
  return <Stack spacing={2}>
    <Kpis items={[
      ["Жами тайоқча", w.total.jami.toLocaleString("ru-RU")],
      ["Ўтилган", w.total.cov.toLocaleString("ru-RU")],
      ["Ўтилмаган", w.total.unc.toLocaleString("ru-RU")],
      [`${vmax} км/с дан баланд ўтилган таёқчалар сони`, w.total.fast.toLocaleString("ru-RU")],
      ["Қамров даражаси %", pct(w.total.pct), pctBg(w.total.pct)],
    ]} />
    <Typography variant="body2" sx={{ fontWeight: 700 }}>Иш якунларига бир хафталик эришилган қамров даражаси ҳақида МАЪЛУМОТ
      <Typography component="span" variant="caption" color="text.secondary" sx={{ display: "block", fontWeight: 400 }}>
        Қизил бўш катак — шу куни техника чиққан, лекин қамров ўзгармаган; оддий бўш — техника чиқмаган</Typography></Typography>
    <Box sx={{ overflow: "auto", maxHeight: "75vh" }}>
      <Box component="table" sx={tableSx}>
        <thead>
          <tr><Th rs={3} w={36} sx={sticky(0, 3)}>Т/р</Th><Th rs={3} w={190} sx={sticky(36, 3)}>Қамраб олинган МФЙ лар</Th>
            <Th rs={3} w={70}>Жами тайоқча</Th><Th rs={3} w={70}>Ўтилган</Th><Th rs={3} w={75}>Ўтилмаган</Th>
            <Th rs={3} w={105}>{`${vmax} км/с дан баланд ўтилган таёқчалар сони`}</Th>
            <Th w={80}>{`${dmy(w.from).slice(0, 5)}-${dmy(w.to)}`}</Th>
            <Th cs={7}>Шу кунга кўра эришилган қамров даражаси, %</Th>
            <Th rs={3} w={200}>{`${vmax} км/с дан баланд ўтилган тайоқчалар №`}</Th><Th rs={3} w={320}>Қамраб олинмаган тайоқчалар №</Th></tr>
          <tr><Th rs={2}>{"Қамров даражаси\n%"}</Th>{w.days.map((d) => <Th key={d.date} w={50}>{d.wd}</Th>)}</tr>
          <tr>{w.days.map((d) => <Th key={d.date}>{dmy(d.date).slice(0, 5)}</Th>)}</tr>
        </thead>
        <tbody>
          {w.rows.map((r) => <tr key={r.n} data-mfy={r.name}>
            <Td sx={{ ...sticky(0), bgcolor: "background.paper" }}>{r.n}</Td>
            <Td left sx={{ ...sticky(36), bgcolor: "background.paper" }}>{r.name}</Td>
            <Td>{r.jami}</Td><Td>{r.cov}</Td><Td>{r.unc}</Td><Td>{r.fast}</Td><PctTd c={r.pct} />
            {r.days.map((c, j) => <PctTd key={j} c={c} />)}
            <Td left sx={{ verticalAlign: "top", fontSize: 11.5 }}>{r.fast_ids ?? ""}</Td>
            <Td left sx={{ verticalAlign: "top", fontSize: 11.5, maxWidth: 420 }}>{r.unc_ids ?? ""}</Td>
          </tr>)}
          <tr><Td bg={TOT} sx={sticky(0)} /><Td left bold bg={TOT} sx={sticky(36)}>Жами</Td>
            <Td bold bg={TOT}>{w.total.jami}</Td><Td bold bg={TOT}>{w.total.cov}</Td><Td bold bg={TOT}>{w.total.unc}</Td>
            <Td bold bg={TOT}>{w.total.fast}</Td><PctTd bold bg={TOT} c={w.total.pct} />{w.total.days.map((v, j) => <PctTd key={j} bold bg={TOT} c={v} />)}
            <Td bg={TOT} /><Td bg={TOT} /></tr>
        </tbody>
      </Box>
    </Box>
  </Stack>;
}
