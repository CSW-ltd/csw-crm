/**
 * Yagona jadval dizayni (qaror 2026-12-08) — barcha yangi jadvallar shu komponentlardan quriladi:
 * - zamonaviy ixcham: faqat gorizontal ingichka chiziqlar, sarlavha — mavzu fonida, kichik qalin bosh harflar, qotib turadi;
 * - qator ustiga kelganda yengil ajraladi; «Жами» qatori qalin, ustida qo'sh chiziq;
 * - raqamlar o'ngda, bir xil kenglikdagi raqamlar (tabular-nums);
 * - % — fon bo'yalmaydi: raqam rangli (<50% qizil, 50–90% sariq, ≥90% yashil) + ostida ingichka chiziq; «o'zgarmagan» — qizil «—».
 * Excel'dagi ustunlar va tartib saqlanadi, Excel fon ranglari ishlatilmaydi.
 */
import type { ReactNode } from "react";
import { Box, Tooltip, type SxProps, type Theme } from "@mui/material";
import { alpha } from "@mui/material/styles";

export const PCT_COLOR = (v: number) => (v < 0.5 ? "error.main" : v < 0.9 ? "warning.main" : "success.main");

/** Jadval qobig'i: gorizontal aylantirish, ixtiyoriy balandlik (sarlavha qotadi); big — kattaroq yozuv (agent varaqlari). */
export function XTable({ children, maxHeight, id, minWidth, big }: { children: ReactNode; maxHeight?: number | string; id?: string; minWidth?: number; big?: boolean }) {
  return (
    <Box id={id} sx={{ overflow: "auto", maxHeight, border: 1, borderColor: "divider", borderRadius: 1.5 }}>
      <Box component="table" sx={(t: Theme) => ({
        borderCollapse: "separate", borderSpacing: 0, width: "100%", minWidth,
        fontVariantNumeric: "tabular-nums", fontSize: big ? 15 : 13,
        "& th, & td": { borderBottom: `1px solid ${t.palette.divider}`, px: big ? 1 : 1.25, py: big ? 0.9 : 0.75, verticalAlign: "middle" },
        "& thead": { position: "sticky", top: 0, zIndex: 2 },
        "& thead th": {
          bgcolor: "background.paper", color: "text.secondary",
          fontSize: big ? 12 : 11, fontWeight: 700, textTransform: "uppercase", letterSpacing: ".03em", lineHeight: 1.25, whiteSpace: "pre-line",
        },
        "& tbody tr:hover td": { bgcolor: alpha(t.palette.primary.main, 0.06) },
        "& tbody tr.xt-total td": { fontWeight: 700, borderTop: `3px double ${t.palette.divider}`, bgcolor: alpha(t.palette.text.primary, 0.03) },
      })}>{children}</Box>
    </Box>
  );
}

type CellProps = { children?: ReactNode; rs?: number; cs?: number; num?: boolean; center?: boolean; w?: number; sx?: SxProps<Theme>; title?: string };

export function XTh({ children, rs, cs, num, center, w, sx, onClick }: CellProps & { onClick?: () => void }) {
  return <Box component="th" rowSpan={rs} colSpan={cs} onClick={onClick}
    sx={{ textAlign: num ? "right" : center || (cs ?? 1) > 1 ? "center" : "left", minWidth: w, ...(sx as object) }}>{children}</Box>;
}

export function XTd({ children, rs, cs, num, center, w, sx, title }: CellProps) {
  const td = <Box component="td" rowSpan={rs} colSpan={cs}
    sx={{ textAlign: num ? "right" : center ? "center" : "left", minWidth: w, whiteSpace: num ? "nowrap" : undefined, ...(sx as object) }}>{children}</Box>;
  return title ? <Tooltip title={title}>{td}</Tooltip> : td;
}

/** % qiymati (0..1): rangli raqam + ingichka chiziq. same — «o'zgarmagan» (qizil «—»); null — bo'sh. */
export function Pct({ v, same, bar = true, sameTitle }: { v: number | null | undefined; same?: boolean; bar?: boolean; sameTitle?: string }) {
  if (same) return <Tooltip title={sameTitle ?? ""}><Box component="span" sx={{ color: "error.main", fontWeight: 700 }}>—</Box></Tooltip>;
  if (v == null) return null;
  return (
    <Box sx={{ display: "inline-flex", flexDirection: "column", alignItems: "stretch", minWidth: 40 }}>
      <Box component="span" sx={{ color: PCT_COLOR(v), fontWeight: 700 }}>{Math.round(v * 100)}%</Box>
      {bar && <Box sx={{ height: 3, borderRadius: 2, bgcolor: "action.hover", mt: 0.25, overflow: "hidden" }}>
        <Box sx={{ height: "100%", width: `${Math.max(0, Math.min(1, v)) * 100}%`, bgcolor: PCT_COLOR(v) }} />
      </Box>}
    </Box>
  );
}
