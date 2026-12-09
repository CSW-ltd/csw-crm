/** S6a: MFY qamrovi — Windows agenti Excel'idagi varaqlar brauzerda: «Соатлик» va haftalik varaqlar tab ko'rinishida.
 * Ustunlar va ularning tartibi Excel'dagidek (sarlavhalar kirill — Excel'dagidek); ko'rinish — yagona jadval dizayni (components/XTable):
 * Excel fon ranglari yo'q, % — rangli raqam + chiziq, «o'zgarmagan» — qizil «—». «Соатлик»da bir vaqtda bitta kun — kunlar lentasi + ‹ ›.
 * Ma'lumot serverda Excel bilan bitta manbadan (coverage_view.hourly_table / weeks_data). Qamrov KPI kartalari — faqat foydalanuvchi tanlagani (users.prefs, StatsTab CovKpis); mahalla nomi bosilsa KPI shu mahallaga o'tadi. */
import { useEffect, useState } from "react";
import { Alert, Box, Button, CircularProgress, IconButton, Stack, Tab, Tabs, Typography } from "@mui/material";
import { alpha, type Theme } from "@mui/material/styles";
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

/** Tuman va oy — Statistika tepasidagi yagona filtrdan (S6-filtr): months — bitta oy yoki yil tanlanganda yilning oylari (tab). */
/** sel / onPick — mahalla tanlash (nomini bosish): Statistika tepasidagi KPI kartalari shu mahallaga o'tadi; qayta bosish — tuman jamisi. */
type Pick = { sel?: number | null; onPick?: (id: number, name: string) => void };

/** book — GPS «kitob» (W2) endpoint'i (GPS xodimi ham); sheet0 — boshlang'ich varaq (hafta dushanbasi ISO yoki «hourly»). */
export function AgentMfy({ district, districtName, months, sel, onPick, book, sheet0 = "hourly" }: { district: number | null; districtName: string; months: string[];
  book?: boolean; sheet0?: string } & Pick) {
  const { t, tErr } = useI18n();
  const last = months[months.length - 1] ?? thisMonth();
  const [month, setMonth] = useState(last);
  const [sheet, setSheet] = useState(sheet0);
  const [data, setData] = useState<AgMfy | null>(null);
  const [loading, setLoading] = useState(false);
  const monthsKey = months.join(",");
  useEffect(() => { setMonth(last); setSheet(sheet0); }, [monthsKey, sheet0]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { setSheet(sheet0); }, [district]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (district == null) { setData(null); return; }
    setLoading(true);
    (book ? gpsApi.bookAgentMfy(district, { month, sheet }) : topicsApi.agentMfy({ district_id: district, month, sheet }))
      .then((r) => { setData(r); if (r.sheet !== sheet) setSheet(r.sheet); })
      .catch((e) => {
        // tanlangan haftada hali varaq yo'q (qamrov hisoblanmagan) — xato emas: «Соатлик»ka o'tiladi, mavjud haftalar tab'da
        if (["not_found", "sheet_not_found"].includes(errorCode(e) ?? "") && sheet !== "hourly") { setSheet("hourly"); return; }
        toast(tErr(errorCode(e), errorMessage(e)), "error");
      })
      .finally(() => setLoading(false));
  }, [district, month, sheet, tErr]);
  const download = () => data && gpsApi.coverageExport(data.day, data.district_id).catch((e) => toast(tErr(errorCode(e), errorMessage(e)), "error"));
  const names = t("st3_months").split(",");
  const tabSx = { borderBottom: 1, borderColor: "divider", minHeight: 36, "& .MuiTab-root": { minHeight: 36, textTransform: "none", fontSize: 13 } };

  if (district == null) return <Alert severity="info" id="ag-mfy">{t("ag_pick_district")}</Alert>;
  return (
    <Stack spacing={1.5} id="ag-mfy">
      {months.length > 1 && <Tabs value={month} onChange={(_, v: string) => { setMonth(v); setSheet("hourly"); }} variant="scrollable"
        scrollButtons="auto" id="ag-months" sx={{ ...tabSx, "& .MuiTab-root": { ...tabSx["& .MuiTab-root"], fontWeight: 700 } }}>
        {months.map((m) => <Tab key={m} value={m} label={names[Number(m.slice(5)) - 1]} data-month={m} />)}
      </Tabs>}
      {!data ? <CircularProgress size={24} /> : <>
        <Stack direction="row" alignItems="center" spacing={1}>
          <Tabs value={data.sheets.some((s) => s.key === sheet) ? sheet : false} onChange={(_, v: string) => setSheet(v)} variant="scrollable"
            scrollButtons="auto" id="ag-sheets" sx={{ ...tabSx, flex: 1, "& .MuiTab-root": { ...tabSx["& .MuiTab-root"], fontFamily: "ui-monospace, monospace" } }}>
            {data.sheets.map((s) => <Tab key={s.key} value={s.key} label={s.label} data-sheet={s.key} />)}
          </Tabs>
          {loading && <CircularProgress size={18} />}
          <Button variant="outlined" size="small" startIcon={<DownloadIcon />} onClick={download} id="ag-xlsx">{t("ag_download")}</Button>
        </Stack>
        <Box sx={{ opacity: loading ? 0.55 : 1, transition: "opacity .2s" }}>
          {data.sheet === "hourly" && data.hourly ? <Hourly key={`${district}-${month}`} data={data} blocks={data.hourly} district={districtName} sel={sel} onPick={onPick} />
            : data.week ? <Week w={data.week} vmax={data.vmax} sel={sel} onPick={onPick} /> : null}
        </Box>
      </>}
    </Stack>
  );
}

/** Mahalla nomi: bosiladigan (onPick bo'lsa), tanlangani — qalin va fon bilan (selSx — katak foni). */
function MahName({ id, name, sel, onPick }: { id: number; name: string } & Pick) {
  if (!onPick) return <>{name}</>;
  return <Box component="button" type="button" onClick={() => onPick(id, name)} data-mahalla={id}
    sx={{ all: "unset", cursor: "pointer", color: "primary.main", fontWeight: sel === id ? 800 : 600, "&:hover": { textDecoration: "underline" } }}>{name}</Box>;
}
// fon — gradient (sticky ustunda ostidagi qatorlar ko'rinmasligi uchun bgcolor o'zgarmaydi)
const selSx = (on: boolean) => on ? { backgroundImage: (th: Theme) => `linear-gradient(${alpha(th.palette.primary.main, 0.16)}, ${alpha(th.palette.primary.main, 0.16)})` } : {};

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

function Hourly({ data, blocks, district, sel: pick, onPick }: { data: AgMfy; blocks: AgHourlyBlock[]; district: string } & Pick) {
  const { t } = useI18n();
  const [sel, setSel] = useState(0);
  const cps = data.checkpoints;
  if (!blocks.length) return <Typography color="text.secondary" sx={{ py: 2 }}>{t("ag_empty")}</Typography>;
  const b = blocks[Math.min(sel, blocks.length - 1)];
  const calc = b.computed_at ? new Date(b.computed_at + "Z").toLocaleString("ru-RU",
    { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", "") : "—";
  return <Stack spacing={1.5}>
    <DayStrip blocks={blocks} sel={sel} onSel={setSel} />
    <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 700 }}>{`${district}: ${dmy(b.day)} (${b.wd})`}</Typography>
      <Typography variant="caption" color="text.secondary">{`ҳисоб: ${calc}${b.final ? "" : " · ЯКУНЛАНМАГАН"}`}</Typography>
      <Typography variant="caption" color="text.secondary">· МФЙ га шу ҳафтада олдин чиқилган бўлса — олдинги кун якунидан давом этади; GPS вақти бўйича
        · <Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>—</Box> олдинги соатга нисбатан қамров ўзгармаган</Typography>
    </Stack>
    <XTable id="ag-hourly" big>
      <thead>
        <tr><XTh rs={2} w={36}>Т/р</XTh><XTh rs={2} w={105}>{"Бириктирилган\nтехника"}</XTh><XTh rs={2} w={170}>МФЙ</XTh>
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
          {r.mahalla && <XTd rs={r.mahalla.span} sx={selSx(pick === r.mahalla.id)}><MahName id={r.mahalla.id} name={r.mahalla.name} sel={pick} onPick={onPick} /></XTd>}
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

/** Yig'iladigan ro'yxat ustuni sarlavhasi: yig'iq — tor, matn vertikal (pastdan yuqoriga) va ▸; ochiq — hozirgi kenglik va ◂. */
function ListTh({ open, onClick, w, id, children }: { open: boolean; onClick: () => void; w: number; id: string; children: string }) {
  return <XTh rs={2} w={open ? w : 34} onClick={onClick}
    sx={{ cursor: "pointer", userSelect: "none", "&:hover": { color: "primary.main" }, ...(open ? {} : { width: 34, maxWidth: 34, px: 0.5, verticalAlign: "bottom" }) }}>
    <Box id={id} data-open={open ? 1 : 0} title={open ? "Йиғиш" : "Ёйиш"}
      sx={open ? { display: "flex", alignItems: "center", gap: 0.5 } : { writingMode: "vertical-rl", transform: "rotate(180deg)", whiteSpace: "nowrap",
        mx: "auto", py: 0.5, display: "flex", alignItems: "center", gap: 0.5 }}>
      <Box component="span" sx={{ fontSize: 13, color: "primary.main" }}>{open ? "◂" : "▸"}</Box>
      <span>{open ? children : children.replace(/\n/g, " ")}</span>
    </Box>
  </XTh>;
}

/** Yig'iq ustunning birlashgan katagi (barcha qatorlar): och fon, vertikal «▸ ёйиш»; bosilsa ochiladi. */
function Folded({ rs, onClick }: { rs: number; onClick: () => void }) {
  return <XTd rs={rs} sx={{ p: 0, width: 34, maxWidth: 34, bgcolor: (th: Theme) => `${th.palette.action.hover} !important`, verticalAlign: "top" }}>
    <Box component="button" type="button" onClick={onClick} className="ag-folded"
      sx={{ all: "unset", cursor: "pointer", display: "flex", justifyContent: "center", width: "100%", height: "100%", minHeight: 80, pt: 1.5,
        color: "text.secondary", "&:hover": { color: "primary.main" } }}>
      <Box sx={{ writingMode: "vertical-rl", whiteSpace: "nowrap", fontSize: 12, fontWeight: 700, letterSpacing: ".05em" }}>▸ ёйиш</Box>
    </Box>
  </XTd>;
}

function Week({ w, vmax, sel, onPick }: { w: AgWeek; vmax: number } & Pick) {
  // Ro'yxat ustunlari (tayoqcha raqamlari) — doim yig'iq ochiladi: tor, vertikal sarlavha; sarlavha bosilsa ochiladi / yig'iladi
  const [open, setOpen] = useState({ fast: false, unc: false });
  const flip = (k: "fast" | "unc") => () => setOpen((o) => ({ ...o, [k]: !o[k] }));
  const span = w.rows.length + 1;  // yig'iq ustun — barcha qatorlar va «Жами» bitta katakda
  const sticky = (left: number) => ({ position: "sticky", left, zIndex: 1, bgcolor: "background.paper" }) as const;
  return <Stack spacing={1.5}>
    <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 700 }}>Иш якунларига бир хафталик эришилган қамров даражаси</Typography>
      <Typography variant="caption" color="text.secondary"><Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>—</Box> шу куни техника
        чиққан, лекин қамров ўзгармаган; бўш — техника чиқмаган</Typography>
    </Stack>
    <XTable id="ag-week" maxHeight="75vh" big>
      <thead>
        <tr><XTh rs={2} w={36} sx={sticky(0)}>Т/р</XTh><XTh rs={2} w={190} sx={sticky(36)}>Қамраб олинган МФЙ лар</XTh>
          <XTh rs={2} num w={70}>{"Жами\nтайоқча"}</XTh><XTh rs={2} num w={70}>Ўтилган</XTh><XTh rs={2} num w={75}>Ўтилмаган</XTh>
          <XTh rs={2} num w={105}>{`${vmax} км/с дан\nбаланд ўтилган`}</XTh>
          <XTh rs={2} num w={80}>{`Қамров\n${dmy(w.from).slice(0, 5)}–${dmy(w.to).slice(0, 5)}`}</XTh>
          <XTh cs={7}>Шу кунга кўра эришилган қамров даражаси, %</XTh>
          <ListTh open={open.fast} onClick={flip("fast")} w={200} id="ag-col-fast">{`${vmax} км/с дан баланд\nўтилган тайоқчалар №`}</ListTh>
          <ListTh open={open.unc} onClick={flip("unc")} w={320} id="ag-col-unc">Қамраб олинмаган тайоқчалар №</ListTh></tr>
        <tr>{w.days.map((d) => <XTh key={d.date} num w={56}>{`${d.wd}\n${dmy(d.date).slice(0, 5)}`}</XTh>)}</tr>
      </thead>
      <tbody>
        {w.rows.map((r, i) => <tr key={r.n} data-mfy={r.name}>
          <XTd num sx={sticky(0)}>{r.n}</XTd><XTd sx={{ ...sticky(36), ...selSx(sel === r.id) }}><MahName id={r.id} name={r.name} sel={sel} onPick={onPick} /></XTd>
          <XTd num>{r.jami}</XTd><XTd num>{r.cov}</XTd><XTd num>{r.unc}</XTd><XTd num>{r.fast}</XTd>
          <XTd num><Pct v={r.pct} /></XTd>
          {r.days.map((c, j) => <XTd key={j} num>{cellPct(c, SAME_W)}</XTd>)}
          {open.fast ? <XTd sx={{ fontSize: 13, color: "text.secondary", verticalAlign: "top" }}>{r.fast_ids ?? ""}</XTd>
            : i === 0 && <Folded rs={span} onClick={flip("fast")} />}
          {open.unc ? <XTd sx={{ fontSize: 13, color: "text.secondary", verticalAlign: "top", maxWidth: 420 }}>{r.unc_ids ?? ""}</XTd>
            : i === 0 && <Folded rs={span} onClick={flip("unc")} />}
        </tr>)}
        <tr className="xt-total"><XTd sx={sticky(0)} /><XTd sx={sticky(36)}>Жами</XTd>
          <XTd num>{w.total.jami}</XTd><XTd num>{w.total.cov}</XTd><XTd num>{w.total.unc}</XTd><XTd num>{w.total.fast}</XTd>
          <XTd num><Pct v={w.total.pct} /></XTd>{w.total.days.map((v, j) => <XTd key={j} num><Pct v={v} /></XTd>)}
          {open.fast ? <XTd /> : !w.rows.length && <Folded rs={1} onClick={flip("fast")} />}
          {open.unc ? <XTd /> : !w.rows.length && <Folded rs={1} onClick={flip("unc")} />}</tr>
      </tbody>
    </XTable>
  </Stack>;
}
