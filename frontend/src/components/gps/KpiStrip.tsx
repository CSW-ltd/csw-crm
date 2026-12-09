/** Foydalanuvchi tanlaydigan KPI kartalari (jadval ustunlaridan) — admin Statistika › Qamrov va GPS «kitob» (W1) uchun yagona.
 * Sudrab tartiblash, × olib tashlash, «KPI» menyusi; karta qiymati — joriy pog'ona (respublika / viloyat / tuman / mahalla),
 * o'tgan davrga solishtirib; kartani bosish — jadval shu ustun bo'yicha saralanadi. */
import { useState } from "react";
import { Box, Button, Checkbox, IconButton, ListItemText, Menu, MenuItem, Paper, Stack, Tooltip, Typography } from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import CloseIcon from "@mui/icons-material/Close";
import { DragRow } from "@/components/DragRow";
import { useI18n } from "@/i18n/I18nContext";
import type { StatUnit } from "@/types";
import type { Fmt } from "./statFmt";

export const KPI_MAX = 8;
export type KpiMeta = { key: string; label: string; unit: StatUnit; good_up: boolean };
export type KpiLevel = { name: string; values: Record<string, number | null> | null; prev: Record<string, number | null> };
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join(".");

export function KpiStrip({ opts, keys, setKeys, level, fmt, sortKey, onSort, prevFrom, prevTo, id = "cov-kpis" }: {
  opts: KpiMeta[]; keys: string[]; setKeys: (k: string[]) => void; level: KpiLevel; fmt: Fmt;
  sortKey: string | null; onSort: (k: string | null) => void; prevFrom: string; prevTo: string; id?: string }) {
  const { t } = useI18n();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const meta = new Map(opts.map((o) => [o.key, o]));
  const shown = keys.filter((k) => meta.has(k));
  return <Box sx={{ mb: 1.5 }} id={id}>
    <Stack direction="row" alignItems="center" spacing={1} sx={{ mb: shown.length ? 1 : 0 }}>
      <Typography variant="caption" color="text.secondary" className="kpi-level">{t("st3_kpi_level", { name: level.name })}</Typography>
      {!shown.length && <Typography variant="caption" color="text.disabled">· {t("st3_kpi_empty")}</Typography>}
      <Box sx={{ flex: 1 }} />
      <Tooltip title={t("st3_kpi_add_hint")}><Button size="small" variant="outlined" startIcon={<AddIcon />} className="kpi-add"
        onClick={(e) => setAnchor(e.currentTarget)}>{t("st3_kpi_add")}</Button></Tooltip>
    </Stack>
    <Menu anchorEl={anchor} open={!!anchor} onClose={() => setAnchor(null)} slotProps={{ paper: { sx: { maxHeight: 420 } } }}>
      {opts.map((o) => { const on = keys.includes(o.key);
        return <MenuItem key={o.key} dense data-opt={o.key} disabled={!on && keys.length >= KPI_MAX}
          onClick={() => setKeys(on ? keys.filter((x) => x !== o.key) : [...keys, o.key])}>
          <Checkbox size="small" checked={on} sx={{ p: 0.25, mr: 1 }} /><ListItemText primary={o.label} />
        </MenuItem>; })}
    </Menu>
    {shown.length > 0 && <DragRow keys={shown} onReorder={setKeys} title={t("st3_drag_hint")} sx={{ gap: 1.25, overflowX: "auto", pb: 0.5 }}
      render={(k) => {
        const m = meta.get(k)!;
        const na = level.values != null && !(k in level.values);
        const v = level.values?.[k] ?? null, p = level.prev[k] ?? null;
        const d = v != null && p != null && p !== 0 ? Math.round(((v - p) / Math.abs(p)) * 1000) / 10 : null;
        const good = d == null || d === 0 ? null : (d > 0) === m.good_up;
        const sel = sortKey === k;
        return <Box sx={{ position: "relative", flex: "0 0 auto", width: 180, "&:hover .kx": { opacity: 1 } }}>
          <Tooltip title={na ? t("st3_kpi_na") : t("st3_prev_was", { from: dmy(prevFrom), to: dmy(prevTo), v: fmt(p, m.unit) })}>
            <Paper variant="outlined" onClick={() => onSort(sel ? null : k)} data-kpi={k} sx={{ p: 1.25, cursor: "pointer",
              borderColor: sel ? "primary.main" : "divider", outline: sel ? "2px solid" : "none", outlineColor: "primary.main",
              "&:hover": { borderColor: "primary.main" } }}>
              <Typography variant="caption" color="text.secondary" sx={{ display: "block", lineHeight: 1.3, pr: 2 }}>{m.label}</Typography>
              <Typography sx={{ fontFamily: "ui-monospace, monospace", fontSize: 22, fontWeight: 700 }}>{fmt(v, m.unit)}</Typography>
              <Typography variant="caption" sx={{ color: good == null ? "text.secondary" : good ? "success.main" : "error.main" }}>
                {d == null ? "—" : `${d > 0 ? "▲ +" : d < 0 ? "▼ " : ""}${d}%`} <Box component="span" sx={{ color: "text.secondary" }}>{t("st3_vs_prev")}</Box>
              </Typography>
            </Paper>
          </Tooltip>
          <IconButton size="small" className="kx" aria-label={t("st3_kpi_unpin")} data-unpin={k}
            onClick={(e) => { e.stopPropagation(); setKeys(keys.filter((x) => x !== k)); }}
            sx={{ position: "absolute", top: 2, right: 2, p: 0.25, opacity: 0, transition: "opacity .15s" }}><CloseIcon sx={{ fontSize: 14 }} /></IconButton>
        </Box>;
      }} />}
  </Box>;
}
