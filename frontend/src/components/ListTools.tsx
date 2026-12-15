/** Ro'yxat jadvallari uchun umumiy vositalar (qaror 2026-12-15): ustun bo'yicha tartiblash (asc → desc → boshlang'ich) va qidiruv.
 *  - server sahifalaydigan jadval: `useSort` + `SortLabel`, so'rovga `sortQuery(sort)` qo'shiladi (butun ro'yxat tartiblanadi);
 *  - mijozda to'liq turgan jadval: `useList(items, { cols, text })` — qidiruv, tartib va sahifalash birga. */
import { type ReactNode, useMemo, useState } from "react";
import { InputAdornment, TableSortLabel, TextField, type SxProps, type Theme } from "@mui/material";
import SearchIcon from "@mui/icons-material/Search";
import { useI18n } from "@/i18n/I18nContext";
import { searchKey } from "@/lib/searchKey";
import { usePaged } from "./Pager";

export type Sort = { key: string; desc: boolean } | null;
export type SortState = { sort: Sort; toggle: (key: string) => void };

export function useSort(init: Sort = null): SortState {
  const [sort, setSort] = useState<Sort>(init);
  const toggle = (key: string) => setSort((s) => (s?.key !== key ? { key, desc: false } : s.desc ? null : { key, desc: true }));
  return { sort, toggle };
}
export const sortQuery = (s: Sort) => (s ? { sort: s.key, desc: s.desc || undefined } : {});

/** Sarlavha katagi ichiga qo'yiladi (TableCell ham, XTh ham): bosilsa — tartib almashadi. */
export function SortLabel({ s, k, children }: { s: SortState; k: string; children: ReactNode }) {
  const on = s.sort?.key === k;
  return <TableSortLabel data-sort={k} active={on} direction={on && s.sort!.desc ? "desc" : "asc"} onClick={() => s.toggle(k)}>{children}</TableSortLabel>;
}

export function SearchBox({ value, onChange, id, placeholder, sx }: { value: string; onChange: (v: string) => void; id?: string; placeholder?: string;
  sx?: SxProps<Theme> }) {
  const { t } = useI18n();
  return <TextField size="small" id={id} value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder ?? t("search")}
    sx={{ minWidth: 240, ...(sx as object) }} InputProps={{ startAdornment: <InputAdornment position="start"><SearchIcon fontSize="small" /></InputAdornment> }} />;
}

type Val = string | number | boolean | null | undefined;
export function sortRows<T>(rows: T[], sort: Sort, cols: Record<string, (r: T) => Val>): T[] {
  const f = sort && cols[sort.key];
  if (!f) return rows;
  const sign = sort.desc ? -1 : 1;
  return [...rows].sort((a, b) => {
    const p = f(a), q = f(b);
    const pe = p == null || p === "", qe = q == null || q === "";
    if (pe || qe) return pe && qe ? 0 : pe ? 1 : -1;  // bo'sh qiymat — doim oxirida
    return sign * (typeof p === "string" && typeof q === "string" ? p.localeCompare(q, "ru", { numeric: true, sensitivity: "base" }) : Number(p) - Number(q));
  });
}

/** Mijozdagi ro'yxat: `text(r)` — qidiriladigan maydonlar; har so'z topilishi kerak. `reset` — tashqi filtr o'zgarsa 1-sahifa. */
export function useList<T>(items: T[] | null | undefined, { cols, text, init, reset, searchId }: {
  cols: Record<string, (r: T) => Val>; text?: (r: T) => Val[]; init?: Sort; reset?: unknown; searchId?: string }) {
  const s = useSort(init);
  const [q, setQ] = useState("");
  const key = searchKey(q);
  const shown = useMemo(() => {
    const all = items ?? [];
    const words = key.split(" ").filter(Boolean);
    const found = !words.length || !text ? all : all.filter((r) => { const h = text(r).map(searchKey).join(" "); return words.every((w) => h.includes(w)); });
    return sortRows(found, s.sort, cols);
  }, [items, key, s.sort]); // eslint-disable-line react-hooks/exhaustive-deps
  const pg = usePaged(shown, `${key}|${s.sort?.key}|${s.sort?.desc}|${String(reset ?? "")}`);
  return { ...pg, s, q, shown, search: <SearchBox id={searchId} value={q} onChange={setQ} /> };
}
