import { type ReactNode, useEffect, useMemo, useState } from "react";
import { TablePagination } from "@mui/material";

/** D1 (qaror 2026-12-08): barcha ro'yxatlarda sahifada doim 10 ta qator. */
export const PAGE = 10;

/** Sahifalash paneli (server yoki mijoz tomonidagi ro'yxat uchun). 10 tadan oshmasa ko'rinmaydi. */
export function Pager({ total, page, onPage, id }: { total: number; page: number; onPage: (p: number) => void; id?: string }) {
  if (total <= PAGE && page === 0) return null;
  return <TablePagination component="div" id={id} count={total} page={Math.min(page, Math.max(0, Math.ceil(total / PAGE) - 1))} rowsPerPage={PAGE}
    rowsPerPageOptions={[]} onPageChange={(_, p) => onPage(p)} showFirstButton showLastButton
    labelDisplayedRows={({ from, to, count }) => `${from}–${to} / ${count}`} />;
}

/** Mijoz tomonidagi ro'yxat: 10 tadan bo'lak + panel. `reset` o'zgarsa 1-sahifaga qaytadi. */
export function usePaged<T>(items: T[] | null | undefined, reset?: unknown) {
  const [page, setPage] = useState(0);
  const all = items ?? [];
  useEffect(() => setPage(0), [reset ?? all.length]);
  const last = Math.max(0, Math.ceil(all.length / PAGE) - 1);
  const p = Math.min(page, last);
  const rows = useMemo(() => all.slice(p * PAGE, p * PAGE + PAGE), [all, p]);
  return { rows, page: p, setPage, pager: <Pager total={all.length} page={p} onPage={setPage} /> };
}

/** Hook ishlatib bo'lmaydigan joylar uchun (shartli qaytishlardan keyin): `children(rows)` + panel. `off` — sahifalamasdan. */
export function Paged<T>({ items, off, children }: { items: T[]; off?: boolean; children: (rows: T[]) => ReactNode }) {
  const pg = usePaged(items);
  return <>{children(off ? items : pg.rows)}{!off && pg.pager}</>;
}
