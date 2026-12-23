/** G3a: SmartGPS shabloni natijasi — har jadval alohida, ichma-ich qatorlar bosilganda ochiladi. */
import { useEffect, useMemo, useState } from "react";
import { Alert, Box, Button, Paper, Stack, Tab, Tabs, Typography } from "@mui/material";
import DownloadIcon from "@mui/icons-material/Download";
import PrintIcon from "@mui/icons-material/Print";
import { reportsApi } from "@/api/endpoints";
import { errorCode, errorMessage } from "@/api/client";
import { SortLabel, useList } from "@/components/ListTools";
import { XTable, XTd, XTh } from "@/components/XTable";
import { useI18n } from "@/i18n/I18nContext";
import { toast } from "@/lib/alerts";
import { printTables } from "@/lib/printTable";
import type { SmartReportFull, SmartRow, SmartTable } from "@/types";

const PRINT_MAX = 3000;
/** «12.5 км», «1:05:30» kabi matnlarni son bo'yicha tartiblash; qolgani — matn. Sana — yil-oy-kun. */
const sortVal = (s: string): string | number => {
  const d = /^(\d\d)\.(\d\d)\.(\d{4})(.*)$/.exec(s);
  if (d) return `${d[3]}-${d[2]}-${d[1]}${d[4]}`;
  const h = /^(?:(\d+)\s*\D{1,5}\s+)?(\d+):(\d\d)(?::(\d\d))?$/.exec(s);
  if (h) return Number(h[1] ?? 0) * 86400 + Number(h[2]) * 3600 + Number(h[3]) * 60 + Number(h[4] ?? 0);
  return /^-?\d+([.,]\d+)?(\s*\S{1,6})?$/.test(s) ? parseFloat(s.replace(",", ".")) : s;
};
const words = (r: SmartRow): string => [r.v ?? "", ...r.c, ...(r.r ?? []).map(words)].join(" ");

export function SmartReport({ r, sub, errText }: { r: SmartReportFull; sub: string; errText: (e: string) => string }) {
  const { t, tErr } = useI18n();
  const res = r.result!;
  const [i, setI] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => setI(0), [r.id]);
  const many = useMemo(() => new Set([...res.tables.flatMap((x) => x.rows.map((y) => y.v)), ...res.stats.map((s) => s.v)].filter(Boolean)).size > 1, [res]);
  const excel = async () => { setBusy(true); try { await reportsApi.export(r.id); } catch (e) { toast(tErr(errorCode(e), errorMessage(e)), "error"); } finally { setBusy(false); } };
  const print = () => {
    const tables = res.tables.map((x) => {
      const rows: string[][] = [], bold: number[] = [];
      const put = (list: SmartRow[], v: string | null | undefined, lvl: number) => list.forEach((y) => {
        if (lvl === 0 && y.r?.length) bold.push(rows.length);
        rows.push([...(many ? [y.v ?? v ?? ""] : []), ...y.c]); put(y.r ?? [], y.v ?? v, lvl + 1); });
      put(x.rows, null, 0);
      x.totals.forEach((y) => { bold.push(rows.length); rows.push([...(many ? [y.v ?? ""] : []), ...y.c]); });
      return { name: x.label, head: [...(many ? [t("rp_c_vehicle")] : []), ...x.header], rows, bold };
    });
    if (tables.reduce((n, x) => n + x.rows.length, 0) > PRINT_MAX) { toast(t("rp_print_max", { n: PRINT_MAX }), "error"); return; }
    if (!printTables(r.template, sub, tables)) toast(t("rp_popup"), "error");
  };
  const stats = i === res.tables.length;
  return <Stack spacing={1.5} id="rp-smart">
    <Paper variant="outlined" sx={{ p: 1.5 }}><Stack direction="row" spacing={1} useFlexGap flexWrap="wrap" alignItems="center">
      <Box sx={{ flex: "1 1 260px" }}><Typography variant="h6">{r.template}</Typography><Typography variant="body2" color="text.secondary">{sub}</Typography></Box>
      <Button variant="outlined" size="small" startIcon={<DownloadIcon />} disabled={busy} onClick={excel} data-action="rp-excel">Excel</Button>
      <Button variant="outlined" size="small" startIcon={<PrintIcon />} disabled={!res.tables.length} onClick={print} data-action="rp-print">{t("rp_print")}</Button>
    </Stack></Paper>
    {res.truncated && <Alert severity="warning">{t("rp_truncated", { n: r.rows })}</Alert>}
    {res.errors.length > 0 && <Alert severity="warning" id="rp-errors">{res.errors.slice(0, 10).map((e) => <div key={e.v}>{e.v}: {errText(e.e)}</div>)}{res.errors.length > 10 && `+${res.errors.length - 10}`}</Alert>}
    {!res.tables.length && !res.stats.length ? <Typography color="text.secondary">{t("rp_no_rows")}</Typography> : <>
      <Tabs value={i} onChange={(_, v) => setI(v)} variant="scrollable">{res.tables.map((x, k) => <Tab key={k} value={k} label={`${x.label || `#${k + 1}`} · ${x.rows.length}`} data-rp-table={k} />)}
        {res.stats.length > 0 && <Tab value={res.tables.length} label={t("rp_stats")} />}</Tabs>
      {stats ? <XTable><tbody>{res.stats.map((s, k) => <tr key={k}>{many && <XTd>{s.v}</XTd>}<XTd>{s.k}</XTd><XTd>{s.x}</XTd></tr>)}</tbody></XTable>
        : res.tables[i] && <STable key={`${r.id}-${i}`} x={res.tables[i]} many={many} />}</>}
  </Stack>;
}

function STable({ x, many }: { x: SmartTable; many: boolean }) {
  const { t } = useI18n();
  const [open, setOpen] = useState<Set<SmartRow>>(new Set());
  const cols = useMemo(() => Object.fromEntries([["v", (r: SmartRow) => r.v ?? ""], ...x.header.map((_, k) => [`c${k}`, (r: SmartRow) => sortVal(r.c[k] ?? "")])]), [x]);
  const l = useList(x.rows, { cols, text: (r) => [words(r)], searchId: "rp-search" });
  const line = (r: SmartRow, lvl: number, key: string): JSX.Element[] => {
    const kids = !!r.r?.length, on = open.has(r);
    return [<Box component="tr" key={key} data-rp-row onClick={kids ? () => setOpen((s) => { const n = new Set(s); if (on) n.delete(r); else n.add(r); return n; }) : undefined}
      sx={{ cursor: kids ? "pointer" : undefined, "& td": lvl ? { bgcolor: "action.hover" } : undefined }}>
      {many && <XTd>{r.v}</XTd>}{x.header.map((_, k) => <XTd key={k} sx={k === 0 ? { pl: 1.25 + lvl * 2, whiteSpace: "nowrap" } : undefined}>{k === 0 && kids ? (on ? "▾ " : "▸ ") : ""}{r.c[k]}</XTd>)}</Box>,
    ...(on ? (r.r ?? []).flatMap((y, j) => line(y, lvl + 1, `${key}.${j}`)) : [])];
  };
  return <><Box>{l.search}</Box>{!l.shown.length && !x.totals.length ? <Typography color="text.secondary">{t("trl_none")}</Typography> : <XTable>
    <thead><tr>{many && <XTh><SortLabel s={l.s} k="v">{t("rp_c_vehicle")}</SortLabel></XTh>}{x.header.map((h, k) => <XTh key={k}><SortLabel s={l.s} k={`c${k}`}>{h}</SortLabel></XTh>)}</tr></thead>
    <tbody>{l.rows.flatMap((r, k) => line(r, 0, `${l.page}-${k}`))}
      {x.totals.map((r, k) => <tr key={`t${k}`} className="xt-total">{many && <XTd>{r.v}</XTd>}{x.header.map((_, j) => <XTd key={j}>{r.c[j]}</XTd>)}</tr>)}</tbody></XTable>}{l.pager}</>;
}
