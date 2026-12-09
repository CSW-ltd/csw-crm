/** Statistika grafiklari (SVG, kutubxonasiz) — admin Statistika va GPS «kitob» (W1) uchun yagona. */
import type { ReactNode } from "react";
import { Box, Paper, Stack, Tooltip, Typography } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";
import type { StatSeries, StatUnit } from "@/types";
import type { Fmt } from "./statFmt";

export function Card({ title, children, id }: { title: string; children: ReactNode; id?: string }) {
  return <Paper variant="outlined" sx={{ p: 1.5, minWidth: 0 }} id={id}><Typography sx={{ fontWeight: 700, mb: 1 }}>{title}</Typography>{children}</Paper>;
}

export function LineChart({ s, color, fmt, unit }: { s: StatSeries; color: string; fmt: Fmt; unit: StatUnit }) {
  const { t } = useI18n();
  const W = 640, H = 190, n = s.cur.length;
  const mx = Math.max(1, ...s.cur, ...s.prev.map((x) => x ?? 0));
  const x = (i: number) => 36 + (n <= 1 ? (W - 46) / 2 : (i / (n - 1)) * (W - 46));
  const y = (v: number) => H - 22 - (v / mx) * (H - 36);
  const pts = (arr: (number | null)[]) => arr.map((v, i) => (v == null ? null : `${x(i)},${y(v)}`)).filter(Boolean).join(" ");
  const step = Math.max(1, Math.ceil(n / 8));
  return <Box>
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={t("st3_cur")}>
      {[0, 0.5, 1].map((f) => <g key={f}><line x1={36} x2={W - 10} y1={y(mx * f)} y2={y(mx * f)} stroke="#e3e7eb" />
        <text x={32} y={y(mx * f) + 3} fontSize={10} fill="#889" textAnchor="end">{fmt(mx * f, unit === "som" ? "som" : unit === "pct" ? "pct" : "cnt")}</text></g>)}
      {s.labels.map((l, i) => i % step === 0 && <text key={i} x={x(i)} y={H - 6} fontSize={10} fill="#889" textAnchor="middle">{l}</text>)}
      <polyline points={pts(s.prev)} fill="none" stroke="#9aa5a0" strokeWidth={2} strokeDasharray="5 4" />
      <polyline points={pts(s.cur)} fill="none" stroke={color} strokeWidth={2.4} />
      {s.cur.map((v, i) => <circle key={i} cx={x(i)} cy={y(v)} r={n > 40 ? 0 : 2.5} fill={color}><title>{`${s.labels[i]}: ${fmt(v, unit)}`}</title></circle>)}
    </svg>
    <Stack direction="row" spacing={2} sx={{ fontSize: 12, color: "text.secondary" }}>
      <span><Box component="i" sx={{ display: "inline-block", width: 12, height: 3, bgcolor: color, mr: 0.5, verticalAlign: "middle" }} />{t("st3_cur")}</span>
      <span><Box component="i" sx={{ display: "inline-block", width: 12, height: 3, bgcolor: "#9aa5a0", mr: 0.5, verticalAlign: "middle" }} />{t("st3_prevp")}</span>
    </Stack>
  </Box>;
}

export function StackBars({ rows, parts, colors, fmt, unit }: { rows: { name: string; parts: number[] }[]; parts: string[]; colors: string[]; fmt: Fmt; unit: StatUnit }) {
  const { t } = useI18n();
  if (!rows.some((r) => r.parts.some((p) => p > 0))) return <Typography variant="body2" color="text.secondary">{t("st3_empty")}</Typography>;
  return <Stack spacing={0.75}>
    {rows.map((r) => { const tot = r.parts.reduce((a, b) => a + b, 0);
      return <Box key={r.name} sx={{ display: "grid", gridTemplateColumns: "150px 1fr 80px", gap: 1, alignItems: "center", fontSize: 13 }}>
        <Typography noWrap sx={{ fontSize: 13 }}>{r.name}</Typography>
        <Box sx={{ height: 14, bgcolor: "#eef1f4", borderRadius: 1, overflow: "hidden", display: "flex" }}>
          {r.parts.map((p, i) => p > 0 && <Tooltip key={i} title={`${parts[i]}: ${fmt(p, unit)}`}><Box sx={{ width: `${(p / (tot || 1)) * 100}%`, bgcolor: colors[i] }} /></Tooltip>)}
        </Box>
        <Typography sx={{ fontSize: 13, fontFamily: "monospace", textAlign: "right" }}>{fmt(tot, unit)}</Typography>
      </Box>; })}
    <Stack direction="row" spacing={1.5} useFlexGap flexWrap="wrap" sx={{ fontSize: 12, color: "text.secondary", pt: 0.5 }}>
      {parts.map((p, i) => <span key={p}><Box component="i" sx={{ display: "inline-block", width: 12, height: 10, borderRadius: 0.5, bgcolor: colors[i], mr: 0.5, verticalAlign: -1 }} />{p}</span>)}
    </Stack>
  </Stack>;
}

