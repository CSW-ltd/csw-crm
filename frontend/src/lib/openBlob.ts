/** Yopiq ombordagi faylni yangi oynada ko'rsatadi: oyna darhol ochiladi (brauzer bloklamasligi uchun), fayl kelgach to'ldiriladi. */
export async function openBlob(get: () => Promise<Blob>) {
  const w = window.open("", "_blank");
  try {
    const url = URL.createObjectURL(await get());
    if (w) w.location.href = url; else window.location.assign(url);
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (e) { w?.close(); throw e; }
}
