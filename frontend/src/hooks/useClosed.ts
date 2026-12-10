/** R2b: rol rahbari yopgan funksiyalar (oddiy xodim uchun). Server baribir 403 beradi — bu faqat menyu va tugmalarni yashirish uchun. */
import { useCallback, useEffect, useState } from "react";
import { authApi } from "@/api/endpoints";
import { useAppSelector } from "@/store";
import type { ClosedMap } from "@/types";

let cache: { uid: number; at: number; p: Promise<ClosedMap> } | null = null;

export function useClosed() {
  const user = useAppSelector((s) => s.auth.user);
  const [map, setMap] = useState<ClosedMap>({});
  const skip = !user || user.role === "admin" || !!user.is_head;
  useEffect(() => {
    if (skip || !user) { setMap({}); return; }
    if (!cache || cache.uid !== user.id || Date.now() - cache.at > 30_000) cache = { uid: user.id, at: Date.now(), p: authApi.closed() };
    let live = true;
    cache.p.then((m) => live && setMap(m)).catch(() => undefined);
    return () => { live = false; };
  }, [skip, user]);
  const mine = user?.district_ids?.length ? user.district_ids : user?.district_id ? [user.district_id] : [];
  /** Yopiq bo'lsa — rahbar izohi, ochiq bo'lsa null. Tuman berilmasa: butun rolda yoki xodimning barcha tumanlarida yopiq bo'lsa. */
  return useCallback((fn: string, district?: number | null): string | null => {
    const c = map[fn];
    if (!c) return null;
    if (c.all) return c.reason;
    if (district != null) return c.districts.includes(district) ? c.reason : null;
    return mine.length && mine.every((d) => c.districts.includes(d)) ? c.reason : null;
  }, [map, mine.join(",")]);  // eslint-disable-line react-hooks/exhaustive-deps
}
