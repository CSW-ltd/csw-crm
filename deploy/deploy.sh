#!/usr/bin/env bash
# Relizni serverda yangilash: fayllar (git) + rasmlar (GHCR, tag = commit SHA) + edge nginx — hammasi AYNAN bitta commitda.
#   cd /opt/csw/deploy/test && ../deploy.sh <sha>     # avval test   (SHA origin/dev tarixida bo'lishi shart)
#   cd /opt/csw/deploy/app  && ../deploy.sh <sha>     # keyin prod   (SHA origin/prod tarixida bo'lishi shart)
#   ../deploy.sh --rollback                           # oldingi tag'ga (fayllar ham o'sha commitga) qaytish
#
# Tartib (D, 2026-12-12):
#  1. git fetch; SHA filial tarixidami; serverda kuzatiladigan fayllar qo'lda o'zgartirilmaganmi (bo'lsa — to'xtaydi);
#     `git checkout --detach <sha>` va skriptning YANGI versiyasi qayta ishga tushadi.
#  2. edge (faqat deploy/app): nginx shablonlari / admin-allow.conf o'zgargan bo'lsa — avval vaqtinchalik konteynerda `nginx -t`;
#     xato bo'lsa fayllar qaytariladi, ishlab turgan saytga tegilmaydi.
#  3. api + web rasmlari, `up -d`, health; o'tmasa — oldingi rasm VA oldingi fayllar.
#  4. edge o'zgargan bo'lsa — `up -d --force-recreate edge` (2–3 s) va `nginx -t`.
# Migratsiyalar faqat oldinga ishlaydi: migratsiyali relizdan oldin csw-db'da `sudo systemctl start csw-backup`.
set -euo pipefail

[[ -f compose.yml ]] || { echo "compose.yml topilmadi — deploy/app yoki deploy/test papkasida ishga tushiring" >&2; exit 2; }
[[ -f .env ]] || { echo ".env topilmadi (.env.example'dan nusxa oling)" >&2; exit 2; }

TAG_FILE=.image-tag
PREV_FILE=.image-tag.prev
EDGE_FILE=.edge-hash
current=$(cat "$TAG_FILE" 2>/dev/null || true)
env_name=$(basename "$PWD")
case "$env_name" in
  app) branch=prod ;;
  test) branch=dev ;;
  *) echo "Faqat deploy/app (prod) yoki deploy/test papkasida ishga tushiring" >&2; exit 2 ;;
esac
repo=$(git -C "$(dirname "${BASH_SOURCE[0]}")" rev-parse --show-toplevel)
git_() { git -C "$repo" "$@"; }

if [[ "${1:-}" == "--rollback" ]]; then
  new=$(cat "$PREV_FILE" 2>/dev/null || true)
  [[ -n "$new" ]] || { echo "Oldingi tag yo'q" >&2; exit 2; }
elif [[ "${1:-}" =~ ^[0-9a-f]{7,40}$ ]]; then
  new=$1
else
  echo "Foydalanish: $0 <commit-sha> | --rollback" >&2; exit 2
fi
if [[ ${#new} -ne 40 ]]; then
  echo "To'liq 40 belgili SHA kerak (GHCR tag'i to'liq SHA): git rev-parse $new" >&2; exit 2
fi

# ---------- 1. fayllar ----------
if [[ "${CSW_DEPLOY_SYNCED:-}" != "$new" ]]; then
  dirty=$(git_ status --porcelain --untracked-files=no)
  if [[ -n "$dirty" ]]; then
    echo "✗ Serverda kuzatiladigan fayllar qo'lda o'zgartirilgan — deploy to'xtatildi (hech narsa o'zgarmadi):" >&2
    echo "$dirty" >&2
    echo "  Ko'rish: git -C $repo diff   |   bekor qilish: git -C $repo checkout -- <fayl>" >&2
    exit 2
  fi
  git_ fetch --quiet origin
  git_ cat-file -e "$new^{commit}" 2>/dev/null || { echo "✗ $new commiti topilmadi (git fetch'dan keyin ham)" >&2; exit 2; }
  if ! git_ merge-base --is-ancestor "$new" "origin/$branch"; then
    echo "✗ $new origin/$branch tarixida yo'q — $env_name serverga faqat $branch'dagi commit chiqadi" >&2; exit 2
  fi
  old_head=$(git_ rev-parse HEAD)
  if [[ "$old_head" != "$new" ]]; then
    git_ -c advice.detachedHead=false checkout --quiet --detach "$new"
  fi
  echo "→ fayllar: ${old_head:0:7} → ${new:0:7}"
  # yangi versiya (deploy.sh ham o'zgargan bo'lishi mumkin) — qolgan qadamlar shu bilan
  CSW_DEPLOY_SYNCED="$new" CSW_DEPLOY_OLD_HEAD="$old_head" exec bash "$repo/deploy/deploy.sh" "$new"
fi
old_head=${CSW_DEPLOY_OLD_HEAD:-$new}

restore_files() {
  if [[ "$old_head" != "$new" ]]; then
    git_ -c advice.detachedHead=false checkout --quiet --detach "$old_head" && echo "→ fayllar qaytarildi: ${old_head:0:7}" >&2
  fi
}

compose() { IMAGE_TAG="$1" docker compose "${@:2}"; }

# ---------- 2. edge: sinov ----------
edge_hash=""
edge_changed=0
if compose "$new" config --services 2>/dev/null | grep -qx edge; then
  edge_hash=$( (cat nginx/templates/* admin-allow.conf 2>/dev/null) | sha256sum | cut -d' ' -f1)
  if [[ "$edge_hash" != "$(cat "$EDGE_FILE" 2>/dev/null || true)" ]]; then
    edge_changed=1
    echo "→ edge nginx sozlamasi o'zgargan — sinov (vaqtinchalik konteyner, sayt to'xtamaydi)"
    if ! compose "$new" run --rm --no-deps -T edge nginx -t; then
      echo "✗ yangi nginx sozlamasi xato — deploy to'xtatildi, ishlab turgan edge'ga tegilmadi" >&2
      restore_files
      exit 1
    fi
  fi
fi

health() {
  local tag=$1
  for _ in $(seq 1 30); do
    if compose "$tag" exec -T api python -c \
      "import json,urllib.request as u; d=json.load(u.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)); assert d['status']=='ok'" \
      >/dev/null 2>&1; then
      return 0
    fi
    sleep 3
  done
  return 1
}

# ---------- 3. rasmlar ----------
echo "→ $new rasmlari tortilmoqda"
compose "$new" pull api web
echo "→ ishga tushirilmoqda (eski: ${current:-—})"
compose "$new" up -d --remove-orphans || echo "⚠ up to'liq tugamadi — health tekshirilmoqda" >&2

if ! health "$new"; then
  echo "✗ health tekshiruvi o'tmadi. Loglar:" >&2
  compose "$new" logs api --tail 50 >&2 || true
  restore_files
  if [[ -n "$current" ]]; then
    echo "→ $current ga qaytarilmoqda (migratsiyalar qaytmaydi — kerak bo'lsa restore.sh)" >&2
    compose "$current" up -d --remove-orphans
  fi
  exit 1
fi
[[ -n "$current" && "$current" != "$new" ]] && echo "$current" > "$PREV_FILE"
echo "$new" > "$TAG_FILE"

# ---------- 4. edge: qo'llash ----------
if [[ "$edge_changed" == 1 ]]; then
  echo "→ edge nginx qayta yaratilmoqda (2–3 s)"
  compose "$new" up -d --no-deps --force-recreate edge
  ok=0
  for _ in $(seq 1 10); do
    if compose "$new" exec -T edge nginx -t >/dev/null 2>&1; then ok=1; break; fi
    sleep 2
  done
  if [[ "$ok" == 1 ]]; then
    echo "$edge_hash" > "$EDGE_FILE"
    echo "✓ edge yangi sozlamada"
  else
    echo "✗ edge ishga tushmadi — tekshiring: ../dc logs edge --tail 30" >&2
    exit 1
  fi
fi

echo "✓ $new ishlayapti: $(compose "$new" exec -T api python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8000/api/v1/health').read().decode())")"

# ---------- 5. test ssenariylari (faqat deploy/test): sun'iy sinov ma'lumoti — yo'g'i qo'shiladi, mavjudiga tegilmaydi ----------
if [[ "$env_name" == test ]]; then
  echo "→ test ssenariylari (python -m app.scenarios --all)"
  compose "$new" exec -T api python -m app.scenarios --all || echo "⚠ ssenariylar to'liq bajarilmadi — deploy o'z joyida; qo'lda: ../dc exec -T api python -m app.scenarios --all" >&2
fi
docker image prune -f >/dev/null
