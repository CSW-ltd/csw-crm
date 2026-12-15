import { type ReactNode, useCallback, useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { TablePagination } from "@mui/material";
import { useI18n } from "@/i18n/I18nContext";

/** Sahifadagi qatorlar soni (qaror 2026-12-15): 10 / 30 / 50 — foydalanuvchi tanlaydi, barcha ro'yxatlarga umumiy,
 *  shu brauzerda eslab qolinadi (localStorage). Boshlang'ich — 10. */
export const PAGE_SIZES = [10, 30, 50];
const KEY = "csw:page-size";
const subs = new Set<() => void>();
let current: number | null = null;
const read = () => {
  if (current == null) {
    let v = 0;
    try { v = Number(localStorage.getItem(KEY)); } catch { /* xotira yopiq */ }
    current = PAGE_SIZES.includes(v) ? v : PAGE_SIZES[0];
  }
  return current;
};
const subscribe = (f: () => void) => { subs.add(f); return () => { subs.delete(f); }; };
function setPageSize(v: number) {
  current = v;
  try { localStorage.setItem(KEY, String(v)); } catch { /* xotira yopiq */ }
  subs.forEach((f) => f());
}
/** Server sahifalaydigan ro'yxat uchun: `limit: size, offset: page * size`. */
export const usePageSize = () => useSyncExternalStore(subscribe, read);

/** Sahifalash paneli (server yoki mijoz tomonidagi ro'yxat uchun). Eng kichik sahifadan (10) oshmasa ko'rinmaydi. */
export function Pager({ total, page, onPage, id }: { total: number; page: number; onPage: (p: number) => void; id?: string }) {
  const { t } = useI18n();
  const size = usePageSize();
  const last = Math.max(0, Math.ceil(total / size) - 1);
  // Qatorlar soni o'zgardi yoki ro'yxat qisqardi — mavjud bo'lmagan sahifada qolib ketmasin
  useEffect(() => { if (page > last) onPage(last); }, [page, last]); // eslint-disable-line react-hooks/exhaustive-deps
  if (total <= PAGE_SIZES[0]) return null;
  return <TablePagination component="div" id={id} count={total} page={Math.min(page, last)} rowsPerPage={size}
    rowsPerPageOptions={PAGE_SIZES} labelRowsPerPage={t("rows_per_page")}
    onRowsPerPageChange={(e) => { onPage(0); setPageSize(Number(e.target.value)); }}
    onPageChange={(_, p) => onPage(p)} showFirstButton showLastButton
    labelDisplayedRows={({ from, to, count }) => `${from}–${to} / ${count}`} />;
}

/** Mijoz tomonidagi ro'yxat: sahifa bo'lagi + panel. `reset` o'zgarsa 1-sahifaga qaytadi. */
export function usePaged<T>(items: T[] | null | undefined, reset?: unknown) {
  const size = usePageSize();
  const [page, setPage] = useState(0);
  const all = useMemo(() => items ?? [], [items]);
  useEffect(() => setPage(0), [reset ?? all.length]);
  const p = Math.min(page, Math.max(0, Math.ceil(all.length / size) - 1));
  const rows = useMemo(() => all.slice(p * size, p * size + size), [all, p, size]);
  const go = useCallback((n: number) => setPage(n), []);
  return { rows, page: p, setPage, pager: <Pager total={all.length} page={p} onPage={go} /> };
}

/** Hook ishlatib bo'lmaydigan joylar uchun (shartli qaytishlardan keyin): `children(rows)` + panel. `off` — sahifalamasdan. */
export function Paged<T>({ items, off, children }: { items: T[]; off?: boolean; children: (rows: T[]) => ReactNode }) {
  const pg = usePaged(items);
  return <>{children(off ? items : pg.rows)}{!off && pg.pager}</>;
}
