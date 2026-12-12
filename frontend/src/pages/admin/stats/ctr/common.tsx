/** Statistika › Shartnomalar v4 — bloklar uchun umumiy: qamrov bari, holat chipi, sarlavha, breadcrumb. */
import type { ReactNode } from "react";
import { Box, Breadcrumbs, Chip, Link, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";
import type { MessageKey } from "@/i18n/messages";

export const C_SIGNED = "#2e9b58", C_PROCESS = "#f2a516", C_NONE = "#dfe4e8";
export const CTR_COLOR = "#00796b";
export const STATUS_COLS = ["draft", "review", "sent", "signed", "approved", "returned"] as const;
export const ST_COLOR: Record<string, string> = { draft: "#9aa5a0", review: "#0288d1", ready: "#3949ab", sent: "#8e24aa", signed: "#f9a825",
  approved: "#2e9b58", returned: "#d93a30" };
export const n = (v: number) => Math.round(v).toLocaleString("ru-RU");
export const dm = (iso: string) => `${iso.slice(8, 10)}.${iso.slice(5, 7)}`;
export const dmy = (iso: string) => `${dm(iso)}.${iso.slice(0, 4)}`;

/** Qamrov % rangi: <20% qizil, <50% sariq, qolgani yashil. */
export const covColor = (p: number) => (p < 20 ? "error.main" : p < 50 ? "warning.dark" : "success.main");

export function Section({ num, title, sub, hint, right, children, id }: { num: number; title: string; sub?: string; hint?: string; right?: ReactNode;
  children: ReactNode; id?: string }) {
  return <Paper variant="outlined" sx={{ p: 2 }} id={id}>
    <Stack direction="row" alignItems="baseline" spacing={1.25} sx={{ mb: 1.5 }} useFlexGap flexWrap="wrap">
      <Box sx={{ bgcolor: CTR_COLOR, color: "#fff", borderRadius: 1, px: 1, fontWeight: 700, fontSize: 12 }}>{num}</Box>
      <Typography variant="h6" sx={{ fontSize: 18 }}>{title}</Typography>
      {sub && <Typography variant="body2" color="text.secondary">{sub}</Typography>}
      <Box sx={{ flex: 1 }} />
      {hint && <Typography variant="caption" color="text.secondary">{hint}</Typography>}
      {right}
    </Stack>
    {children}
  </Paper>;
}

/** Qamrov bari: yashil — shartnoma bor, sariq — jarayonda, kulrang — shartnomasiz. */
export function CovBar({ total, signed, process, h = 14 }: { total: number; signed: number; process: number; h?: number }) {
  const { t } = useI18n();
  const s = total ? (100 * signed) / total : 0, p = total ? (100 * process) / total : 0;
  return <Tooltip title={t("ctr_cov_tip", { s: n(signed), p: n(process), none: n(Math.max(0, total - signed - process)) })}>
    <Box sx={{ display: "flex", height: h, borderRadius: h / 2, overflow: "hidden", bgcolor: C_NONE, minWidth: 120, flex: 1 }}>
      <Box sx={{ width: `${s}%`, bgcolor: C_SIGNED }} /><Box sx={{ width: `${p}%`, bgcolor: C_PROCESS }} />
    </Box>
  </Tooltip>;
}

export function CovPct({ total, signed, na }: { total: number; signed: number; na?: boolean }) {
  if (!total || na) return <Box component="span" sx={{ color: "text.disabled", width: 56, textAlign: "right" }}>—</Box>;
  const p = (100 * signed) / total;
  return <Box component="span" sx={{ fontWeight: 700, fontFamily: "monospace", color: covColor(p), width: 56, textAlign: "right", flexShrink: 0 }}>
    {p.toFixed(1)}%</Box>;
}

export function CovLegend() {
  const { t } = useI18n();
  return <Stack direction="row" spacing={1.5} sx={{ fontSize: 12, color: "text.secondary" }} useFlexGap flexWrap="wrap">
    {([[C_SIGNED, "ctr_l_signed"], [C_PROCESS, "ctr_l_process"], [C_NONE, "ctr_l_none"]] as const).map(([c, k]) =>
      <span key={k}><Box component="i" sx={{ display: "inline-block", width: 10, height: 10, borderRadius: 0.5, bgcolor: c, mr: 0.5, verticalAlign: -1 }} />{t(k)}</span>)}
  </Stack>;
}

export function StatusChip({ status }: { status: string }) {
  const { t } = useI18n();
  const c = ST_COLOR[status] ?? "#9aa5a0";
  return <Chip size="small" label={t(`cs_${status}` as MessageKey)} sx={{ bgcolor: `${c}22`, color: c, fontWeight: 600, height: 22 }} />;
}

export function Crumbs({ items }: { items: { label: string; onClick?: () => void }[] }) {
  return <Breadcrumbs sx={{ mb: 1, fontSize: 13 }}>
    {items.map((x, i) => x.onClick && i < items.length - 1
      ? <Link key={i} component="button" type="button" underline="hover" onClick={x.onClick} sx={{ fontSize: 13 }}>{x.label}</Link>
      : <Typography key={i} sx={{ fontSize: 13, fontWeight: 700 }}>{x.label}</Typography>)}
  </Breadcrumbs>;
}

/** O'zgarish: ▲ 12% (yaxshi — yashil) / ▼ 8%. */
export function Delta({ cur, prev, label }: { cur: number; prev: number; label: string }) {
  if (!prev) return <Typography variant="caption" color="text.secondary">{label}: —</Typography>;
  const d = Math.round((100 * (cur - prev)) / prev);
  const txt = d > 999 ? `${Math.round(cur / prev)}×` : `${Math.abs(d)}%`;  // 10867% o'rniga 110×
  return <Typography variant="caption" sx={{ color: d >= 0 ? "success.main" : "error.main", fontWeight: 600 }}>
    {d >= 0 ? "▲" : "▼"} {txt} {label}</Typography>;
}
