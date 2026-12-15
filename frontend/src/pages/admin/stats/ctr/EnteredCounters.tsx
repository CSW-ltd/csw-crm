/** ① Kiritilgan shartnomalar — jonli: kun / hafta / oy kartalari (har birida o'z sanasi), bosilsa Viloyat → Tuman → Xodim → shartnomalar. */
import { useCallback, useEffect, useRef, useState } from "react";
import { Box, Button, IconButton, Link, Paper, Stack, Typography } from "@mui/material";
import ChevronLeftIcon from "@mui/icons-material/ChevronLeft";
import ChevronRightIcon from "@mui/icons-material/ChevronRight";
import { Link as RouterLink } from "react-router-dom";
import { topicsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { Pager, usePageSize } from "@/components/Pager";
import { MonthPicker, todayIso } from "@/components/PeriodFilter";
import { SearchBox, SortLabel, sortQuery, sortRows, useSort } from "@/components/ListTools";
import { RegChip, RegistryDialog, RegistrySummary } from "./RegistryDialogs";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";
import { toast } from "@/lib/alerts";
import type { CtrCard, CtrEnteredDrill, CtrEnteredRow, CtrKind } from "@/types";
import { CTR_COLOR, Crumbs, Delta, STATUS_COLS, StatusChip, dm, dmy, n } from "./common";

const KINDS: CtrKind[] = ["day", "week", "month", "year"];
const addDays = (iso: string, d: number) => { const x = new Date(`${iso}T00:00:00Z`); x.setUTCDate(x.getUTCDate() + d); return x.toISOString().slice(0, 10); };
const monday = (iso: string) => { const x = new Date(`${iso}T00:00:00Z`); return addDays(iso, -((x.getUTCDay() + 6) % 7)); };
const UNIT_COLS: Record<string, (r: CtrEnteredRow) => string | number> = { name: (r) => r.name, n: (r) => r.n, sum: (r) => r.sum,
  registry: (r) => r.registry ?? r.reg_match, ...Object.fromEntries(STATUS_COLS.map((k) => [k, (r: CtrEnteredRow) => r[k]])) };
type Lvl = { r?: { id: number; name: string }; d?: { id: number; name: string }; s?: { id: number | null; name: string } };

function Spark({ c }: { c: CtrCard }) {
  const W = 300, H = 56, bw = W / c.bins.length, m = Math.max(1, ...c.bins);
  return <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={56} role="img">
    {c.bins.map((v, i) => <rect key={i} x={i * bw + 1} y={H - 2 - ((H - 6) * v) / m} width={Math.max(1, bw - 2)} height={((H - 6) * v) / m}
      fill={i === c.now_idx ? "#004d40" : CTR_COLOR} opacity={i === c.now_idx ? 1 : 0.75}><title>{`${c.labels[i]}: ${v}`}</title></rect>)}
  </svg>;
}

export function EnteredCounters({ district, live }: { district: number | ""; live: number }) {
  const { t, tErr } = useI18n();
  const fail = useCallback((e: unknown) => toast(tErr(errorCode(e), errorMessage(e)), "error"), [tErr]);
  const today = todayIso();
  const [day, setDay] = useState(today);
  const [week, setWeek] = useState(monday(today));
  const [month, setMonth] = useState(today.slice(0, 7));
  const [year, setYear] = useState(today.slice(0, 4));
  const [cards, setCards] = useState<Record<CtrKind, CtrCard> | null>(null);
  const [sel, setSel] = useState<CtrKind | null>(null);
  const [lvl, setLvl] = useState<Lvl>({});
  const [page, setPage] = useState(0);
  const size = usePageSize();
  const [drill, setDrill] = useState<CtrEnteredDrill | null>(null);
  const unitSort = useSort(), recSort = useSort();  // hudud / xodim jadvali — mijozda, shartnomalar — serverda
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [reg, setReg] = useState<number | null>(null);
  const [regSum, setRegSum] = useState<CtrEnteredRow | null>(null);
  const seq = useRef(0);
  const dq = district === "" ? {} : { district_id: district };

  useEffect(() => {
    topicsApi.ctrEntered({ day, week, month, year, ...dq }).then(setCards).catch(fail);
  }, [day, week, month, year, district, live, fail]); // eslint-disable-line react-hooks/exhaustive-deps
  const value = sel === "day" ? day : sel === "week" ? week : sel === "year" ? year : month;
  useEffect(() => {
    if (!sel) { setDrill(null); return; }
    const my = ++seq.current;
    const did = lvl.d?.id ?? (district === "" ? undefined : district);
    topicsApi.ctrEnteredDrill({ kind: sel, value, district_id: did, region_id: did ? undefined : lvl.r?.id,
      staff_id: lvl.s ? lvl.s.id ?? 0 : undefined, limit: size, offset: page * size,
      ...(lvl.s ? { q: query || undefined, ...sortQuery(recSort.sort) } : {}) }).then((r) => { if (my === seq.current) setDrill(r); }).catch(fail);
  }, [sel, value, lvl, page, size, district, live, query, recSort.sort, fail]);
  useEffect(() => { const h = window.setTimeout(() => setQuery(search.trim()), 300); return () => window.clearTimeout(h); }, [search]);
  useEffect(() => { setSearch(""); setQuery(""); }, [lvl, sel]);
  useEffect(() => { setPage(0); }, [query, recSort.sort]);
  // tuman filtri o'zgarsa — jadval boshidan
  useEffect(() => { setLvl({}); setPage(0); }, [district, sel, value]);

  const step = (k: CtrKind) => {
    if (k === "month") return <MonthPicker value={month} onChange={setMonth} />;
    if (k === "year") return <Stack direction="row" alignItems="center" sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
      <IconButton size="small" disabled={Number(year) <= 2024} onClick={() => setYear(String(Number(year) - 1))} aria-label={t("st3_prev")}><ChevronLeftIcon fontSize="small" /></IconButton>
      <Typography sx={{ fontSize: 13, fontWeight: 600, minWidth: 44, textAlign: "center" }}>{year}</Typography>
      <IconButton size="small" disabled={year >= today.slice(0, 4)} onClick={() => setYear(String(Number(year) + 1))} aria-label={t("st3_next")}><ChevronRightIcon fontSize="small" /></IconButton>
    </Stack>;
    const v = k === "day" ? day : week, set = k === "day" ? setDay : setWeek, d = k === "day" ? 1 : 7;
    const label = k === "day" ? dmy(v) : `${dm(v)} — ${dm(addDays(v, 6))}`;
    return <Stack direction="row" alignItems="center" onClick={(e) => e.stopPropagation()} sx={{ border: 1, borderColor: "divider", borderRadius: 1 }}>
      <IconButton size="small" onClick={() => set(addDays(v, -d))} aria-label={t("st3_prev")}><ChevronLeftIcon fontSize="small" /></IconButton>
      <Typography sx={{ fontSize: 13, fontWeight: 600, minWidth: k === "day" ? 82 : 104, textAlign: "center" }}>{label}</Typography>
      <IconButton size="small" disabled={addDays(v, d) > today} onClick={() => set(addDays(v, d))} aria-label={t("st3_next")}><ChevronRightIcon fontSize="small" /></IconButton>
    </Stack>;
  };
  const title = (c: CtrCard) => c.current ? t(`ctr_cur_${c.kind}` as MessageKey)
    : c.kind === "day" ? dmy(c.from) : c.kind === "year" ? c.from.slice(0, 4) : c.kind === "week" ? `${dm(c.from)} — ${dm(c.to)}` : t("st3_months").split(",")[Number(c.from.slice(5, 7)) - 1] + ` ${c.from.slice(0, 4)}`;

  const crumbs = sel ? [{ label: t("ctr_e_all", { what: cards ? title(cards[sel]) : "" }), onClick: () => { setLvl({}); setPage(0); } },
    ...(lvl.r ? [{ label: lvl.r.name, onClick: () => { setLvl({ r: lvl.r }); setPage(0); } }] : []),
    ...(lvl.d ? [{ label: lvl.d.name, onClick: () => { setLvl({ r: lvl.r, d: lvl.d }); setPage(0); } }] : []),
    ...(lvl.s ? [{ label: lvl.s.name }] : [])] : [];
  const open = (r: CtrEnteredRow) => {
    setPage(0);
    if (drill?.level === "regions") setLvl({ r: { id: r.region_id!, name: r.name } });
    else if (drill?.level === "districts") setLvl({ ...lvl, d: { id: r.district_id!, name: r.name } });
    else if (drill?.level === "staff") setLvl({ ...lvl, s: { id: r.user_id ?? null, name: r.name } });
  };

  return <Box id="ctr-entered">
    <Typography sx={{ fontWeight: 700, mb: 0.75 }}>{t("ctr_e_title")} <Typography component="span" variant="caption" color="text.secondary">{t("ctr_e_hint")}</Typography></Typography>
    <Box sx={{ display: "grid", gap: 1.5, gridTemplateColumns: { xs: "1fr", md: "repeat(2, 1fr)", xl: "repeat(4, 1fr)" }, mb: 1.5 }}>
      {KINDS.map((k) => { const c = cards?.[k];
        return <Paper key={k} variant="outlined" data-card={k} onClick={() => setSel(sel === k ? null : k)}
          sx={{ p: 1.25, cursor: "pointer", borderColor: sel === k ? CTR_COLOR : undefined, boxShadow: sel === k ? `inset 0 3px 0 ${CTR_COLOR}` : undefined,
            "&:hover": { borderColor: CTR_COLOR } }}>
          <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: 0.5 }}>
            <Typography sx={{ fontWeight: 700, fontSize: 13, flex: 1 }}>{c ? title(c) : t(`ctr_cur_${k}` as MessageKey)}</Typography>
            <Box onClick={(e) => e.stopPropagation()}>{step(k)}</Box>
          </Stack>
          <Stack direction="row" alignItems="baseline" spacing={1}>
            <Typography sx={{ fontFamily: "monospace", fontWeight: 800, fontSize: 30 }} data-total>{c ? n(c.total) : "…"}</Typography>
            {c && <Delta cur={c.total} prev={c.prev} label={t(`ctr_vs_${k}` as MessageKey)} />}
            <Box sx={{ flex: 1 }} />
            {c && <Typography variant="caption" color="text.secondary">{t(`ctr_prev_${k}` as MessageKey)}: {n(c.prev)}{c.current ? ` ${t("ctr_so_far")}` : ""}</Typography>}
          </Stack>
          {c && <Spark c={c} />}
          <Typography variant="caption" color="text.secondary">{t(`ctr_by_${k}` as MessageKey)} · {t("ctr_click_who")}</Typography>
        </Paper>; })}
    </Box>

    {sel && <Paper variant="outlined" sx={{ p: 1.5, mb: 1.5, bgcolor: "action.hover" }} id="ctr-entered-drill">
      <Stack direction="row" alignItems="center"><Box sx={{ flex: 1 }}><Crumbs items={crumbs} /></Box>
        <Button size="small" onClick={() => setSel(null)}>{t("close")}</Button></Stack>
      {!drill ? null : drill.level === "records" ? <>
        <SearchBox id="ctr-entered-search" value={search} onChange={setSearch} sx={{ mb: 1, bgcolor: "background.paper" }} />
        <XTable id="ctr-entered-records"><thead><tr>{[["ctr_number", "number"], ["customer", "customer"], ["ctr_created", "created_at"], ["type", "type"], ["status", "status"]].map(([k, s]) =>
          <XTh key={k}><SortLabel s={recSort} k={s}>{t(`st3_r_${k}` as MessageKey)}</SortLabel></XTh>)}
          <XTh num><SortLabel s={recSort} k="sum">{t("ctr_sum_som")}</SortLabel></XTh><XTh><SortLabel s={recSort} k="registry">{t("reg_col")}</SortLabel></XTh></tr></thead>
          <tbody>{drill.rows.map((r) => <tr key={r.id}>
            <XTd sx={{ fontFamily: "monospace" }}>{r.number ?? `#${r.id}`}</XTd>
            <XTd><Link component={RouterLink} to={`/admin/korxona/${r.customer_id}`}>{r.customer}</Link></XTd>
            <XTd>{new Date(r.created_at + "Z").toLocaleString("ru-RU", { timeZone: "Asia/Tashkent", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" })}</XTd>
            <XTd>{t(`ct_${r.type}` as MessageKey)}</XTd><XTd><StatusChip status={r.status} /></XTd><XTd num>{n(r.sum)}</XTd>
            <XTd><RegChip state={r.registry} onClick={() => setReg(r.id)} /></XTd>
          </tr>)}
          {!drill.rows.length && <tr><XTd cs={7} sx={{ color: "text.secondary" }}>{t("st3_empty")}</XTd></tr>}</tbody></XTable>
        <Pager total={drill.total} page={page} onPage={setPage} />
      </> : <>
        <XTable id="ctr-entered-table"><thead><tr>
          <XTh><SortLabel s={unitSort} k="name">{t(drill.level === "regions" ? "region" : drill.level === "districts" ? "district" : "ctr_staff")}</SortLabel></XTh>
          <XTh num><SortLabel s={unitSort} k="n">{t("ctr_e_n")}</SortLabel></XTh>
          {STATUS_COLS.map((k) => <XTh key={k} num><SortLabel s={unitSort} k={k}>{t(`cs_${k}` as MessageKey)}</SortLabel></XTh>)}
          <XTh num><SortLabel s={unitSort} k="sum">{t("ctr_sum_som")}</SortLabel></XTh>
          <XTh num><SortLabel s={unitSort} k="registry">{t(drill.level === "staff" ? "reg_match" : "reg_col")}</SortLabel></XTh><XTh w={140}>{t("ctr_share")}</XTh>
        </tr></thead>
          <tbody>
            {sortRows(drill.rows, unitSort.sort, UNIT_COLS).map((r) => <tr key={`${r.region_id}-${r.district_id}-${r.user_id}`} onClick={() => open(r)} style={{ cursor: "pointer" }} data-row={r.name}>
              <XTd sx={{ fontWeight: 600 }}>{r.name}</XTd><XTd num sx={{ fontWeight: 700 }}>{n(r.n)}</XTd>
              {STATUS_COLS.map((k) => <XTd key={k} num>{r[k] || "—"}</XTd>)}<XTd num>{n(r.sum)}</XTd>
              <XTd num><Link component="button" underline="hover" data-reg-sum={r.name} onClick={(e) => { e.stopPropagation(); setRegSum(r); }}>
                {r.registry != null ? n(r.registry) : `${n(r.reg_match)} / ${n(r.n)}`}</Link></XTd>
              <XTd><Box sx={{ height: 8, bgcolor: "action.selected", borderRadius: 1, overflow: "hidden" }}>
                <Box sx={{ height: "100%", width: `${drill.total.n ? (100 * r.n) / drill.total.n : 0}%`, bgcolor: CTR_COLOR }} /></Box></XTd>
            </tr>)}
            <tr className="xt-total"><XTd>{t("st3_total")}</XTd><XTd num>{n(drill.total.n)}</XTd>
              {STATUS_COLS.map((k) => <XTd key={k} num>{drill.total[k] || "—"}</XTd>)}<XTd num>{n(drill.total.sum)}</XTd>
              <XTd num><Link component="button" underline="hover" onClick={() => setRegSum({ ...drill.total, name: t("st3_total") })}>
                {drill.total.registry != null ? n(drill.total.registry) : `${n(drill.total.reg_match)} / ${n(drill.total.n)}`}</Link></XTd><XTd /></tr>
          </tbody></XTable>
        <Typography variant="caption" color="text.secondary">{t("ctr_e_drill_hint")}</Typography>
      </>}
    </Paper>}
    {reg !== null && <RegistryDialog id={reg} onClose={() => setReg(null)} />}
    {regSum && <RegistrySummary row={regSum} onClose={() => setRegSum(null)} />}
  </Box>;
}
