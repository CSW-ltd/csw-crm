/** S7: gorizontal qator — elementni sichqoncha (yoki barmoq) bilan bosib turib chapga / o'ngga sudrab joyini almashtirish.
 * 5 px dan kam surilsa — oddiy bosish (onClick ishlaydi). Qo'yib yuborilganda onReorder(yangi tartib). Kutubxonasiz, pointer hodisalari. */
import { useRef, useState, type ReactNode } from "react";
import { Box, type SxProps, type Theme } from "@mui/material";

export function DragRow<K extends string>({ keys, render, onReorder, sx, id, title }: {
  keys: K[]; render: (k: K, dragging: boolean) => ReactNode; onReorder: (keys: K[]) => void; sx?: SxProps<Theme>; id?: string; title?: string }) {
  const [live, setLive] = useState<K[] | null>(null);   // sudralayotgandagi vaqtincha tartib
  const [drag, setDrag] = useState<K | null>(null);
  const [dx, setDx] = useState(0);
  const st = useRef<{ k: K; x0: number; moved: boolean; base: number } | null>(null);
  const els = useRef(new Map<K, HTMLElement>());
  const justDragged = useRef(false);
  const order = live ?? keys;

  const down = (k: K) => (e: React.PointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    st.current = { k, x0: e.clientX, moved: false, base: 0 };
  };
  const move = (e: React.PointerEvent<HTMLElement>) => {
    const s = st.current;
    if (!s) return;
    if (!s.moved) {
      if (Math.abs(e.clientX - s.x0) < 5) return;
      s.moved = true;
      e.currentTarget.setPointerCapture(e.pointerId);
      setDrag(s.k); setLive(keys);
    }
    // qaysi qo'shni elementning o'rtasidan o'tdi — o'sha joyga ko'chiradi
    const cur = (live ?? keys).filter((k) => k !== s.k);
    let at = cur.length;
    for (let i = 0; i < cur.length; i++) {
      const r = els.current.get(cur[i])?.getBoundingClientRect();
      if (r && e.clientX < r.left + r.width / 2) { at = i; break; }
    }
    const next = [...cur.slice(0, at), s.k, ...cur.slice(at)];
    const el = els.current.get(s.k);
    if (next.join() !== (live ?? keys).join()) {
      const before = el?.getBoundingClientRect().left ?? 0;
      setLive(next);
      requestAnimationFrame(() => { const after = els.current.get(s.k)?.getBoundingClientRect().left ?? 0; s.base += after - before; });
    }
    setDx(e.clientX - s.x0 - s.base);
  };
  const up = (e: React.PointerEvent<HTMLElement>) => {
    const s = st.current;
    st.current = null;
    if (!s?.moved) return;
    e.preventDefault();
    justDragged.current = true;
    window.setTimeout(() => { justDragged.current = false; }, 0);
    const fin = live ?? keys;
    setDrag(null); setLive(null); setDx(0);
    if (fin.join() !== keys.join()) onReorder(fin);
  };
  // sudralgandan keyin brauzer yuboradigan «click» mavzuni o'zgartirmasin
  const clickCapture = (e: React.MouseEvent) => { if (justDragged.current) { e.stopPropagation(); e.preventDefault(); } };

  return <Box id={id} title={title} sx={{ display: "flex", touchAction: "pan-y", userSelect: drag ? "none" : undefined, ...(sx as object) }}
    onPointerMove={move} onPointerUp={up} onPointerCancel={up} onClickCapture={clickCapture}>
    {order.map((k) => <Box key={k} ref={(el: HTMLElement | null) => { if (el) els.current.set(k, el); else els.current.delete(k); }}
      onPointerDown={down(k)} data-drag={k}
      sx={{ flex: "0 0 auto", position: "relative", zIndex: drag === k ? 2 : 1, cursor: drag === k ? "grabbing" : "grab",
        transform: drag === k ? `translateX(${dx}px) scale(1.04)` : undefined, transition: drag === k ? "none" : "transform .15s",
        filter: drag === k ? "drop-shadow(0 4px 10px rgba(0,0,0,.35))" : undefined }}>
      {render(k, drag === k)}
    </Box>)}
  </Box>;
}
