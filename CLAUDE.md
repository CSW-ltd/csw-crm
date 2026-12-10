# CLAUDE.md — CSW Chiqindi CRM

Bu fayl Claude Code uchun: har sessiya boshida o'qiladi. Repo **ochiq (public)** — bu yerga parol, kalit, IP manzil, haqiqiy korxona/shaxs ma'lumoti yozilmaydi.

## Rollar va muloqot

- Claude — ishlab chiquvchi jamoa; foydalanuvchi — texnik rahbar (tech lead).
- Muloqot **o'zbek tilida (lotin)**.
- **Har o'zgarishdan oldin reja ko'rsatiladi va tasdiq olinadi** («ha», «boshlaymanmi» va h.k.). Tasdiqsiz kod yozilmaydi, commit/push qilinmaydi.
- Noaniq joylar **grill uslubida** so'raladi: qisqa variantli savollar, tavsiya etilgan variant birinchi va «(Tavsiya)» belgisi bilan.
- Har ishdan keyin **«Nimani sinash kerak»** ro'yxati chatda beriladi (raqamlangan, tekshirib bo'ladigan qadamlar).

## Filiallar (2026-11-20 dan) — faqat uchta, PR yo'q

Ish **faqat `dev`da** bajariladi. O'zgarishlar **`dev` → `master` → `prod`** tartibida o'tadi.

| Filial | Vazifasi | Kim/qachon yangilaydi |
|---|---|---|
| `dev` | barcha ish, `*.test.csw.uz` | Claude — reja tasdiqlangach, to'g'ridan push |
| `master` | testda sinalgan versiya | foydalanuvchi «master'ga o'tkaz» deganda: `dev` → `master` **faqat fast-forward** |
| `prod` | production, rol portallari `*.csw.uz` | foydalanuvchi «prod'ga chiqar» deganda: `master` → `prod` **faqat fast-forward** (aynan testda sinalgan commit va rasm) |

- Yangi feature/fix filiallar ochilmaydi, PR ochilmaydi. Rejalardagi «PR-A», «PR-B» — `dev`dagi bosqich nomlari.
- `master` va `prod`ga to'g'ridan commit yozilmaydi — faqat fast-forward. Force-push va o'chirish taqiqlangan (GitHub himoyasi).
- Jiddiy muammo: darhol `deploy/deploy.sh <oldingi_sha>` (rasmlar GHCR'da SHA bo'yicha, filiallarga tegilmaydi); baza kerak bo'lsa `restore.sh`. Keyin tuzatish yoki revert commit `dev`da qilinadi va `dev` → `master` → `prod` orqali o'tadi.
- Commit xabarlarida haqiqiy ma'lumot bo'yicha faqat umumiy sonlar (agregat) yoziladi.

## Maxfiylik qoidalari (buzilmaydi)

- Haqiqiy call-center Excel fayli (shaxsiy ma'lumot) va haqiqiy shartnoma namunalari (korxona/shaxs nomlari, STIR, hisob raqamlari) **hech qachon commit qilinmaydi** va repo papkasida saqlanmaydi. Testlar va namunalar — faqat sun'iy ma'lumot (`docs/samples/`).
- Commit xabarlari va hisobotlarda haqiqiy ma'lumot bo'yicha faqat umumiy sonlar (agregat) yoziladi.
- Shartnoma shablonlarida faqat placeholder va demo rekvizitlar.
- Test/demo server (`*.test.csw.uz`) ga haqiqiy ma'lumot yuklanmaydi.
- Demo parollari faqat test serverning `.env` idagi `DEMO_CREDENTIALS` da — kodda, README'da, i18n'da emas.
- Maxfiy SSH kalit va parollar so'ralmaydi va ulashilmaydi; `.env` commit qilinmaydi.

## Kechiktirilgan ishlar — boshlanmaydi

**OCR, yuz tanish (face recognition) va STIR orqali firma ma'lumotlarini aniqlash** — prod'da proyekt to'liq ishlay boshlagandan keyin (5-bosqichdan so'ng) va foydalanuvchi **«to'liq tugadi»** deganidan keyin boshlanadi. Undan keyin uchalasi ketma-ket bitta reja sifatida bajariladi.

## Stek

| Qism | Texnologiya |
|---|---|
| backend/ | Python 3.12, FastAPI, SQLAlchemy 2 (async) + Alembic, MySQL 8.4 (prod/lokal), SQLite (testlar), python-socketio, pydantic v2, MinIO/S3 |
| frontend/ | React 18 + TypeScript (Vite), MUI v6, Redux Toolkit, Axios, Socket.IO-client |

## Buyruqlar

```bash
# lokal (Docker): mysql, minio, api, web
cp .env.example .env            # bir marta, parollarni almashtiring
docker compose up -d --build
docker compose exec api python -m app.seed   # demo ma'lumot; loginlar/parollar .env DEMO_CREDENTIALS (JSON); --reset --yes — qayta yaratish
docker compose logs api --tail 50
# ilova: http://localhost:8080   API hujjati: http://localhost:8000/docs

# testlar
cd backend && pipenv install --dev && pipenv run pytest     # SQLite'da
cd frontend && yarn && yarn build                           # tsc typecheck + build
```

Muhim: testlar SQLite'da ishlaydi — MySQL'ga xos xatolar ko'rinmaydi. Baza/drayver bilan bog'liq o'zgarishdan keyin lokal Docker (MySQL) da ham login va asosiy sahifalarni tekshiring.

## Kod konvensiyalari

- **Migratsiyalar:** `backend/alembic/versions/NNNN_nom.py`, ketma-ket raqam (oxirgisi `0053_vehicle_origin`, keyingisi `0054_...`). SQLite uchun `batch_alter_table` ishlatiladi.
- **Rol rahbari (R1, qaror 2026-12-03):** `users.is_head` — o'sha rol + rahbar darajasi (`HEAD_ROLES`: gps, legal, operator, accountant); faqat admin belgilaydi, tuman yo'q, `access.scope` → barcha tumanlar, 2FA majburiy (`mfa_required`). R2a (2026-12-10): portallarda (gps, legal, operator, accountant) rahbarga «Boshqaruv» guruhi — «Xodimlar» (`/head/*`, `services/head_service.py`: faqat o'z roli oddiy xodimlari, yaratilgan xodim darhol faol, bloklash, tumanlar, parol, huquqlar — faqat rol shabloni ichida) va «O'zgarishlar jurnali» (`role_journal`); har amal admin Vaziyat paneliga `head_staff`. R2b (2026-12-10): «Funksiyalar» — rahbar o'z roli funksiyasini (`app/core/functions.py`: menyu bo'limi yoki asosiy amal, har biri API yo'llariga bog'langan; bo'lim yopilsa amallari ham) butun rolda yoki tanlangan tumanlarda yopadi, izoh majburiy (≥10) → `role_closures`; tekshiruv `deps.current_user` ichida (`services/closures.py`, so'rovdagi tuman: `district_id` yoki resursdan; aniqlanmasa — xodimning barcha tumanlari yopiq bo'lsa) → 403 `function_closed`; rahbar/admin'ga ta'sir qilmaydi; frontend `GET /auth/closed` + `useClosed` (menyu va tugmalarni yashirish); Vaziyat `head_function`. Yangi endpoint katalogdagi funksiyaga tegishli bo'lsa — `functions.py`ga qo'shiladi (test `test_function_routes_exist`). Keyingi: R2c sozlamalar + Respublika ko'rinishi + Statistika; admin → manager funksiyalarini yopish — alohida.
- **Huquqlar:** `backend/app/core/permissions.py` — modul/amal katalogi va rol shablonlari (`apply_template`); tekshiruv `actor.can("modul.amal")`, frontendda `useCan`.
- **i18n:** `frontend/src/i18n/messages.ts`, har kalit `[uz, ru, en]`. Yangi kalitlar `"  // backend xato kodlari\n"` markeridan oldinga qo'shiladi.
- **Xatolar:** backend mashina o'qiydigan xato kodlari qaytaradi (masalan `reason_required`), frontend ularni i18n orqali ko'rsatadi.
- **Vaziyat paneli:** muhim hodisalar `situation.add(...)` orqali; yangi tur qo'shilsa `SITUATION_KINDS` (frontend) va `KIND_UZ` (eksport) ham yangilanadi.
- Arxitektura: `api/v1/*` (router) → `services/*` (biznes qoidalar) → `repositories/*` (so'rovlar) → `models`.
- **GPS (qaror 2026-11-24, `docs/plans/gps-dispatch.md`):** SmartGPS/Wialon bilan faqat `gps-worker` konteyneri ishlaydi (`python -m app.gps_worker`, o'sha api rasmi, CPU/xotira chegarasi). `app/gps/` — faqat worker kodi; API SmartGPS'ga chiqmaydi, faqat bazaga belgi qo'yadi va natijani o'qiydi. `app/gps/client.py` faqat `READ_ONLY` buyruqlarni yuboradi — SmartGPS'da hech narsa o'zgartirilmaydi; token faqat o'qish (0x300), `GPS_ENC_KEY` bilan shifrlangan. Har ulanishda asosiy va zaxira token (`app/gps/tokens.py`): worker har soatda tekshiradi, o'lsa zaxiraga o'tadi, adminlarga ogohlantirish (`gps_token_dead` / `gps_token_down`); parol saqlanmaydi, GPS ulanishlari faqat admin'da (`dispatch.connect`). Jonli joylashuv (PR-C): worker har 60 s `core/search_items` (0x400, sessiya saqlanadi) → `vehicle_positions` + `vehicle_tracks` (6 oy); worker'da socket yo'q — API `_live_feed` har 15 s bazadan o'qib `vehicle:positions` ni `live:{tuman}` xonasiga yuboradi. МСП va konteynerlar (PR-E1): har tuman uchun SmartGPS'dagi alohida hisobot shablonlari (mahalla / МСП / konteyner / texnika — Windows agentidagi kabi), nomlari admin panelida (`gps_sources.settings`); worker shablon jadvallaridagi geozonalarni `gps_objects`ga yozadi (guruhi — SmartGPS geozona guruhi), jadvalda `work_schedule_objects`; tashriflar (H3, agent `e2e3f9b`, `app/gps/visits.py` + `services/gps/visits_view.py`): har 30 daqiqada «МСП tashrif» / «Konteyner tashrif» shablonlari mashinalar guruhi uchun → `gps_visits` (barcha tashriflar, kun 05:00–05:00, `gps_visit_days`), xizmat ≥ `visit_min_s` (120 s), 5 holat (reja — ish jadvali), Excel — kun / hafta / «Гуруҳлар текшируви» (SmartGPS guruhlari), `compare --msp`; mahalla guruhlari — GPS xodimining to'plamlari (`mahalla_groups`). MFY qamrovi (PR-E): worker har 5 daqiqada jadvaldagi mashinalar xabarlarini (`messages/load_interval`, yangi bo'lak) olib, agent qoidalari bilan (`app/gps/geometry.py` — agentdan aynan ko'chirilgan, o'zgartirilsa `python -m app.gps.compare` bilan agent kesh'iga solishtiriladi) `coverage_days` / `coverage_vehicles` / `object_visits`ga yozadi; kecha ertasi 10:05 da yakunlanadi; sozlamalar `app_settings.gps_coverage`. H2 (agent `e2e3f9b`): «hisoblandi» (`sticks.h`), «Кечаги якун» — oldingi hisoblangan kun boshqa haftada bo'lsa 0%, Excel — «Соатлик» (B texnika, C МФЙ, «Жами (туман)», ranglar) va haftalik varaqlar. Texnika hisoboti (PR-F, `app/gps/texnika.py` — agentdan aynan; H1 — agent `e2e3f9b`: tezlik oraliqlari 65–75 / 76–90 / 91+, Excel A–AD va 21 ustunli «Жами», admin/manager uchun barcha tumanlar bitta faylda; agent tavsifi repoda emas): smena + SmartGPS motochas/tezlik shablonlari (`report/exec_report`) → `vehicle_days`, turib qolgan kunlar `vehicle_idle`; har soatda 06:05–18:05. Ogohlantirishlar (PR-G1, `app/gps/alerts.py`): worker qamrov aylanishidan keyin `out_long` / `no_entry` / `cov_same`, jonli aylanishdan keyin `no_gps` → `gps_alerts` (`key` bilan takrorlanmaydi, «Ko'rdim» — GPS xodimi/admin); chegaralar `gps_coverage` (`alert_*`); Vaziyat paneliga faqat `gps_no_entry` va `gps_day_summary` (kuniga bir marta); API `_live_feed` o'zgarishda `gps:alerts` yuboradi. Poligon — admin ulanishda tanlaydi (`gps_sources.settings.poligon`), poligonga qatnov `out_long` bermaydi (`coverage_vehicles.segments`: in / pol / out / no). «GPS nazorat — bugun» (W4, `services/gps/today_view.py`, `GET /gps/today`, `components/gps/TodayWatch`): 4 KPI (hozirgi qamrov — oxirgi o'tgan nazorat soati, keyingi soatgacha vaqt; liniyada mashina; ochiq ogohlantirish; «Кечаги якун»), ogohlantirishlar, «Соатлик» lentasi (MFY × soat: ok / same / no_entry / wait — `hourly` qoidalari), jonli xarita; dispatch'da «Bugun» bo'limi, admin/manager'da «GPS nazorat» qatoridan (faqat o'qish; eski PR-G2 paneli olib tashlandi). «GPS nazorat» (PR-G3, `services/gps/compare_view.py`, `GET /gps/compare`): admin/manager panelidagi tab — tumanlar solishtiruvi (admin — hammasi, manager — o'z tumanlari). GPS xodimi bir nechta tumanli: asosiy `district_id` + `user_districts`, `district_id` so'rovda doirada tekshiriladi. Grafik (W3a, `services/gps/grafik.py`): ish jadvali + «Chiqmaydi» (`vehicle_day_off`, sabab majburiy), hafta lentasi (`/gps/schedule/week`), «Kecha fakt»; tahrir — faqat GPS xodimi (`Edit`), admin/manager — Qamrov kitobidagi «Grafik» tabida faqat ko'radi. G1: bugungi / o'tgan kunning saqlangan grafigini o'zgartirish — izoh majburiy (`schedule_change_reason`, ≥10 belgi; ertangi kunlar erkin), avtomatik xulosa bilan `schedule_changes`ga, Vaziyat `schedule_changed` + bildirishnoma — tuman manageri, GPS rol rahbari, admin. Qamrov KPI (2026-12-09, `services/gps/week_kpi.py`, `GET /gps/book/week-kpi[/{kpi}]`): doim joriy hafta (davr tanlovidan mustaqil) — MFY qamrovi %, biriktirilgan mahalla ichida / tashqarida vaqt (grafikdagi jismoniy kunlar), borilmagan konteyner / МСП (faqat grafikda rejadagilar, joylashuv bilan); eski tanlanadigan KPI kartalari o'rnida; KPI ro'yxatini foydalanuvchi belgilaydi. Mashinalar (qaror 2026-12-11, `services/gps/fleet.py`): tuman mashinalari = SmartGPS/Wialon akkauntining «Мониторинг» ro'yxati (token egasi ko'radigan barcha obyektlar; `monu` xossasi token orqali o'qilmaydi); sinxron davlat raqami bo'yicha bog'laydi, CRM'da yo'q obyektdan mashina yaratadi (`vehicles.origin=gps`, `gps_name`), ro'yxatdan chiqqan gps-mashina faolsizlanadi (qaytsa faollashadi), admin qo'shgani o'chirilmaydi; raqam boshqa tumanda band bo'lsa — ogohlantirish. «Mashinalar guruhi» ixtiyoriy (topilmasa — barcha obyektlar). Mahallalar (qaror 2026-12-11, `app/gps/mahallas.py`): sinxron ulanishdagi «mahalla» shablonidan mahalla ↔ tayoqcha ↔ chegarani tuzadi — agent `load_structure` / `pick_boundary` aynan (`unit_group_zones_pass` jadvallari, umumiy guruh tashlanadi, chegara ≥80% / nomi mos — 50%); yozish ZIP importi bilan umumiy `importer.apply_mahallas` (shablondan chiqqan mahalla — faolsiz). «Mening mashinalarim» (`GET /gps/vehicles`, `components/gps/MyVehicles`): dispatch menyusida va admin/manager «Mashinalar» tabida, doira — `access.scope` (viloyat → tuman filtri), holat onlayn / signal yo'q / bog'lanmagan / faolsiz. Testlar va test server — `app/gps/mock_server.py` (sun'iy ma'lumot). Haqiqiy shablon, guruh, akkaunt nomlari repoda emas — admin panelida, bazada.

## Muhim biznes qoidalari

- Shartnoma holatlari: draft → signed → approved / returned; `deleted` — arxiv (tugallanmagan shartnoma izoh bilan o'chiriladi, raqami bo'shatiladi, `archived_number`da saqlanadi).
- **Korxona = shartnoma kontragenti (qaror 2026-11-10):** korxona alohida yaratilmaydi — shartnoma ustasi STIR bilan boshlanadi (bazada bo'lsa o'sha korxona; amaldagi shartnomasi bo'lsa — qo'shimcha shartnoma taklifi; yo'q bo'lsa — rekvizitlardan yangi korxona, `/contracts/counterparty`). Joylashuv (koordinata, geofence, kadastr) ixtiyoriy, uni GPS oynasi to'ldiradi. Yangi korxona qo'ng'irog'i korxona yaratmaydi — murojaat legal'da «Yangi shartnomaga yo'naltirilgan», shartnoma raqam olganda yopiladi (`appeals.contract_id`).
- **Shartnoma shablonlari (B1, qaror 2026-12-07):** bazada (`contract_templates` — viloyat/ijrochi + tur `main`/`amendment`, `contract_template_versions` — bloklar JSON, `{kalit}` o'rinbosarlari), admin › Sozlamalar'da tahrir; **respublika bo'yicha yagona shablon (D1, 2026-12-08)** — viloyat shablonlari arxivda (faqat ularda qulflangan shartnomalar uchun, tahrirlanmaydi); «Saqlash» — yangi faol versiya. Imzoga yuborilganda / tasdiqda `contracts.template_version_id` qulflanadi, loyiha — faol versiya. `app/services/contract_templates.py` — faqat 1-versiya manbasi (0038), o'zgartirilmaydi; servis — `app/services/contract_tpl.py`.
- **Elektron jarayon (B2, qaror 2026-12-07):** yangi (flow) shartnoma: draft → `review` (buxgalter oldindan tekshiruvi, shablon versiyasi qulflanadi) → `ready` (ruxsat) → `sent` (legal Didox ID kiritadi) → Didox'da imzolandi → `signed` → buxgalter yakuniy `approved` / `returned`. Didox holatini API har `DIDOX_POLL_MIN` daqiqada o'qiydi (`app/didox/`, faqat o'qish; rad etilsa — `returned`); ijrochi akkauntlari admin › «Didox ulanishlari»da (parol `DIDOX_ENC_KEY` bilan shifrlangan). Haqiqiy Didox faqat prod (`DIDOX_MODE=live`), test serverda `mock`. Didox ulanmagan viloyatda legal «Kontragent imzoladi»ni qo'lda belgilaydi. Qog'oz imzo — istisno: sabab (`paper_reason`) + skan, to'g'ridan `signed`. Prod'dagi eski `signed` shartnomalar avvalgidek tasdiqlanadi. Statistika (B3): har bosqich davrda sanaladi (`stats_topics.STAGES`, ContractEvent bo'yicha; tuzilgan — imzolangan sana, tasdiqlangan — `approved_at`), qamrov — faqat `signed`/`approved` (jarayondagilar alohida), jonli — API `_live_feed` yangi ContractEvent'da `stats:changed` yuboradi (`services/stats_live.py`).
- **Ro'yxatlar (D1):** sahifada doim 10 ta (`components/Pager` — `Pager` server uchun, `usePaged`/`Paged` mijoz uchun); fayl yuklash — `components/DropZone` (bosish yoki sudrab tashlash). Korxonada ixtiyoriy `brand` — shartnomada `customer_name` ichida qavsda.
- `source`: flow / manual / import. Mavjud (manual/import) shartnomada qo'lda narx faqat `customers.existing_price` huquqi bilan va tarifdan farq qilsa — sabab majburiy.
- **Joylashuvni faqat GPS tasdiqlaydi (2026-11-11; L — 2026-12-10):** legal shartnoma ustasida faqat nuqta kiritadi (ixtiyoriy: xaritani bosish yoki koordinata / xarita havolasi, `MapEditor pointOnly`; yuborilgan geofence e'tiborsiz, nuqta ko'chsa eski chegara o'chadi) → «kutilmoqda»; chegarani (poligon / radius) faqat GPS chizadi. GPS «Joylashuvni tasdiqlash» — chapda navbat (eng uzoq kutayotgani yuqorida, `GET /gps/locations` → `items` + `confirmed_today`), o'ngda tuman xaritasi (boshqa kutilayotgan nuqtalar sariq), «Tasdiqlash va keyingisi»; legal nuqtasi / kadastri o'zgarsa izoh majburiy → Vaziyat paneli `location_changed` + legal'ga bildirishnoma `notifications`; legal ustada natijani ko'radi (`GET /customers/{id}/location`). Haydovchi tashrifi faqat ogohlantiradi; tasdiqlangan joyda tashrif geofence (poligon yoki radius) bo'yicha tekshiriladi. Xarita — Leaflet + OSM/Esri (`components/MapEditor`, lazy).
- Hisob-kitob (billing): flow shartnomalar buyurtma varaqasi yopilgan kundagi **tarif** bo'yicha. **Qaror (2026-11-06):** mavjud (manual/import) shartnomalar muddati (`valid_to`) tugaguncha shartnomadagi **eski (qo'lda) narx** bo'yicha hisoblanadi — 3-bosqich PR'ida amalga oshiriladi.

## Infratuzilma (umumiy)

- Prod: UzCloud (Toshkent), domen `csw.uz` (Airnet, 2027-11-09 gacha; DNS'da wildcard `*.csw.uz`, DNS API yo'q → Let's Encrypt faqat HTTP-01, nomlar ro'yxati bilan — `deploy/app/certs.sh`).
- **Portallar (qaror 2026-11-09): har rol o'z subdomenida, bitta ilova.** `csw.uz`/`www` — landing; `admin.csw.uz` — `admin-allow.conf` (faqat serverda; 2026-11-11 dan `allow all`, ofis IP o'zgaruvchan; admin 2FA — TOTP, prod'da majburiy, `TOTP_ENC_KEY`, `app/services/mfa_service.py`); 1-bosqich: `manager`, `legal`, `account` (buxgalter), `dispatch` (GPS xodimi, rol `gps`), `driver` (qaror 2026-11-23); keyin: `billing` (yangi rol), `call` (operator), `hr` (yangi rol); kelajak, alohida tizim: `mine.csw.uz`, `mine.tpp.csw.uz`. Test: `*.test.csw.uz` → csw-test. Backend `ROLE_HOSTS` (`app/core/portals.py`: boshqa rol — `wrong_portal`, ro'yxatda yo'q host — `unknown_portal`; login/refresh/`current_user`/socket tekshiradi), cookie host-only, edge nginx faqat `.env`dagi nomlarni ochadi (qolgani 444 / TLS rad). Yangi portal: `.env` (`PORTAL_HOSTS`, `ROLE_HOSTS`, `CORS_ORIGINS`) + `./certs.sh`.
- Deploy: GitHub Actions `dev` push'ida rasmlarni GHCR'ga chiqaradi (prod'da qayta yig'ilmaydi) (public, tag = commit SHA); serverda qo'lda `deploy/deploy.sh <sha>` — avval test, keyin aynan o'sha rasm prod'ga. Actions'da SSH kalit yo'q.
- 3 server bitta VPC'da: **csw-app** (nginx + api + web, yagona ochiq IP), **csw-db** (MySQL, faqat app tarmog'idan), **csw-test** (ochiq IP'siz; `*.test.csw.uz` csw-app nginx orqali proksi qilinadi; prod bazaga ulana olmaydi). Hammasida Ubuntu 24.04, faqat kalit bilan SSH, ufw, fail2ban, Docker.
- Fayllar: UzCloud S3 (endpoint `s3.uzcstorage.uz`, region `default`); omborlar `csw-prod` (bucket `csw-files-<CRN>`, versioning) va `csw-backup` (`csw-backups-<CRN>`) — UzCloud bucket nomiga mijoz raqamini qo'shadi. Shartnomalar va PDF'lar umrbod saqlanadi (avto-o'chirish yo'q). Lokal ishlab chiqishda MinIO (`cgr.dev/chainguard/minio` — `minio/minio` Docker Hub'dan olib tashlangan).
- IP manzillar, kirish buyruqlari va to'lov tafsilotlari — repoda emas, foydalanuvchining shaxsiy hujjatlarida.

## Ish tartibi (2026-11-06 da kelishilgan)

1–4 bajarildi va `dev`da: prod'ga tayyorlik (deploy/, GHCR, `ACTIVE_ROLES`, `app.bootstrap`, health, age zaxira), Render demo olib tashlandi,
billing (mavjud shartnoma eski narxda), demo loginlari (`DEMO_CREDENTIALS`, 7 ta `csw.*`, `seed --reset --yes`).
5. **Portallar (subdomenlar)** — avval shu, keyin **prod'ga chiqish** (`dev` → `master` → `prod`) va tuman xodimlariga tarqatish (qaror 2026-11-09). Keyin — OCR, yuz tanish, STIR.
6. **Angor pilot (qaror 2026-11-23):** prod avval bitta tuman — Angor — misolida barcha rollar (admin 2FA bilan, manager, legal, buxgalter, GPS xodimi, haydovchi) bilan ishga tushadi; boshqa tumanlar birma-bir `deploy/README.md` «Yangi tuman ochish» bo'yicha (kod o'zgarmaydi). GPS PR-B..G parallel, Angor'da sinaladi.

- Keyinroq: bitta STIR ostida bosh korxona guruhlash; xaritadagi takror nuqtalar tekshiruvi; maktab/bog'chalar (hududiy boshqarma orqali); printer agenti; haydovchilar uchun Telegram bot; o'z GPS monitoringi; jismoniy abonentlar; 1C o'rniga o'z buxgalteriyasi; Didox/Soliq e-faktura; qo'shimcha kelishuvlar; edo.ijro.uz muqobili — ichki hujjat aylanishi.
