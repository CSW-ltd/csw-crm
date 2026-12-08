/** S6a: MFY qamrovi — Windows agenti Excel'idagi varaqlar brauzerda: «Соатлик» va haftalik varaqlar tab ko'rinishida.
 * Ustunlar va ularning tartibi Excel'dagidek (sarlavhalar kirill — Excel'dagidek); ko'rinish — yagona jadval dizayni (components/XTable):
 * Excel fon ranglari yo'q, % — rangli raqam + chiziq, «o'zgarmagan» — qizil «—». «Соатлик»da bir vaqtda bitta kun — kunlar lentasi + ‹ ›.
 * Ma'lumot serverda Excel bilan bitta manbadan (coverage_view.hourly_table / weeks_data). KPI — faqat shu varaq / kunning «Жами» qatoridan. */
import { useEffect, useState } from "react";
import { Alert, Box, Button, CircularProgress, IconButton, MenuItem, Paper, Stack, Tab, Tabs, TextField, Typography } from "@mui/material";
import { alpha } from "@mui/material/styles";
import DownloadIcon from "@mui/icons-material/Download";
import PrevIcon from "@mui/icons-material/ChevronLeft";
import NextIcon from "@mui/icons-material/ChevronRight";
import { gpsApi, topicsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { PCT_COLOR, Pct, XTable, XTd, XTh } from "@/components/XTable";
import type { AgCell, AgHourlyBlock, AgMfy, AgWeek } from "@/types";

const SAME = "Олдинги соатга нисбатан қамров ўзгармаган";
const SAME_W = "Шу куни техника чиққан, лекин қамров ўзгармаган";
const hm = (s: number | null | undefined) => {
  if (s == null) return "";
  const m = Math.round(s / 60);
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
};
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
const thisMonth = () => new Date(Date.now() + 5 * 3600_000).toISOString().slice(0, 7);
const cellPct = (c: AgCell, title: string) => c == null ? null : "same" in c ? <Pct v={null} same sameTitle={title} /> : <Pct v={c.v} />;
const n0 = (v: number) => v.toLocaleString("ru-RU");

/** KPI kartalari — faqat jadvaldagi «Жами» qatori qiymatlari; % — rangli raqam (fon bo'yalmaydi). */
function Kpis({ items }: { items: [string, string, number?][] }) {
  return <Box sx={{ display: "grid", gap: 1, gridTemplateColumns: { xs: "repeat(2, minmax(0,1fr))", md: `repeat(${Math.min(items.length, 6)}, minmax(0,1fr))` } }}>
    {items.map(([label, value, p]) => <Paper key={label} variant="outlined" sx={{ p: 1.25 }} data-agkpi={label}>
      <Typography variant="caption" color="text.secondary" sx={{ display: "block", lineHeight: 1.3, whiteSpace: "pre-line" }}>{label}</Typography>
      <Typography sx={{ fontFamily: "ui-monospace, monospace", fontSize: 22, fontWeight: 700, color: p != null ? PCT_COLOR(p) : undefined }}>{value || "—"}</Typography>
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
          {data.sheet === "hourly" && data.hourly ? <Hourly key={`${district}-${month}`} data={data} blocks={data.hourly} district={dName} />
            : data.week ? <Week w={data.week} vmax={data.vmax} /> : null}
        </Box>
      </>}
    </Stack>
  );
}

/** Kunlar lentasi: har chipda sana, hafta kuni va o'sha kunning «Кунлик қамров %»; ‹ › — oldingi / keyingi kun. */
function DayStrip({ blocks, sel, onSel }: { blocks: AgHourlyBlock[]; sel: number; onSel: (i: number) => void }) {
  // blocks — eng yangisi birinchi; lentada chapdan o'ngga vaqt bo'yicha
  const order = blocks.map((_, i) => i).reverse();
  const pos = order.indexOf(sel);
  return <Stack direction="row" alignItems="center" spacing={0.5} id="ag-days">
    <IconButton size="small" disabled={pos <= 0} onClick={() => onSel(order[pos - 1])} aria-label="prev" id="ag-day-prev"><PrevIcon /></IconButton>
    <Box sx={{ display: "flex", gap: 0.75, overflowX: "auto", py: 0.5, flex: 1 }}>
      {order.map((i) => {
        const b = blocks[i], on = i === sel, p = b.total.day;
        return <Box key={b.day} component="button" type="button" onClick={() => onSel(i)} data-day={b.day}
          sx={(th) => ({ flex: "0 0 auto", cursor: "pointer", font: "inherit", border: 1, borderRadius: 1.5, px: 1.25, py: 0.5, textAlign: "left",
            borderColor: on ? "primary.main" : "divider", bgcolor: on ? alpha(th.palette.primary.main, 0.12) : "transparent", color: "text.primary",
            "&:hover": { borderColor: "primary.main" } })}>
          <Box sx={{ fontSize: 12.5, fontWeight: 700, whiteSpace: "nowrap" }}>{dmy(b.day).slice(0, 5)} <Box component="span" sx={{ color: "text.secondary", fontWeight: 400 }}>{b.wd}</Box></Box>
          <Box sx={{ fontSize: 12, fontWeight: 700, color: p == null ? "text.disabled" : PCT_COLOR(p) }}>{p == null ? "—" : `${Math.round(p * 100)}%`}
            {!b.final && <Box component="span" sx={{ color: "text.secondary", fontWeight: 400 }}> ·</Box>}</Box>
        </Box>;
      })}
    </Box>
    <IconButton size="small" disabled={pos >= order.length - 1} onClick={() => onSel(order[pos + 1])} aria-label="next" id="ag-day-next"><NextIcon /></IconButton>
  </Stack>;
}

function Hourly({ data, blocks, district }: { data: AgMfy; blocks: AgHourlyBlock[]; district: string }) {
  const { t } = useI18n();
  const [sel, setSel] = useState(0);
  const cps = data.checkpoints;
  if (!blocks.length) return <Typography color="text.secondary" sx={{ py: 2 }}>{t("ag_empty")}</Typography>;
  const b = blocks[Math.min(sel, blocks.length - 1)];
  const calc = b.computed_at ? new Date(b.computed_at + "Z").toLocaleString("ru-RU",
    { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", "") : "—";
  return <Stack spacing={1.5}>
    <DayStrip blocks={blocks} sel={sel} onSel={setSel} />
    <Kpis items={[
      ["МФЙ", String(b.mahallas)],
      ["Кечаги якун %", b.total.yesterday == null ? "" : `${Math.round(b.total.yesterday * 100)}%`, b.total.yesterday ?? undefined],
      ["Кунлик қамров %", b.total.day == null ? "" : `${Math.round(b.total.day * 100)}%`, b.total.day ?? undefined],
      [`МФЙ ҳудудидан ташқари вақт\n(${b.workday})`, hm(b.total.outside_s)],
      ["МФЙ ҳудудида бўлган вақт", hm(b.total.inside_s)],
    ]} />
    <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 700 }}>{`${district}: ${dmy(b.day)} (${b.wd})`}</Typography>
      <Typography variant="caption" color="text.secondary">{`ҳисоб: ${calc}${b.final ? "" : " · ЯКУНЛАНМАГАН"}`}</Typography>
      <Typography variant="caption" color="text.secondary">· МФЙ га шу ҳафтада олдин чиқилган бўлса — олдинги кун якунидан давом этади; GPS вақти бўйича
        · <Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>—</Box> олдинги соатга нисбатан қамров ўзгармаган</Typography>
    </Stack>
    <XTable id="ag-hourly" minWidth={1000}>
      <thead>
        <tr><XTh rs={2} w={36}>Т/р</XTh><XTh rs={2} w={160}>Бириктирилган техника</XTh><XTh rs={2} w={170}>МФЙ</XTh>
          <XTh rs={2} num w={80}>{"МФЙ га биринчи\nкирган вақт"}</XTh><XTh rs={2} num w={70}>{"Кечаги\nякун %"}</XTh>
          <XTh cs={cps.length}>Назорат соатлари</XTh><XTh rs={2} num w={80}>{"Кунлик\nқамров %"}</XTh>
          <XTh rs={2} num w={100}>{`МФЙ ҳудудидан\nташқари вақт\n(${b.workday})`}</XTh><XTh rs={2} num w={90}>{"МФЙ ҳудудида\nбўлган вақт"}</XTh></tr>
        <tr>{cps.map((c) => <XTh key={c} num w={52}>{c}</XTh>)}</tr>
      </thead>
      <tbody>
        {b.rows.map((r, i) => <tr key={i}>
          {r.vehicle && <><XTd rs={r.vehicle.span} num>{r.vehicle.n}</XTd>
            <XTd rs={r.vehicle.span} sx={{ color: r.vehicle.linked ? undefined : "error.main", whiteSpace: "nowrap" }}
              title={r.vehicle.linked ? undefined : "SmartGPS'да йўқ"}>{r.vehicle.plate}{r.vehicle.linked ? "" : " ⚠"}</XTd></>}
          {r.mahalla && <XTd rs={r.mahalla.span}>{r.mahalla.name}</XTd>}
          <XTd num>{r.first_in ?? ""}</XTd>
          {r.mahalla && <><XTd rs={r.mahalla.span} num><Pct v={r.mahalla.yesterday} /></XTd>
            {r.mahalla.cps.map((c, q) => <XTd key={q} rs={r.mahalla!.span} num>{cellPct(c, SAME)}</XTd>)}
            <XTd rs={r.mahalla.span} num><Pct v={r.mahalla.day} /></XTd></>}
          {r.vehicle && <XTd rs={r.vehicle.span} num>{hm(r.vehicle.outside_s)}</XTd>}
          <XTd num>{hm(r.inside_s)}</XTd>
        </tr>)}
        {!b.rows.length && <tr><XTd cs={cps.length + 8} sx={{ color: "text.secondary", textAlign: "center", py: 2 }}>Бу кун учун ТЕХ СВОДКА да МФЙ йўқ</XTd></tr>}
        <tr className="xt-total"><XTd cs={4}>Жами (туман)</XTd><XTd num><Pct v={b.total.yesterday} /></XTd>
          {b.total.cps.map((v, q) => <XTd key={q} num><Pct v={v} /></XTd>)}<XTd num><Pct v={b.total.day} /></XTd>
          <XTd num>{hm(b.total.outside_s)}</XTd><XTd num>{hm(b.total.inside_s)}</XTd></tr>
      </tbody>
    </XTable>
  </Stack>;
}

function Week({ w, vmax }: { w: AgWeek; vmax: number }) {
  const sticky = (left: number) => ({ position: "sticky", left, zIndex: 1, bgcolor: "background.paper" }) as const;
  return <Stack spacing={1.5}>
    <Kpis items={[
      ["Жами тайоқча", n0(w.total.jami)],
      ["Ўтилган", n0(w.total.cov)],
      ["Ўтилмаган", n0(w.total.unc)],
      [`${vmax} км/с дан баланд ўтилган таёқчалар сони`, n0(w.total.fast)],
      ["Қамров даражаси %", w.total.pct == null ? "" : `${Math.round(w.total.pct * 100)}%`, w.total.pct ?? undefined],
    ]} />
    <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 700 }}>Иш якунларига бир хафталик эришилган қамров даражаси</Typography>
      <Typography variant="caption" color="text.secondary"><Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>—</Box> шу куни техника
        чиққан, лекин қамров ўзгармаган; бўш — техника чиқмаган</Typography>
    </Stack>
    <XTable id="ag-week" maxHeight="75vh" minWidth={1300}>
      <thead>
        <tr><XTh rs={2} w={36} sx={sticky(0)}>Т/р</XTh><XTh rs={2} w={190} sx={sticky(36)}>Қамраб олинган МФЙ лар</XTh>
          <XTh rs={2} num w={70}>{"Жами\nтайоқча"}</XTh><XTh rs={2} num w={70}>Ўтилган</XTh><XTh rs={2} num w={75}>Ўтилмаган</XTh>
          <XTh rs={2} num w={105}>{`${vmax} км/с дан\nбаланд ўтилган`}</XTh>
          <XTh rs={2} num w={80}>{`Қамров\n${dmy(w.from).slice(0, 5)}–${dmy(w.to).slice(0, 5)}`}</XTh>
          <XTh cs={7}>Шу кунга кўра эришилган қамров даражаси, %</XTh>
          <XTh rs={2} w={200}>{`${vmax} км/с дан баланд\nўтилган тайоқчалар №`}</XTh><XTh rs={2} w={320}>Қамраб олинмаган тайоқчалар №</XTh></tr>
        <tr>{w.days.map((d) => <XTh key={d.date} num w={56}>{`${d.wd}\n${dmy(d.date).slice(0, 5)}`}</XTh>)}</tr>
      </thead>
      <tbody>
        {w.rows.map((r) => <tr key={r.n} data-mfy={r.name}>
          <XTd num sx={sticky(0)}>{r.n}</XTd><XTd sx={sticky(36)}>{r.name}</XTd>
          <XTd num>{r.jami}</XTd><XTd num>{r.cov}</XTd><XTd num>{r.unc}</XTd><XTd num>{r.fast}</XTd>
          <XTd num><Pct v={r.pct} /></XTd>
          {r.days.map((c, j) => <XTd key={j} num>{cellPct(c, SAME_W)}</XTd>)}
          <XTd sx={{ fontSize: 12, color: "text.secondary", verticalAlign: "top" }}>{r.fast_ids ?? ""}</XTd>
          <XTd sx={{ fontSize: 12, color: "text.secondary", verticalAlign: "top", maxWidth: 420 }}>{r.unc_ids ?? ""}</XTd>
        </tr>)}
        <tr className="xt-total"><XTd sx={sticky(0)} /><XTd sx={sticky(36)}>Жами</XTd>
          <XTd num>{w.total.jami}</XTd><XTd num>{w.total.cov}</XTd><XTd num>{w.total.unc}</XTd><XTd num>{w.total.fast}</XTd>
          <XTd num><Pct v={w.total.pct} /></XTd>{w.total.days.map((v, j) => <XTd key={j} num><Pct v={v} /></XTd>)}
          <XTd /><XTd /></tr>
      </tbody>
    </XTable>
  </Stack>;
}
