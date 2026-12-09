/** MFY qamrovi — agentning «Соатлик» varag'i brauzerda (GPS kitobi «Соатлик» tabi, components/gps/BookMfy) va umumiy yordamchilar.
 * Ustunlar va ularning tartibi Excel'dagidek (sarlavhalar kirill — Excel'dagidek); ko'rinish — yagona jadval dizayni (components/XTable):
 * Excel fon ranglari yo'q, % — rangli raqam + chiziq, «o'zgarmagan» — qizil «—». «Соатлик»da bir vaqtda bitta kun — kunlar lentasi + ‹ ›.
 * Ma'lumot serverda Excel bilan bitta manbadan (coverage_view.hourly_table / weeks_data). Mahalla nomi bosilsa KPI shu mahallaga o'tadi. */
import { useState } from "react";
import { Box, IconButton, Stack, Typography } from "@mui/material";
import { alpha, type Theme } from "@mui/material/styles";
import PrevIcon from "@mui/icons-material/ChevronLeft";
import NextIcon from "@mui/icons-material/ChevronRight";
import { useI18n } from "@/i18n/I18nContext";
import { PCT_COLOR, Pct, XTable, XTd, XTh } from "@/components/XTable";
import type { AgCell, AgHourlyBlock, AgMfy } from "@/types";

const SAME = "Олдинги соатга нисбатан қамров ўзгармаган";
export const SAME_W = "Шу куни техника чиққан, лекин қамров ўзгармаган";
const hm = (s: number | null | undefined) => {
  if (s == null) return "";
  const m = Math.round(s / 60);
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
};
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");
export const cellPct = (c: AgCell, title: string) => c == null ? null : "same" in c ? <Pct v={null} same sameTitle={title} /> : <Pct v={c.v} />;

/** sel / onPick — mahalla tanlash (nomini bosish): kitob tepasidagi KPI kartalari shu mahallaga o'tadi; qayta bosish — tuman jamisi. */
export type Pick = { sel?: number | null; onPick?: (id: number, name: string) => void };

/** Mahalla nomi: bosiladigan (onPick bo'lsa), tanlangani — qalin va fon bilan (selSx — katak foni). */
export function MahName({ id, name, sel, onPick }: { id: number; name: string } & Pick) {
  if (!onPick) return <>{name}</>;
  return <Box component="button" type="button" onClick={() => onPick(id, name)} data-mahalla={id}
    sx={{ all: "unset", cursor: "pointer", color: "primary.main", fontWeight: sel === id ? 800 : 600, "&:hover": { textDecoration: "underline" } }}>{name}</Box>;
}
// fon — gradient (sticky ustunda ostidagi qatorlar ko'rinmasligi uchun bgcolor o'zgarmaydi)
export const selSx = (on: boolean) => on ? { backgroundImage: (th: Theme) => `linear-gradient(${alpha(th.palette.primary.main, 0.16)}, ${alpha(th.palette.primary.main, 0.16)})` } : {};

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

export function Hourly({ data, blocks, district, sel: pick, onPick }: { data: AgMfy; blocks: AgHourlyBlock[]; district: string } & Pick) {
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
