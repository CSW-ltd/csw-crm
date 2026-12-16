import type { MessageKey } from "@/i18n/messages";

/** E2: xato xabarida «nima qilinayotgan edi» — so'rov yo'li va metodidan amal nomi (i18n kaliti). Birinchi mos kelgani olinadi. */
const OPS: [RegExp, MessageKey, string?][] = [
  [/^\/contracts\/existing\/import/, "op_ctr_import"],
  [/^\/contracts\/existing$/, "op_ctr_existing", "post"],
  [/^\/contracts\/\d+\/scan-upload/, "op_ctr_scan"],
  [/^\/contracts\/counterparty/, "op_ctr_counterparty"],
  [/^\/contracts\/lookup/, "op_ctr_lookup"],
  [/^\/contracts\/(check|\d+\/check)/, "op_ctr_check"],
  [/^\/contracts\/\d+\/document/, "op_ctr_document"],
  [/^\/contracts\/\d+\/(sign|review|review-ok|approve|return|send|mark-signed)/, "op_ctr_status"],
  [/^\/contracts\/\d+\/delete/, "op_delete"],
  [/^\/contracts\/(requests|branch)/, "op_ctr_request"],
  [/^\/contracts/, "op_ctr_save", "post|put|patch"],
  [/^\/registry/, "op_registry"],
  [/^\/customers/, "op_customer"],
  [/^\/auth\/login/, "op_login"],
  [/^\/gps\/schedule/, "op_schedule"],
  [/^\/gps\/drivers/, "op_drivers"],
  [/^\/gps\/firms/, "op_firms"],
  [/^\/gps\/vehicles\/\d+\/(passport|files)/, "op_passport"],
  [/^\/gps/, "op_gps"],
  [/^\/stats/, "op_stats"],
  [/^\/(users|head|admin\/users)/, "op_users"],
  [/^\/tariffs/, "op_tariffs"],
  [/^\/(appeals|requests|callcenter)/, "op_appeals"],
];

export function opKey(url: string | undefined, method: string | undefined): MessageKey {
  const path = (url ?? "").replace(/^\/api\/v1/, "").split("?")[0];
  const m = (method ?? "get").toLowerCase();
  for (const [re, key, methods] of OPS) if (re.test(path) && (!methods || methods.split("|").includes(m))) return key;
  return m === "get" ? "op_load" : m === "delete" ? "op_delete" : "op_save";
}

/** nginx client_max_body_size (deploy/app/nginx, frontend/nginx.conf): reestr — 40 MB, qolgani — 12 MB. */
export const bodyLimitMb = (url: string | undefined) => ((url ?? "").includes("/registry") ? 40 : 12);
