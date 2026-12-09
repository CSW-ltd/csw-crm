/** K1: tuman kitobi › MFY qamrovi › Haftalik — oyning barcha haftalari bitta jadvalda (mahalla × hafta).
 * Har hafta — agent haftalik varag'i ustunlari (Ўтилган / Ўтилмаган / Тез / Қамров; coverage_view.weeks_data, Excel bilan bitta manba);
 * «Ой якуни» — mahallaning oxirgi hisoblangan haftasi; hisoblanmagan hafta — belgi. Tayoqcha raqamlari — jadval ostida, hafta tanlanadi. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Box, Chip, CircularProgress, Collapse, Stack, Typography } from "@mui/material";
import { gpsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pct, XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { Hourly, MahName, selSx, type Pick } from "@/pages/admin/stats/AgentMfy";
import type { AgMfy, AgWeek } from "@/types";

const dm = (s: string) => s.slice(8, 10) + "." + s.slice(5, 7);
const iso = (d: Date) => d.toISOString().slice(0, 10);

/** Oyga tushadigan haftalar dushanbalari (eskidan yangiga). */
function monthMondays(month: string): string[] {
  const first = new Date(month + "-01T12:00:00Z");
  const d = new Date(first.getTime() - ((first.getUTCDay() + 6) % 7) * 86_400_000);
  const out: string[] = [];
  while (d.getUTCMonth() === first.getUTCMonth() || d < first) { out.push(iso(d)); d.setUTCDate(d.getUTCDate() + 7); }
  return out;
}

type MRow = { id: number; name: string; jami: number; w: Map<string, AgWeek["rows"][number]>; last: AgWeek["rows"][number] };

export function BookMfy({ district, month, sel, onPick }: { district: number; month: string } & Pick) {
  const { t, tErr } = useI18n();
  const [data, setData] = useState<AgMfy | null>(null);
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  useEffect(() => {
    let off = false;
    setData(null);
    gpsApi.bookAgentMfy(district, { month, sheet: "month" }).then((r) => { if (!off) setData(r); }).catch((e) => { if (!off) fail(e); });
    return () => { off = true; };
  }, [district, month, fail]);
  if (!data) return <CircularProgress size={24} />;
  const weeks = [...(data.weeks_all ?? [])].reverse();  // eskidan yangiga
  if (!weeks.length) return <Alert severity="info" id="book-mfy-missing">{t("bk_m_missing")}</Alert>;
  return <MfyMonth weeks={weeks} month={month} vmax={data.vmax} sel={sel} onPick={onPick} />;
}

function MfyMonth({ weeks, month, vmax, sel, onPick }: { weeks: AgWeek[]; month: string; vmax: number } & Pick) {
  const { t } = useI18n();
  const byKey = new Map(weeks.map((w) => [w.key, w]));
  const cols = monthMondays(month).map((k) => ({ key: k, w: byKey.get(k) ?? null }));
  const rows = useMemo(() => {
    const m = new Map<number, MRow>();
    weeks.forEach((w) => w.rows.forEach((r) => {
      const x = m.get(r.id) ?? { id: r.id, name: r.name, jami: r.jami, w: new Map(), last: r };
      x.w.set(w.key, r); x.last = r; x.jami = r.jami;
      m.set(r.id, x);
    }));
    return [...m.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [weeks]);
  const lastW = weeks[weeks.length - 1];
  const [idw, setIdw] = useState(lastW.key);
  const idWeek = byKey.get(idw) ?? lastW;
  const tj = rows.reduce((a, r) => a + r.jami, 0), tu = rows.reduce((a, r) => a + r.last.unc, 0);
  const red = (v: number, c = "error.main") => (v ? { color: c, fontWeight: 700 } : undefined);
  return <Stack spacing={1.5}>
    <Stack direction="row" spacing={1} alignItems="baseline" flexWrap="wrap" useFlexGap>
      <Typography sx={{ fontWeight: 700 }}>Иш якунларига ҳафталик эришилган қамров даражаси · {month.slice(5)}.{month.slice(0, 4)}</Typography>
      <Typography variant="caption" color="text.secondary">{t("bk_m_month_hint")}</Typography>
    </Stack>
    <XTable id="book-mfy-month" big maxHeight="70vh">
      <thead>
        <tr><XTh rs={2} w={40}>№</XTh><XTh rs={2} w={200}>Қамраб олинган МФЙ</XTh><XTh rs={2} num w={70}>{"Жами\nтайоқча"}</XTh>
          {cols.map((c) => <XTh key={c.key} cs={c.w ? 4 : 1}>{c.w ? c.w.label : `${dm(c.key)} · ${t("bk_m_notyet")}`}</XTh>)}
          <XTh rs={2} num w={80}>{"Ой\nякуни"}</XTh></tr>
        <tr>{cols.map((c) => c.w ? [<XTh key={c.key + "c"} num w={62}>Ўтилган</XTh>, <XTh key={c.key + "u"} num w={62}>{"Ўтил-\nмаган"}</XTh>,
          <XTh key={c.key + "f"} num w={56}>Тез</XTh>, <XTh key={c.key + "p"} num w={70}>Қамров</XTh>] : <XTh key={c.key} w={56}>—</XTh>)}</tr>
      </thead>
      <tbody>
        {rows.map((r, n) => <tr key={r.id} data-mfy={r.name}>
          <XTd num>{n + 1}</XTd>
          <XTd sx={selSx(sel === r.id)}>{sel === r.id && <Box component="span" sx={{ color: "primary.main", fontWeight: 800, mr: 0.5 }}>▸</Box>}
            <MahName id={r.id} name={r.name} sel={sel} onPick={onPick} /></XTd>
          <XTd num>{r.jami}</XTd>
          {cols.map((c) => { const x = c.w ? r.w.get(c.key) : null;
            if (!c.w) return <XTd key={c.key} />;
            if (!x) return [<XTd key={c.key + "c"} />, <XTd key={c.key + "u"} />, <XTd key={c.key + "f"} />, <XTd key={c.key + "p"} />];
            return [<XTd key={c.key + "c"} num>{x.cov}</XTd>, <XTd key={c.key + "u"} num sx={red(x.unc)}>{x.unc}</XTd>,
              <XTd key={c.key + "f"} num sx={red(x.fast, "#8e24aa")}>{x.fast}</XTd>, <XTd key={c.key + "p"} num><Pct v={x.pct} /></XTd>]; })}
          <XTd num><Pct v={r.last.pct} /></XTd>
        </tr>)}
        <tr className="xt-total"><XTd /><XTd>Жами</XTd><XTd num>{tj}</XTd>
          {cols.map((c) => c.w ? [<XTd key={c.key + "c"} num>{c.w.total.cov}</XTd>, <XTd key={c.key + "u"} num>{c.w.total.unc}</XTd>,
            <XTd key={c.key + "f"} num>{c.w.total.fast}</XTd>, <XTd key={c.key + "p"} num><Pct v={c.w.total.pct} /></XTd>] : <XTd key={c.key} />)}
          <XTd num><Pct v={tj ? (tj - tu) / tj : null} /></XTd></tr>
      </tbody>
    </XTable>
    <Stack direction="row" spacing={0.75} alignItems="center" useFlexGap flexWrap="wrap" id="book-mfy-idweek">
      <Typography variant="caption" color="text.secondary">{t("bk_m_ids_week")}</Typography>
      {weeks.map((w) => <Chip key={w.key} size="small" label={w.label} clickable onClick={() => setIdw(w.key)} data-week={w.key}
        color={idWeek.key === w.key ? "primary" : "default"} variant={idWeek.key === w.key ? "filled" : "outlined"} />)}
    </Stack>
    <IdList id="book-mfy-fast" title={`${vmax} км/с дан баланд ўтилган тайоқчалар №`} rows={idWeek.rows.filter((r) => r.fast_ids).map((r) => [r.id, r.name, r.fast_ids!])}
      sel={sel} onPick={onPick} />
    <IdList id="book-mfy-unc" title="Қамраб олинмаган тайоқчалар №" rows={idWeek.rows.filter((r) => r.unc_ids).map((r) => [r.id, r.name, r.unc_ids!])}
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
