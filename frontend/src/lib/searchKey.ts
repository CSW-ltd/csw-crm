/** Qidiruv kaliti — backend `services/normalize.key` bilan bir xil: kirill va lotin yozuvi, tirnoq va registr farqi yo'qoladi. */
const CYR: Record<string, string> = {
  а: "a", б: "b", в: "v", г: "g", ғ: "g'", д: "d", е: "e", ё: "yo", ж: "j", з: "z", и: "i", й: "y", к: "k", қ: "q", л: "l", м: "m",
  н: "n", о: "o", п: "p", р: "r", с: "s", т: "t", у: "u", ў: "o'", ф: "f", х: "x", ҳ: "h", ц: "ts", ч: "ch", ш: "sh", щ: "sh",
  ъ: "", ы: "i", ь: "", э: "e", ю: "yu", я: "ya",
};
export const searchKey = (s: unknown) => String(s ?? "").toLowerCase().replace(/[а-яёўқғҳ]/g, (c) => CYR[c] ?? c)
  .replace(/[ʻ‘’`]/g, "'").replace(/["«»“”„()[\],.;:!?№#]/g, " ").replace(/\s+/g, " ").trim();
