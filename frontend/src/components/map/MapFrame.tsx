/** Xarita ramkasi va to'liq ekran rejimi (2026-12-22) — barcha xaritalarda.
 *
 * Brauzerning Fullscreen API'si ishlatilmaydi: unda MUI oynalari / menyulari (body'ga portal) xarita ostida qolib ketadi.
 * Buning o'rniga ramka `position: fixed` bilan butun oynani egallaydi (z-index MUI drawer'dan yuqori, modal'dan past).
 * Esc yoki tugma — chiqish (ochiq dialog / menyu bo'lsa Esc ularni yopadi). Xarita ichida `<MapFrameSync />` — o'lcham
 * o'zgarganda Leaflet `invalidateSize`. `overlay` — faqat to'liq ekranda xarita ustida chiziladigan panellar (bento, asboblar). */
import { createContext, useCallback, useContext, useEffect, useRef, useState, type PointerEvent as RPointerEvent, type ReactNode } from "react";
import { Box, IconButton, Paper, Tooltip, type SxProps, type Theme } from "@mui/material";
import FullIcon from "@mui/icons-material/Fullscreen";
import ExitIcon from "@mui/icons-material/FullscreenExit";
import DragIcon from "@mui/icons-material/DragIndicator";
import { useMap } from "react-leaflet";
import { useI18n } from "@/i18n/I18nContext";

const Ctx = createContext<{ full: boolean }>({ full: false });
export const useMapFull = () => useContext(Ctx).full;

export function MapFrame({ height, children, overlay, full: fullProp, onFull, sx, id, bordered = true }: {
  height: number | string; children: ReactNode; overlay?: ReactNode; full?: boolean; onFull?: (v: boolean) => void;
  sx?: SxProps<Theme>; id?: string; bordered?: boolean;
}) {
  const { t } = useI18n();
  const [own, setOwn] = useState(false);
  const full = fullProp ?? own;
  const set = useCallback((v: boolean) => { if (onFull) onFull(v); else setOwn(v); }, [onFull]);
  useEffect(() => {
    if (!full) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || document.querySelector(".MuiDialog-root, .MuiPopover-root, .MuiMenu-root")) return;
      set(false);
    };
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); document.body.style.overflow = prev; };
  }, [full, set]);
  return (
    <Ctx.Provider value={{ full }}>
      <Box id={id} data-map-frame={full ? "full" : "normal"} sx={[full
        ? { position: "fixed", inset: 0, zIndex: 1250, bgcolor: "background.default" }
        : { position: "relative", height, borderRadius: 1, overflow: "hidden", ...(bordered ? { border: 1, borderColor: "divider" } : {}) },
      ...(Array.isArray(sx) ? sx : [sx])]}>
        {children}
        <Tooltip title={t(full ? "map_full_exit" : "map_full")} placement="right">
          <IconButton size="small" onClick={() => set(!full)} data-action="map-full" aria-label={t(full ? "map_full_exit" : "map_full")}
            sx={{ position: "absolute", top: 82, left: 10, zIndex: 1000, width: 34, height: 34, borderRadius: "4px", bgcolor: "background.paper",
              border: "2px solid rgba(0,0,0,0.2)", "&:hover": { bgcolor: "grey.100" } }}>
            {full ? <ExitIcon fontSize="small" /> : <FullIcon fontSize="small" />}
          </IconButton>
        </Tooltip>
        {full && overlay}
      </Box>
    </Ctx.Provider>
  );
}

/** MapContainer ichida: ramka o'lchami o'zgarganda xaritani qayta o'lchaydi. */
export function MapFrameSync() {
  const map = useMap();
  const full = useMapFull();
  useEffect(() => {
    const h = setTimeout(() => map.invalidateSize(), 60);
    return () => clearTimeout(h);
  }, [map, full]);
  return null;
}

/** To'liq ekrandagi shaffof bento: sichqoncha ustida bo'lmasa — shaffof (xarita ko'rinadi), hover / fokusda — to'liq. */
export function Bento({ children, sx, id }: { children: ReactNode; sx?: SxProps<Theme>; id?: string }) {
  return (
    <Paper elevation={6} id={id} data-bento sx={[{ position: "absolute", zIndex: 1100, borderRadius: 3, overflow: "hidden", opacity: 0.38,
      transition: "opacity .18s", backdropFilter: "blur(2px)", "&:hover, &:focus-within": { opacity: 1 } }, ...(Array.isArray(sx) ? sx : [sx])]}>
      {children}
    </Paper>
  );
}

/** Sudraladigan panel (to'liq ekranda chizish asboblari): tutqichdan sudraladi, joyi brauzerda eslab qolinadi. */
export function FloatPanel({ storageKey, initial, children, id }: { storageKey: string; initial: { x: number; y: number }; children: ReactNode; id?: string }) {
  const key = `csw:float:${storageKey}`;
  const [pos, setPos] = useState<{ x: number; y: number }>(() => {
    try { const r = localStorage.getItem(key); if (r) return JSON.parse(r); } catch { /* yo'q */ }
    return initial;
  });
  const box = useRef<HTMLDivElement | null>(null);
  const drag = useRef<{ dx: number; dy: number } | null>(null);
  const clamp = (x: number, y: number) => {
    const el = box.current, par = el?.parentElement;
    if (!el || !par) return { x, y };
    return { x: Math.max(0, Math.min(x, par.clientWidth - el.offsetWidth)), y: Math.max(0, Math.min(y, par.clientHeight - el.offsetHeight)) };
  };
  useEffect(() => { setPos((p) => clamp(p.x, p.y)); }, []);  // eslint-disable-line react-hooks/exhaustive-deps
  const down = (e: RPointerEvent) => {
    drag.current = { dx: e.clientX - pos.x, dy: e.clientY - pos.y };
    (e.target as HTMLElement).setPointerCapture(e.pointerId);
  };
  const move = (e: RPointerEvent) => { if (drag.current) setPos(clamp(e.clientX - drag.current.dx, e.clientY - drag.current.dy)); };
  const up = () => {
    if (!drag.current) return;
    drag.current = null;
    setPos((p) => { try { localStorage.setItem(key, JSON.stringify(p)); } catch { /* yopiq */ } return p; });
  };
  return (
    <Paper ref={box} elevation={8} id={id} data-float-panel sx={{ position: "absolute", left: pos.x, top: pos.y, zIndex: 1150, borderRadius: 3,
      display: "flex", alignItems: "center", gap: 0.75, p: 0.75, pl: 0.25 }}>
      <Box onPointerDown={down} onPointerMove={move} onPointerUp={up} data-drag-handle
        sx={{ cursor: "grab", display: "flex", alignItems: "center", alignSelf: "stretch", px: 0.25, touchAction: "none", color: "text.secondary",
          "&:active": { cursor: "grabbing" } }}>
        <DragIcon fontSize="small" />
      </Box>
      {children}
    </Paper>
  );
}
