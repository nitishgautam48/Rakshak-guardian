# Rakshak Guardian — Project Plan (handoff spec)

Project name: **Rakshak Guardian** (repo slug `rakshak-guardian`). The golden hour is the core idea, not the name.
Owner: Nitish Gautam (GitHub `nitishgautam48`). Base repo: `nitishgautam48/suraksha-ai`.
Last updated: 5 Dec 2026 (decisions from the plan review added; see §16).

---

## 1. Hackathon requirements (Code Relay 5.0 · Web2 · AI for Bharat)

**Brief:** "Build AI for the last user in the line" — someone on a basic phone, a weak network, a
different language, or who needs an assisted mode. Any stack. TrueForge optional (we are not using it).

**Sub-track:** FinTech & Financial Inclusion (examples: first-time credit guide, fraud triage agent,
micro-insurance claims desk, UPI scam-warning companion). We cover fraud triage + scam warning.

**Pillars:** address ≥4 of 6; Privacy & Consent is compulsory. For each: where in the journey it applies
and why the solution fails without it. A name-drop scores zero.
1. Privacy & Consent — data collected and why, how consent is taken and withdrawn, who sees what
2. Inclusive Access — low literacy, other languages, disability, assisted mode
3. Low-bandwidth & Offline — basic phone + weak network, sync without losing a request
4. Interoperability — other systems via APIs instead of asking the user for papers
5. Auditability & Human Oversight — decision record, user status view, human approval before irreversible action
6. Scale & Operations — peak-day load, running cost, first-district rollout

**Judging (100 + up to 10 prototype bonus):** Problem & user fit 20 · Pillar depth 25 ·
Exception & failure design 20 (also the tie-breaker) · Architecture & feasibility 15 · UX 15 · Clarity 5.

**Not accepted:** generic Q&A chatbots, chat-with-PDF, plain RAG, resume screeners, study buddies,
apps that only put an existing form online (unless the process is clearly redesigned).

**Rules:** no paid tools/keys in Round 1; free tier / open-source / local models OK; synthetic,
anonymized or open data only; never commit API keys.

**Round 1 deliverables (Prototype tier):**
- Pitch deck PDF (official template, max 10 slides, max 10 MB). Required slides: Problem & last user ·
  User journey (incl. assisted mode) · Pillar map · Failure drill (3 cases) · Architecture & feasibility
  (models, stack, data, interface, first build, risks, costs, first-district rollout). Plus team slide.
- Agent Card PDF (1 page, official template, 13 fields), named `AgentCard_<TeamName>.pdf`.
- Demo video ≤3 min: one complete user journey + one failure path (show a live human approval).
- Public GitHub repo with README.
- Put repo + video links in the Unstop form AND in the deck and README.

---

## 2. Problem framing (for README / deck)
- India: >24 lakh complaints, ₹22,495 crore fraud reported on NCRP in 2025; 1930 helpline logged
  ~32.4 million calls in 2025. CFCFRMS has saved >₹7,130 crore across 23 lakh complaints through fast
  reporting. Recovery depends on reporting within the "golden hour" (first 60–90 min).
- **Every statistic needs a source link** (official reply, PIB/MHA/I4C/RBI/NPCI, or a news report of
  one) next to it in the README and the deck. Unsourced numbers are not used. (Decision D9.)
- Last user: elderly / first-time UPI user on a basic phone who cannot recognise the scam, or loses
  the golden hour figuring out what to do.
- Time is lost in: not recognising the scam → not knowing where to report → incomplete complaint over
  the phone → slow follow-up.

---

## 3. What exists in Suraksha AI (reuse)
- `backend/ai/`: `patterns.py` (22 detectors, EN/Hinglish/Hindi), `risk_engine.py`, `analyzer.py`
  (rules → LLM JSON → fusion `final = max(rules, 0.4·rules + 0.6·llm)`), `confidence.py`,
  `guardrails.py` (no financial advice, 12 languages), `url_analysis.py` (quick link checks: look-alike
  bank domains, shorteners, raw IPs, punycode, risky TLDs), `link_fetcher.py` + `link_analyzer.py` +
  `link_checks.py` (safe fetch of pages / reels / YouTube / Telegram / X, claim checks), `ollama_client.py`,
  `eval/dataset.jsonl` (132 labelled msgs) + `eval/evaluate.py`.
- Levels: low <25 ≤ medium <50 ≤ high <75 ≤ critical.
- `ocr/tesseract.py`, `services/voice_service.py` (Whisper + Coqui XTTS), `i18n/` (12 languages),
  `security/*` (JWT, RBAC, rate limit, sanitize, file validation), `services/otp_service.py`
  (phone + OTP login), `family_service.py` (trusted contacts → assisted mode), `sms_service.py`
  (dev: SMS lands in Mailpit), `audit_service.py`, `alert_service.py`, `report_service.py`
  (currently only gives copy-paste complaint text + 1930/Chakshu steps), `maintenance_service.py`, Celery.
- Infra: docker-compose with postgres, redis, ollama (+ollama-init), chromadb, mailpit, celery;
  profiles: monitoring (Prometheus/Grafana, `deploy/prometheus/alerts.yml`), https (Caddy), offsite.
- Masking of OTP/PIN/card/Aadhaar/PAN/account numbers happens before analysis/storage; screenshots
  deleted after OCR; consent notice before processing.
- RBAC today: `Role.USER=0, EDUCATOR=1, ADMIN=2` with rank inheritance in `security/rbac.py`.

## 4. What to remove
**Two phases (decision D1):** in step 1 these features are **disabled**: their UI, routes and XP/award
calls are removed or switched off, but their **database tables stay** and no migration drops them yet.
The code and the tables are deleted in the later cleanup step (step 8, §12) once all tests pass.
- Features: gamification (`models/gamification.py`, `routers/gamification.py`,
  `services/gamification_service.py`), habits (`routers/habits.py`, `services/habit_service.py`,
  `schemas/habits.py`), learning (`models/learning.py`, `routers/learning.py`,
  `services/learning_service.py`, `schemas/learning.py`), the EDUCATOR role and related UI.
- Step 1: remove their UI routes, nav items, API routers and every XP/award call (scan, report, family,
  login, chat); remove or skip their tests. **No migration in step 1.**
- Step 8 (cleanup): delete the remaining code, then write an Alembic migration that drops those tables
  cleanly.
- Reposition copy from "investor protection" to UPI / everyday payment fraud. Rebalance
  `rag/knowledge/` (keep 02 RBI fraud, 03 UPI, 04 cyber safety; shrink 01 SEBI, 05 Ponzi).
- Keep `routers/chat.py` but it is a minor extra, never the main demo.

## 5. Rename
- ~350 occurrences of "suraksha" across ~73 files: README, compose service/container names, env vars,
  `frontend/index.html`, `frontend/i18n/*`, `backend/i18n/strings/*`, `frontend/config.js`,
  `frontend/docker-entrypoint.d/40-suraksha-config.sh`, DB name, Prometheus job, favicon.
- **Keep the existing Ollama Docker volume (decision D8):** renaming the folder and compose project
  creates new volumes, which would re-download the models (~10 GB). Point the `ollama` service at the
  existing volume by name, configurable through `OLLAMA_VOLUME_NAME` documented in `.env.example`
  (a named volume rather than `external: true`, so a clean machine still starts; see §15). Postgres/Redis/Chroma may start fresh with demo seed data.
- README must say: "Built on our earlier open-source project Suraksha AI; new for Code Relay: ..."
  (list golden-hour flow, channels, responder desk, mock integrations, Asterisk voice).

---

## 6. Architecture

```
Voice (Asterisk: softphone / browser WebRTC phone)  ┐
SMS chat box (looks like SMS thread with "1930X")   ├─► Channel gateway (routers/channels.py)
Web app (smartphone, assisted mode)                 ┘      one internal format, request ID saved first
                                                                │
                                   Suraksha core (local Ollama): Whisper/OCR → masking → cleaning
                                   → rules + link checks → llama3.1:8b → fusion → explanation
                                                                │
                                   dialog_service (guided Q&A, ≤5 questions) → extraction + validation
                                                                │
                                   incident_service: case, golden-hour timer, rule-based priority
                                                                │
                                   Responder dashboard: approve / edit / reject / escalate (+ audit)
                                                                │
                                   integrations/mock_ncrp, mock_bank, mock_chakshu
                                                                │
                                   Notifications (Celery): SMS / callback / app status
Data: Postgres, Redis, ChromaDB · Monitoring: Prometheus/Grafana · HTTPS: Caddy
Finals only: Exotel or SIP trunk number into the same Asterisk, real SMS, I4C (CFCFRMS) API.
```

### 6.1 Internal request format (gateway output)
```json
{
  "request_id": "R-000077",          // created and persisted BEFORE any processing
  "channel": "voice|sms|web",
  "source": "asterisk|chat_sim|web|exotel",
  "caller": "+91XXXXXXXXXX or ext:1001",
  "received_at": "ISO-8601",
  "kind": "message|voice_recording|keypad|keyword|missed_call",
  "text": "...", "audio_url": null, "digits": null,
  "language_hint": "hi|en|...",
  "idempotency_key": "provider message/call id"
}
```
Duplicates (same idempotency_key) are ignored. Unknown caller → create phone-only profile.

### 6.2 Endpoints to add
- `POST /channels/sms/inbound` — chat box now, real SMS provider later
- `POST /channels/voice/event` — Asterisk call-control events (call start, digits, recording ready, hangup, missed call)
- `GET  /channels/sms/outbox?caller=` — chat box polls replies (or WebSocket)
- `POST /incidents/{id}/approve|edit|reject|escalate` — responder actions (RESPONDER role only)
- `GET  /incidents/queue` — responder queue sorted by priority
- `GET  /incidents/{id}/status` — public status by case number + phone check
- Mock services: `POST /mock/ncrp/complaints`, `POST /mock/bank/hold`, `POST /mock/chakshu/report`
  (random latency + configurable failure rate)
- Verify a shared secret / signature on every channel webhook.

---

## 7. Data model (new)
- `Incident`: id, case_no (e.g. 4821), user_id, phone, channel, status, priority_score,
  priority_reasons[], fraud_time, golden_hour_deadline, amount, utr, scammer_upi, scammer_phone,
  scam_type, bank, evidence_links[], transcript (masked), field_confidence{}, missing_fields[],
  ncrp_ack, bank_ref, created_at, updated_at.
- Status machine: `draft → awaiting_info → awaiting_approval → filed → bank_hold_requested → closed`
  plus `rejected`, `escalated`. Every transition writes an audit entry (who, when, reason).
- `DialogState` (Redis live, Postgres history): request_id, phone, intent (check_message | report_loss | status),
  known fields, missing fields, questions_asked, last_prompt, language, channel.
- `Notification`: incident_id, channel, template_id, payload, status (queued/sent/failed), attempts.
- Priority score (RULES ONLY, explainable): minutes left in golden hour, amount, vulnerability
  (age ≥60 / elder mode), ongoing danger. Show reasons, e.g. "22 min left · ₹48,000 · age 67".

## 8. Roles & human-in-the-loop
- New `Role.RESPONDER` with permissions `cases:read`, `cases:approve`, `cases:escalate`.
- Change `rbac.py` so `cases:approve` is NOT inherited by ADMIN (separation of duties): mark it
  non-inheritable, and add a test that an ADMIN calling an approve endpoint gets **403** (decision D7).
- Actors: victim (confirms + consents), trusted contact (assisted mode; victim confirms by missed call
  or OTP), responder (district cyber cell / 1930 operator; approves), admin (system config, audit; does
  not approve cases).
- AI never: files, freezes, shares data, closes a case, or says "safe" on low confidence ("unsure, check with 1930").
- Responder card: AI summary, each field next to its source span, per-field confidence, missing fields,
  timer, actions approve / edit+approve / ask victim / reject (reason required) / escalate.
- SLA: no action in 10 min → backup responder; 20 min → victim SMS "call 1930 now" + drafted complaint
  text; still never auto-file.
- "Press 0" on a call → Asterisk transfers to responder extension with case open.

## 9. Dialog design (same logic for SMS and voice)
- Guided, short: ask only what's missing, ONE question per turn, max ~5 questions, then create the
  case marked incomplete for the responder.
- Users may answer in any order / several fields at once / Hinglish; LLM extracts, code validates
  (UTR 12 digits, amount numeric, time in the past). Read numbers back ("बीस हज़ार, यानी 20,000 — सही?").
- Yes/No + keypad alternatives everywhere. Unclear answer → ask once more → move on / keypad.
- Danger override: "they're still on the line / money still going" → "hang up and call 1930 now" first.
- **Urgent advice first, then one-line consent (decision D5):** a first message from an unknown number
  always gets the safety advice immediately (e.g. "If money was taken, call 1930 now. Never share OTP.").
  Only then a one-line consent ask, e.g. "Reply YES to let us draft your complaint" (keypad 1 on a call).
  No personal data is extracted or stored beyond the masked message and phone number until YES.
  Consent can be withdrawn with STOP (deletes the draft; audit entry kept).
- Off-topic/advice → Suraksha guardrail refusal, back to task.
- Always disclose: "मैं रक्षक गार्डियन का स्वचालित सहायक हूँ". Never impersonate police/bank/person.
- Short acknowledgements ("ठीक है", "समझ गया", "घबराइए नहीं"); recognise returning callers.
- A user can start on SMS and continue on a call (same DialogState by phone number).

## 10. Channels in detail

### 10.1 SMS chat box (demo now)
- Page `/phone`: messaging thread with contact "1930X". Optional keypad-phone skin toggle.
- User pastes/forwards a message or link, or types `FRAUD`, `STATUS <case>`.
- Reply pipeline: keyword check → masking → language detect → rules + link checks → LLM if needed →
  template pick + fill → translate (gemma2) if no template → length check → log → deliver.
- **SMS length limits (decision D6):** single part = 160 characters (GSM-7, English) / 70 characters
  (UCS-2, Hindi and other Indian scripts). Multi-part messages lose room to headers, so 2 parts =
  **306** (English) / **134** (Hindi). Never more than 2 parts. "Details" link opens the full Suraksha explanation card.

### 10.2 Voice via Asterisk (demo now)
- **Day-one test (decision D2):** before writing any call-control code, make ONE Linphone call to 1930
  with audio both ways. Settings: SIP over **TCP**, `external_media_address` / `external_signaling_address`
  = the laptop's LAN IP, RTP range 10000–10100 mapped in compose. If audio still fails under Docker
  Desktop, run Asterisk in **WSL2** instead (same config files) and document it.
- **Browser phone (decision D3):** the wss certificate is self-signed; accept it once in the demo
  browser (open the wss URL over https and accept). Document the exact steps in `docs/ASTERISK_SETUP.md`.
- **Call control (decision D4):** talk to ARI directly with **httpx (REST) + websockets (events)**; do not
  use `ari-py` (unmaintained, Python 2).
- **Speech-to-text:** Whisper **small** (approved, decision D4); measure per-turn latency early.
- Asterisk in Docker; `pjsip.conf` endpoints 1001/1002 (userpass auth), `extensions.conf`:
  `exten => 1930,1,Answer()` → `Stasis(golden-hour)`. Small RTP port range (e.g. 10000–10100) mapped
  in compose (Windows Docker friendliness). WebRTC (wss) enabled for the browser phone via Caddy/HTTPS.
- Python call-control app over ARI (REST + WebSocket): play clips, collect DTMF, record until silence
  (max ~60 s), send recording to gateway, play result (XTTS output resampled to 8 kHz).
- Call flow: language (1 Hindi / 2 English) → menu (1 lost money / 2 check a message / 3 status / 0 human)
  → dialog → summary read-back → press 1 to confirm → case number spoken + SMS (chat box).
- Missed call: hang up before answer → gateway event → backend asks Asterisk to originate callback to
  the caller's extension.
- "Check a message" on a call (Path 2): voice asks the user to hang up and forward the message to 1930X;
  gateway matches an SMS from the same number within ~5 min to the open request; link check runs;
  callback speaks the verdict + SMS copy; no SMS in 5 min → one reminder.
- Spoken-link fallback: convert "डॉट/dot", "डैश/dash/hyphen", spelled letters → URL; read back for
  confirmation; shortened links (bit.ly/xyz) → ask to forward instead.
- If backend unreachable: Asterisk plays pre-recorded "service busy, if money lost call 1930 now, we are
  recording and will call back", records + stores caller number; processed automatically on recovery.
- Audio prompts: pre-generate ~10–15 Hindi/English lines with AI4Bharat Indic Parler-TTS (**confirm its
  licence before use and record it in the README, decision D10**; fall back to XTTS if unsuitable),
  XTTS only for dynamic parts. Fillers while LLM thinks ("एक सेकंड…"); keep models loaded
  (`OLLAMA_KEEP_ALIVE=-1`); stream LLM sentences to TTS. Target ≤2 s silence per turn.
- Stretch: barge-in (talk detection) so the user can interrupt prompts.

### 10.3 Later (finals)
- Exotel virtual number (Passthru webhook → gateway; callback via API) or SIP trunk DID into Asterisk.
  Cannot use 1930 (government helpline). Real SMS via Exotel (DLT templates) or Android SIM gateway.

## 11. Filing, notifications, failure paths
- Filing (demo): approve → mock NCRP + mock bank → ack/ref numbers. Pilot: responder = cyber-cell
  officer filing on real NCRP with existing access and typing the ack back. Scale: CFCFRMS API via I4C onboarding.
- Notifications on EVERY status change (Celery job, retries, delivery logged):
  received → under review → info needed → filed (ack no.) + bank hold requested → rejected (reason +
  "call 1930 if worried") → escalated. Time-based: no responder action in 10–15 min / golden hour
  running low → "call 1930 now" + drafted complaint. Status anytime: `STATUS <case>`, call menu 3, app.
- Final message gives NCRP ack and says tracking continues on cybercrime.gov.in / with the bank; never
  promise a refund (most UPI scams are authorised push payments).
- Failure drill (deck + video): (1) LLM down → rule engine still replies + creates case;
  (2) call drops / user abandons → request saved, callback + trusted contact SMS;
  (3) server down → Asterisk fallback message + record + process on recovery, Prometheus alert;
  also: no responder → escalation; mock NCRP failure → retry + responder notified; low confidence → "unsure".

## 12. Build order (with acceptance checks)
**Order (decision D11): 1 → 2 → 3 → 4 → 6 → 5 → 7 → 8.** Failure paths (6) come before Asterisk voice (5),
so the SMS journey, human approval and the failure drill are complete even if voice slips. Where
`docs/BUILD_PROMPTS.md` differs from this section (e.g. Prompt 1 dropping tables), this section wins.

1. **Fork, rename, disable** — new repo from Suraksha; rename; DISABLE gamification/habits/learning/EDUCATOR
   (UI, routes, XP calls removed; tables kept, no migration); keep the existing Ollama volume; models
   unchanged except Whisper `small`. ✅ when `docker compose up` works, smoke test passes, tests green.
2. **Golden-hour case + mock integrations** — Incident model, status machine, priority rules, mock
   NCRP/bank/Chakshu with latency/failure. ✅ when a case can go draft → filed via API with audit entries.
3. **Responder role + dashboard** — RESPONDER role, queue, case card, actions, audit reasons,
   notifications on transitions. ✅ when approve/reject/escalate work in UI and trigger SMS in Mailpit/chat box.
4. **Channel gateway + SMS chat box + dialog_service** — internal format, idempotency, `/phone` page,
   templates (12 languages), FRAUD/STATUS keywords, guided questions. ✅ when the full SMS journey works end to end.
5. **Asterisk voice** (built after step 6; the day-one audio test in §10.2 is done at the start) — Docker service, pjsip/extensions config, ARI call-control app, audio prompts,
   recording → Whisper → dialog, missed-call callback, press-0 transfer, browser WebRTC phone.
   ✅ when calling 1930 from Linphone creates a case.
6. **Failure paths** (built before step 5) — LLM down, drop-off recovery, no-responder escalation, backend-down Asterisk
   fallback, SMS↔call matching for Path 2, spoken-link fallback.
7. **Accuracy + docs** — add 30–50 realistic synthetic Hindi/Hinglish UPI-fraud + genuine messages to
   `eval/dataset.jsonl` (keep a holdout), run `evaluate.py` before/after, README (judge quick start,
   what's simulated, synthetic data), demo seed (persona "Ramesh, 65, Kota", fake UTR/UPI `@demo`,
   phones `90000…`, generated with Faker en_IN). Every statistic in README/deck has a source link.
8. **Cleanup** — delete the disabled gamification/habits/learning/EDUCATOR code and add the Alembic
   migration that drops their tables. ✅ when the migration runs up and down cleanly and tests are green.

## 13. Demo video script (≤3 min)
1. Chat box: forward fake SBI KYC SMS with link → critical verdict (link USP). Genuine debit alert → no scam.
2. Call 1930 from Linphone as Ramesh → Hindi menu → "lost money" → speaks → 2 short questions → case 4821.
3. Responder dashboard: case on top with timer + reasons → checks fields → Approve (live human approval).
4. Chat box: "filed, ack no., bank hold requested". `STATUS 4821`.
5. Failure path: stop Ollama → new SMS still gets a rule-based verdict and case (or call drop → callback).

## 14. Honest limits (state in README and deck)
- No public API for third-party NCRP filing: demo = mocks with real fields; pilot = officer's access; scale = I4C onboarding.
- SMS simulated, calls via softphone until a real number at the finals.
- Accuracy numbers come from hand-written test data; real-world performance unmeasured.
- Reporting fast improves recovery chances; no refund guarantee.
- XTTS v2 weights are non-commercial — replace before any paid deployment.
- Indic Parler-TTS licence must be confirmed before use (§10.2).
- DPDP Act 2023 review needed before real use.

## 15. Progress log
(Claude Code updates this file but never commits or pushes; the user does that.)
- 2026-12-05: Plan written. Nothing built yet. Next: step 1.
- 2026-12-05: Plan review answered; decisions D0–D11 recorded in §16 and folded into §2, §4, §5, §8, §9,
  §10, §12 and §14. Claude Code runs on the user's laptop in the `rakshak-guardian` folder and never
  commits or pushes. Next: Prompt S (import Suraksha AI), waiting for the user's go-ahead.
- 2026-12-05: Prompt S done (Suraksha AI imported at 620e43e, no .git/.env; `.gitignore` extended).
- 2026-12-05: **Step 1 done** (built in the cloud session, delivered as a zip; the user commits).
  - Renamed Suraksha AI → Rakshak Guardian everywhere (slug `rakshak-guardian`, DB/user `rakshak`,
    metrics `rakshak_*`, Celery tasks `rakshak.*`, `window.RakshakI18n`, `RAKSHAK_CONFIG`, Grafana
    dashboard and entrypoint script renamed). Hindi: only "सुरक्षा AI" → "रक्षक गार्डियन" and the brand
    use of bare "सुरक्षा"; other scripts use the Latin brand in the 12 backend string files.
  - Disabled gamification, habits, learning and EDUCATOR: routers unmounted, every XP/award and
    activity call removed (scan, chat, report, family, feedback, readiness, email/phone verify), daily
    nudge job unscheduled, course seeding off, EDUCATOR ranks and acts as USER, frontend screens/nav/
    loaders removed, voice intents learn/habits removed (new `link` intent). Tables kept, no migration.
    Their tests are skipped ("disabled in step 1; deleted in step 8"); new tests check the routes 404.
  - Dashboard rebuilt without XP/score: checks by risk level, threats, checks per week, recent
    checks, alerts and a "Lost money just now?" golden-hour card. Weekly report SMS (12 languages)
    no longer mentions score/streak.
  - Copy repositioned to UPI / payment fraud (landing, meta, prompts' identity lines, sample message,
    testimonials, voice suggestions); `rag/knowledge` 01 (SEBI) and 05 (Ponzi) shrunk; README has the
    Suraksha AI note and a "New for Code Relay" section. Whisper default `small`.
  - D8 implemented as `volumes.ollama.name: ${OLLAMA_VOLUME_NAME:-rakshak-guardian_ollama}` instead
    of `external: true`: set `OLLAMA_VOLUME_NAME=suraksha-ai_ollama` to reuse the downloaded models,
    while a clean machine still starts (an external volume must already exist).
  - Checks: pytest 309 passed / 23 skipped; ruff clean; `evaluate_risk.py --fail-under-f1 0.95`
    passes (same numbers as before); smoke test and Playwright `tests/e2e/ui_flow.py` pass against a
    local dev server (SQLite, fakeredis, LLM off). **Not yet verified: `docker compose up` on the
    laptop** (the ✅ criterion) — run it once, with `OLLAMA_VOLUME_NAME` set.
  - Known gap for step 2/7: with the LLM off, the rules engine rates the new UPI/KYC sample message
    only "medium" (35/100); its detectors are still investment-heavy.
  - Next: step 2 (golden-hour case + mock integrations).
- 2026-12-05: **Step 2 done** (API only, no UI; built in the cloud session, delivered as a zip).
  - `Incident` model + migration `0006` (also `audit_logs.incident_id`, so a case's history is one
    query). Status machine in `services/incident_service.py`; every change writes its audit entry in
    the same transaction (who, role, when, from, to, reason). Only a RESPONDER can move a case to
    `filed`; the system/AI cannot. Reject/escalate need a reason.
  - Priority is rules only (`services/priority.py`) with reasons like "22 min left in golden hour ·
    ₹48,000 · age 67"; recomputed on every change and when a case is read.
  - `Role.RESPONDER` (`cases:read`, `cases:approve`, `cases:escalate`); `cases:approve` is
    non-inheritable, so ADMIN gets 403 on approve (D7). A responder cannot approve their own case.
  - Mock NCRP / bank / Chakshu in `backend/integrations/` (+ `/mock/*` routes, responders/admins):
    NCRP-style fields, validation, synthetic `MOCK-` reference numbers, random latency,
    `MOCK_FAILURE_RATE`, retries with backoff (`MOCK_RETRIES`). If NCRP stays down the case is not
    filed, the error is stored and audited, and approve returns 503; a bank-hold failure leaves the
    case `filed`.
  - "Report this scam": `POST /analyze/history/{id}/incident` opens a draft pre-filled from the
    message (scam type, scammer UPI / phone / links, per-field confidence); the report sheet returns the
    linked case. Victim flow: create → PATCH details → submit with consent → `awaiting_approval`
    (or `awaiting_info`). Public status: `GET /incidents/status?case_no=&phone=`.
  - Privacy: `/me/export` lists cases; deleting the account deletes unfiled cases and unlinks filed
    ones (transcript removed). Transcripts are masked before storage.
  - Checks: pytest 329 passed / 23 skipped (20 new in `tests/test_incidents.py`); ruff clean;
    `alembic upgrade → downgrade → upgrade → check` clean on Postgres 16; the whole flow also run
    against Postgres; risk gate passes; smoke test (with new case checks) and Playwright e2e pass.
  - Left for step 3: responder queue/desk UI, reject/escalate/edit endpoints, `Notification` table
    and SMS on every status change, SLA timers. Filing runs synchronously in the approve request
    (mock latency ≤ 1.2 s × retries); move it to Celery in step 3 if the desk needs it.
  - Next: step 3 (responder role UI, dashboard, notifications).
- 2026-12-05: **Step 3 done** (built in the cloud session, delivered as a zip).
  - Migration `0007`: `incidents.field_sources / last_status_at / status_reason / sla_level` and the
    `notifications` table (delivery log). Checked on Postgres 16: upgrade (also over an existing row),
    downgrade, upgrade, `alembic check` clean.
  - API: `GET /incidents/queue` (submitted cases only; drafts stay private until consent), approve with
    optional `changes` (edit + approve), `reject` / `escalate` (reason required), `ask` (one question to
    the victim, case back to `awaiting_info`). Reject and ask need `cases:approve` (admin 403);
    escalate needs `cases:escalate`. Opening a waiting case tells the victim "under review" once.
    The case card carries a code-built summary (no LLM), field sources and confidence.
  - Notifications (`services/notification_service.py`): a templated message on every status change
    plus SLA messages; each is a `Notification` row (queued/sent/failed, attempts, last error);
    delivered by Celery (`rakshak.deliver_notification`, retries), inline when the broker is down (with
    a 30 s circuit breaker so a Redis outage does not slow every request), and retried by the
    `rakshak.redeliver_notifications` beat job. Templates in English + Hindi (others fall back to
    English until step 4), tested to fit 2 SMS parts in every case (306 GSM-7 / 134 UCS-2); English
    messages are kept GSM-7 (₹ → Rs).
  - SLA (`services/sla_service.py`, beat every minute): 10 min without responder action → backup
    responder(s) alerted (`BACKUP_RESPONDER_EMAILS`, else all responders); 20 min or golden hour ending
    → victim told to call 1930 now with the complaint in one line. Never files.
  - Demo responder seeded from `BOOTSTRAP_RESPONDER_EMAIL / PASSWORD`. `MODELS_VOLUME_NAME` reuses the
    old Whisper/Coqui volume.
  - Frontend: **Responder Desk** screen (responders and admins only; admins read-only) and a
    "Lost money? Start a case" form in the Report sheet (consent required), with Hindi strings.
  - Bugs found by the new tests and fixed: an infinite loop when an SMS could not be shortened further;
    "…"/"₹" silently turning English SMS into Unicode (half the length); Celery publish blocking ~19 s
    per request when Redis is down.
  - Checks: pytest 376 passed / 23 skipped (47 new in `tests/test_responder.py`); ruff clean; risk gate
    passes; the whole responder flow also run on Postgres; smoke test (now approves as the demo
    responder) and Playwright e2e (victim starts a case → responder approves on the desk → victim SMS
    in Mailpit) pass against the local dev server. Not run here: the Docker stack (run it on the laptop).
  - Next: step 4 (channel gateway, SMS chat box `/phone`, dialog, 12-language templates).
- 2026-12-05: **Step 4 done** (built in the cloud session, delivered as a zip).
  - Migration `0008`: `channel_requests` (every inbound message, saved **before** processing, id shown as
    `R-000123`, unique idempotency key), `sms_messages` (the thread) and `dialog_sessions` (Postgres copy
    of the Redis dialog state). Checked on Postgres 16: downgrade to base, upgrade, downgrade to 0007,
    upgrade, `alembic check` clean.
  - `routers/channels.py`: `POST /channels/sms/inbound` (gateway requests must carry
    `X-Rakshak-Signature: sha256=<HMAC>` with `CHANNEL_WEBHOOK_SECRET`; unsigned requests only from the
    simulator, and only for demo numbers `+9190000…`), `GET /channels/sms/outbox`, `GET
    /channels/details/{token}` (signed link to the full verdict, no login). Unknown numbers get a
    phone-only profile; a repeated `message_id` returns the first result and is not processed again.
  - `services/channel_service.py`: keywords FRAUD / STATUS [case] / STOP / HELP (whole words, so
    `fraud.er@ybl` is not a keyword), language detection (script + Hinglish words), first-contact
    "automated assistant" notice, danger override (helplines first), off-topic refusal, verdict SMS with
    a details link, and a safe advice SMS if processing fails. STOP deletes unfiled cases (audit kept)
    and stops case messages; a new FRAUD report asks for consent again.
  - `services/dialog_service.py` + `services/extract.py` (D5): advice first, then the consent ask; no
    extraction before YES. One question per SMS, at most 5, only for missing facts; answers in any
    order, several at once, Hinglish or Indian scripts ("bees hazar", "₹20k", "10 min pehle", clock
    times in IST); code validates amount / time / 12-digit UTR / UPI / phone; an unclear answer is
    asked once more, then skipped; the LLM is only a fallback and its output goes through the same
    checks. Read-back with the amount in words and 1 = YES / 2 = NO, then the case is created and
    submitted for a responder (the AI never files).
  - SMS templates (case messages + dialog) in all 12 languages in `backend/i18n/strings/*.json`; a test
    proves every one fits D6 (max 2 parts: 306 GSM-7 / 134 UCS-2). gemma2 translates only when a
    template is missing. English and Hindi were written carefully; the other ten are drafts that a
    native speaker should check.
  - Frontend `/phone`: SMS thread with 1930X (bubbles, "Delivered", time), number picker for 3 demo
    numbers, sample messages, and a keypad-phone skin; `#d=<token>` opens the details page. Footer link
    "SMS demo (1930X)".
  - Bugs found and fixed: keyword match inside a UPI ID; a Hinglish answer switching the reply language;
    Devanagari number words not matched (Unicode normalisation); a new FRAUD after STOP ignoring the
    YES that followed (found by the browser test).
  - Checks: pytest 744 passed / 23 skipped (26 new in `tests/test_channels.py`, all 12 languages in
    `tests/test_responder.py`); ruff clean; risk gate unchanged; the SMS flow run on Postgres; smoke
    test (now with an SMS + duplicate + STATUS check) and Playwright `tests/e2e/sms_flow.py` +
    `ui_flow.py` pass against the local dev server. Not run here: the Docker stack.
  - Known limits: the rules engine is weaker on collect-request and bill scams (step 7 work); messages
    are processed synchronously in the request (fast enough for the demo); `/channels/voice/event`
    comes with step 5.
  - Next: step 6 (per D11 the order is 1–4, then 6, then 5).
- 2026-12-05: **Step 6 done** (built in the cloud session, delivered as a zip). Built before Asterisk (D11):
  the backend side of every voice failure path is in place and testable through a call simulator.
  - Migration `0009`: `callbacks` (missed / dropped / offline calls and Path-2 verdicts, with the lines to
    speak, attempts, status), `call_matches` (a call's "check a message" waiting for the SMS),
    `channel_requests.call_id / llm_used`, `incidents.llm_used`. Checked on Postgres 16: downgrade to
    base, upgrade, downgrade to 0008, upgrade, `alembic check` clean.
  - `POST /channels/voice/event` (`services/call_service.py`): call_start (disclosure + menu 1/2/3),
    missed_call, digits, speech, hangup; every event saved first, idempotent on `event_id`; replies are
    `say` lines + `expect` + `hangup` for the step-5 call-control app. Signed (`X-Rakshak-Signature`) or
    from the simulator for demo numbers / extensions (`VOICE_EXTENSION_PHONES`: 1001, 1002 → demo
    numbers, so a softphone call and the chat box share one number). Menu 1 gives urgent advice and
    "send FRAUD by SMS" until the spoken report dialog lands in step 5; 0 (human) is also step 5.
    Call-back API for the call-control app: `claim` and `result` (retries up to `CALLBACK_MAX_ATTEMPTS`;
    a claimed call-back that never reports back is retried after 15 min).
  - `services/followup_service.py` + beat job `rakshak.channel_followups` (30 s): call-backs (simulate
    mode writes them into the /phone thread), Path-2 reminders (one, then expire), abandoned reports
    (consented report left half-way → case with the known facts → responder; call-back; trusted contact
    SMS with name + case number only; before YES nothing happens, D5), and calls recorded while the
    backend was down (`VOICE_SPOOL_DIR`, `.call` markers from the dialplan or `.json` notes; Whisper
    transcript when available; SMS + call-back; idempotent; files younger than 90 s are left alone).
  - `services/spoken_link.py`: dot / डॉट / point, dash / hyphen / डैश, slash, colon, spelled letters
    (Latin and Devanagari names), digits, common URL words in Devanagari, fillers dropped; validated;
    read back letter by letter (longer words as words); shortened links → "forward the message".
  - LLM down: rule-engine verdicts as before; the dialog records whether the LLM was used or failed;
    cases carry `llm_used` (audit "AI unavailable" when it failed) and the desk shows "facts read by the
    rules only".
  - `deploy/asterisk/golden-hour-fallback.conf`: `Stasis()` failed → busy message → note (file name only,
    no commas) → record → the spool. To be `#include`d and given its audio prompts in step 5.
  - Prometheus: `rakshak_dependency_up{ollama|redis|database}` (checked at most every 15 s at scrape
    time), `rakshak_callbacks_overdue`, `rakshak_voice_spool_pending`; alerts OllamaDown, RedisDown,
    DatabaseDown, CallbacksOverdue, OfflineCallsWaiting (RakshakApiDown already existed). `promtool` could
    not be run here; README has the one-line Docker check.
  - Templates: 4 new SMS (missed call, forward reminder, trusted contact, offline follow-up) in all 12
    languages within D6; 20 spoken lines in `backend/i18n/voice/{en,hi}.json` (calls are Hindi/English).
  - Frontend: "Simulate a call to 1930" on /phone (missed call, call, press 2, say a link, press 1, hang
    up); call-log lines and call-backs in the thread; desk "rules only" note and new audit labels.
  - `docs/FAILURE_DRILL.md`: how to show each failure path on the laptop stack (for the video and deck).
  - Checks: pytest 822 passed / 23 skipped (30 new in `tests/test_failure_paths.py`); ruff clean; the
    step-6 flow run on Postgres; smoke test (now with a simulated call); Playwright `call_flow.py`,
    `sms_flow.py` and `ui_flow.py` pass against the local dev server. Not run here: the Docker stack.
  - Notes for step 5: the Asterisk container must write the spool as a user the backend (uid 10001) can
    rename files for (or share the uid); generate `rakshak/service-busy` and `rakshak/thank-you` from
    `voice_service_busy` / `voice_bye`; the call-control app should post `call_start` with the chosen
    language and use `claim` / `result` with `VOICE_CALLBACK_MODE=asterisk`.
  - Next: step 5 (Asterisk voice).
- 2026-12-06: **Step 6 follow-ups** (found while testing on the laptop).
  - SMS / call replies waited up to 180 s per LLM call on a CPU laptop (first call also loads the model).
    Now `llm_time_limit` gives the whole SMS / call request one AI budget (`CHANNEL_LLM_TIMEOUT_SECONDS`,
    15 s); after it the rule-based answer goes out (`llm_used = false`) and the model is loaded in the
    background for the next message. The web Scam Detector keeps the full analysis.
  - The SMS and call endpoints were `async` but ran the blocking work on the event loop, so one slow
    AI call held up other requests on that worker: now run in the thread pool.
  - Case numbers: migration `0010` adds `counters`; numbers only count up (seeded from the highest number
    in incidents and the `incident.created` audit entries), so a case deleted by STOP or account
    deletion never gives its number to another victim. Checked on Postgres (seeded 4825 where the
    incidents table only went to 4823).
  - "SMS & call demo" in the app menu; the /phone logo takes a logged-in user back to the dashboard.
  - A step-4 test that "tampered" a details link by setting its last character to 0 passed by chance
    1 time in 16 (when it already was 0); fixed.
- 2026-12-06: **Replies made specific and natural** (feedback: "the responses are vague").
  - `services/evidence.py`: code builds the reasons from what was found, never the LLM: the fake link and
    the brand's real site ("sbi-kyc-update.xyz is not SBI's website (that is onlinesbi.sbi)"), a collect
    request with its amount and payee ("Approving this collect request SENDS Rs 4,999 to
    refund.desk@ybl"), OTP / PIN asks, "digital arrest", prize fees, task jobs, "sent by mistake",
    guaranteed returns, short and unknown links, threats and pressure. At most two, in all 12 languages
    (`ev_*`). In Indian scripts (134 characters for 2 parts) a reason that does not fit follows whole
    in its own SMS ("कारण: …") instead of being cut.
  - New detector `collect_request` (approve a request / enter the PIN "to receive" money), negation-aware;
    the risk gate is unchanged (no new false alarms on the genuine examples).
  - An ordinary bank debit / credit alert is described as one ("This looks like a normal bank alert (Rs
    500 to shop@okaxis). Not your payment? Call the number on your bank card or 1930 now"), never "safe".
  - Verdicts no longer lead with a bare score ("DANGER. <reasons> …"); the score stays on the details page.
  - Guided questions acknowledge what was understood ("Got it: Rs 20,000 (twenty thousand), 06 Dec 08:01
    IST." / "ठीक है: ₹20,000 (बीस हज़ार) …"), dropped when it would not fit; the consent ask starts "Don't
    panic, we will help" / "घबराइए नहीं, हम मदद करेंगे".
  - Calls say the same reasons in words, without "risk 90 out of 100".
  - Fixed: a UPI ID at the end of a sentence ("…@ybl.") was not recognised.
  - Checks: pytest 867 passed / 23 skipped (`tests/test_replies.py` new); ruff clean; risk gate unchanged;
    Playwright sms / call / ui flows pass.
- 2026-12-06: **Step 5 done** (Asterisk voice; built in the cloud session, delivered as a zip).
  - `deploy/asterisk/`: Ubuntu 24.04 image with Asterisk 20 LTS; `docker-entrypoint.sh` renders only our
    variables into the config (passwords from `.env`), makes a self-signed certificate for wss (D3) and
    opens the shared folders. `pjsip.conf`: UDP + **TCP** (D2) + WSS transports, `external_*_address` =
    `ASTERISK_EXTERNAL_IP`, endpoints 1001/1002 (Linphone), 1003 (WebRTC browser phone, restricted to
    1930 and 600), 2001 (responder); `rtp.conf` 10000-10100; `extensions.conf`: 1930 -> Stasis(golden-hour)
    with the step-6 fallback, 600 echo test (day-one audio check), extensions dial each other.
    Compose profile `voice`: `asterisk` + `callcontrol` (the backend image, `python -m backend.callcontrol`).
  - `backend/callcontrol/` (asyncio; ARI with httpx + websockets, D4): ring ~3 s (hang-up = missed call),
    answer, language 1/2, then follows the backend's `say` / `expect` / `hangup` / `transfer`; keypad with
    barge-in, `#` ends typed digits, `*` skips; record until 3 s of silence -> Whisper; "one moment please"
    after 1.2 s of waiting; press 0 bridges the responder (caller name "Case 4821"), no answer -> call-back;
    the call-back dialer claims due call-backs and rings the demo number's softphone; backend down
    mid-call -> busy message, record, spool note. Prompts: pre-recorded for fixed lines, XTTS + ffmpeg
    (8 kHz) for lines with values, cached; no TTS -> prompt or beep, never a stalled call.
  - Backend: menu 1 now runs the guided report by voice (same `dialog_service`, consent by keypad, spoken
    read-back with the amount in words, UTR digit by digit, UPI ID spelled; a report started by SMS
    continues on the call); menu 0 transfer; `transfer_failed` event; `RESPONDER_EXTENSION`; 20 new
    Hindi/English lines in `backend/i18n/voice`.
  - `scripts/generate_prompts.py` (XTTS default; `--engine parler` only after D10's licence check) and
    `docs/VOICE_PROMPTS.md` (28 prompts to review); `scripts/test_call.py` (a scripted call through a Local
    channel: keypad report -> case -> SMS, and a missed call); `docs/ASTERISK_SETUP.md`.
  - Browser phone on /phone: JsSIP 3.10.1 (MIT) vendored as one bundle; config from `.env`
    (`SIP_1003_PASSWORD`, `SIP_WSS_URL`); CSP allows `wss://*:8089`.
  - Tested here against a real Asterisk 20.6 (apt): config loads cleanly; `scripts/test_call.py` passes (case
    created, SMS sent; missed call SMS); a WebRTC call from Chromium (fake microphone) to 1930 with keypad
    language + menu works; press 0 with no responder -> "no responder is free" + call-back. Not tested
    here: real audio with Linphone and the XTTS / Whisper models (no models in the cloud) - the day-one
    test (D2) is on the laptop.
  - Bugs found by the live tests and fixed: Asterisk's recording folder missing in the Ubuntu package;
    old `chan_sip` grabbing port 5060; sounds path is /usr/share/asterisk/sounds on Ubuntu; ARI cannot
    send keys to a channel outside a Stasis app (test caller joins its own app); an unregistered responder
    made the transfer crash the call; browser extension 1003 had no demo number (422).
  - Next: step 7 (accuracy, seed data, README), then step 8 (cleanup).
- 2026-12-06: **Step 7 done** (accuracy, demo seed, README; built in the cloud session, delivered as a zip).
  - `scripts/generate_synthetic.py` -> `backend/ai/eval/synthetic_draft.jsonl`: 50 drafts (32 scams covering
    every detector, 18 genuine; Hindi 10, Hinglish 13, English 27; every 4th row holdout), status
    `needs_review`; `--approve` appends them to `dataset.jsonl` only after a person has reviewed them.
  - Rules only, before -> after: drafts warning recall 0.75 -> 1.00 (precision 0.96 -> 0.97); original set
    unchanged (holdout precision / recall 1.00 / 1.00, no new false alarm). The 8 misses (all tune split,
    mostly Hindi / Hinglish) fixed with new patterns in existing detectors (collect request, credential
    request, lottery, advance fee, guaranteed returns, urgency, FOMO, wrong transfer, digital arrest); no
    weight or threshold changed. Known false alarm left on purpose: the genuine UIDAI e-Aadhaar SMS (35).
    The LLM run needs Ollama: laptop command in `docs/EVALUATION.md`.
  - `scripts/seed_demo.py` (Faker en_IN 37.4.0, fixed seed): Ramesh Kumar Sharma, 65, Kota
    (+91 90000 12345 = softphone 1001), son Amit as trusted contact, 8 cases in every status (Ramesh's
    Rs 20,000 collect-request case on top of the desk); `@demo` UPI IDs, `MOCK-` references, audit entries
    marked "demo data", no SMS sent; idempotent, `--reset` / `--remove`. Tested on Postgres.
  - README rewritten: problem with sourced statistics (D9; the cloud sandbox could not open mha.gov.in /
    pib.gov.in, so the figures must be checked by clicking the links), what it does, architecture, judge
    quick start, demo walkthrough (§13), what is simulated, synthetic data, accuracy, honest limits
    (§14), Suraksha note, licence table. `.env.example` now lists every setting (advanced ones commented).
  - Final checks: no secrets in tracked files; tests green; `docker compose up` from clean is a laptop check.
- 2026-12-06: **Step 8 done** (cleanup).
  - Deleted: gamification / habits / learning models, routers, schemas and services, `activity_service`,
    `safety_service` (habit tracker), course content and drills, learning prompts, the EDUCATOR role,
    the learning / habit / achievement alert types, `users.xp`, the `notify_learning` preference, the
    learning rows in `/me/export`, quiz numbers in `/admin/impact` (now cases opened / filed), dead
    frontend state and the "+50 XP" toast, 69 unused Hindi strings, and the skipped tests.
  - Migration `0011_drop_gamification_learning`: educator accounts -> user, drops the 12 tables and
    `users.xp`; downgrade recreates them empty (as 0001 / 0003 made them). On Postgres: 0010 -> 0011 ->
    0010 -> 0011 and base -> head -> base -> head run cleanly; `alembic check` finds no difference between
    models and schema. 881 tests pass; browser e2e (ui, sms, call flows) pass.
- 2026-12-06: **Natural conversation on SMS and calls** (user request; decision D12).
  - `backend/services/understand.py`: intents (lost money, check a message, status, human, stop, help,
    greeting, goodbye, question + 10 FAQ topics) from rules in English / Hinglish / Hindi (a long or linked
    text in the third person is a forwarded message, not a loss); the local LLM picks an intent only when
    the rules find none, and can only choose a fixed one; short LLM answers for other questions, guardrailed.
  - `backend/services/conversation.py` + `backend/i18n/chat/{en,hi}.json`: conversational replies with
    variants (other languages: English translated by the LLM when on); FAQ answers; side questions inside a
    report are answered, then the same question is asked again (no retry counted).
  - SMS: no keywords needed ("hi", "mere paise kat gaye", "ye message sahi hai kya?" -> asks for it, then
    checks it, "meri complaint ka kya hua", "officer se baat"); natural yes / no ("haan ji likh lijiye",
    "nahi chahiye", "galat hai"); amounts like "20000 kat gaye"; the info-needed SMS now asks for the
    missing detail instead of quoting the audit note; "don't have it" sends the case back to the responder.
  - Calls: no language menu (Whisper detects Hindi / English on the first answer; Urdu -> Hindi); greeting
    asks "what happened?"; free speech routed by the same understanding; consent and read-back by voice;
    "read the message out" checks it on the call; "anything else?" after answers; silence -> asked again ->
    keypad offered -> goodbye + call-back; barge-in by speech (TALK_DETECT) and keys; no beep; 2 s end of
    answer; `CALL_LLM_TIMEOUT_SECONDS=4`; single keys go through after 1.5 s; keypad kept as a backup.
    Case channel and field sources now say "voice" / "Call from victim" for call reports.
  - Tested: 37 new tests (918 total); live on Asterisk 20: scripted call (keypad backup) -> case + SMS,
    missed call, silent caller -> goodbye + call-back, barge-in (speech over the greeting stopped it);
    browser e2e (sms, call simulator with spoken phrases, ui) pass. Not testable here: real speech with
    Whisper and XTTS (no models in the cloud) - check on the laptop with Linphone.
- 2026-12-06: **Laptop voice set-up fixes** (found while setting up Asterisk on the laptop).
  - generate_prompts.py skips the prompt list inside the container (no docs/); `six` added for coqui-tts;
    `espeak-ng` for the English VITS voice; each in its own Dockerfile layer so the large PyTorch layer stays cached.
  - Hindi XTTS cannot read digits (fails with an empty error): numbers are written as Hindi words first
    (helplines and case numbers digit by digit, times, amounts in rupees); long Hindi lines are spoken in
    pieces under 140 characters. TTS errors now name their type and log a traceback.
  - Call control loads Whisper and both voices at start-up (`CALL_PRELOAD_VOICE`).
  - On the laptop CPU, XTTS needed 20-40 s per live Hindi line. User's choice: run it on the GPU -
    `TORCH_INDEX=cu126` build arg, `TTS_DEVICE=auto`, call control in docker-compose.gpu.yml; "one moment
    please" while a line is generated; a caller hanging up mid-line is a clean hang-up, not an error.

- 2026-12-06: **Real-phone calls: speech and keypad fixed** (user: Linphone echo test fine, but 1930 said
  "आवाज़ नहीं आई" and ignored keys; asked for a production-level fix, not a test workaround).
  - Cause: answers were recorded with Asterisk's silence cut-off (2 s). A caller pausing before speaking,
    or a quiet line, ended the recording and Asterisk trimmed it to nothing. Now `listen()` records with no
    Asterisk cut-off and ends on Asterisk talk detection: waits up to 8 s for the caller to start, stops
    ~0.9 s after they stop (`CALL_START_SECONDS`, `CALL_END_SILENCE_MS`, `CALL_MAX_ANSWER_SECONDS`,
    `CALL_TALK_THRESHOLD`); nobody talking: the recording is still checked.
  - Phone audio is cleaned for Whisper (DC offset, level normalised up to +30 dB, 8 -> 16 kHz); silence
    (below `CALL_SILENCE_DB`) is not sent to Whisper; Hindi/English detection is limited to those two
    (Urdu = Hindi); a vocabulary hint; segments Whisper marks as no-speech are dropped (no invented
    "Thank you."). Each answer logs its length and loudness, never its words; `CALL_DEBUG_RECORDINGS`
    keeps them for a line check (off by default, privacy).
  - Keypad: `dtmf_mode=auto` (RFC 4733 when offered, else in-band tones; SIP INFO accepted); every key is
    logged. Hindi yes/no from Whisper ("हां।", "नहीं।": danda, vowel signs) was not recognised: fixed.
  - `scripts/voice_check.py` checks speech-to-text on the laptop without a phone; ASTERISK_SETUP 4a.
  - Live check in the cloud: Asterisk calling itself over SIP/RTP with real speech and RFC 4733 keys ->
    speech recorded and ended ~1 s after talking, keys 1 and 20000# received.

- 2026-12-06: **Calls feel more like a person** (user asked for: faster turns, better listening, call context).
  - Faster turns: a recorded "जी" / "अच्छा" the moment the caller stops (while the backend works); long
    fresh lines are played sentence by sentence (the first starts while the rest is made); faster-whisper
    (int8, CPU) for call answers with openai-whisper as the fallback (`STT_ENGINE`); each turn logs
    "caller stopped -> ack x s, reply y s".
  - Listening: answers ending in "aur" / "matlab" / "and" are listened to longer and joined; a detail heard
    with low Whisper confidence is read back ("मैंने सुना: ... सही है?") before it is used; a clear switch
    to English or Hindi mid-call is followed; repeated lines have 2-3 wordings.
  - Context: a returning caller is greeted with their open case (14 days) and can go straight to its
    status; a transfer plays an Indian ringback to the caller and a spoken summary to the responder before
    connecting (the caller is told they need not repeat); a call-back after a dropped report recaps what
    was said and asks for the missing detail, and the answer (spoken or typed) updates the case.
  - Tests for each; live check on Asterisk over SIP/RTP: an answer ending in "aur" listened to further and
    joined, a keypad press received, the ringback tone played on a bridge. faster-whisper could not be run
    in the cloud (its model download is blocked there): `scripts/voice_check.py` on the laptop shows the
    engine in use.

- 2026-12-07: **Optional Groq for calls and SMS (decision D13)**, asked for by the user for faster and better
  replies. `backend/ai/cloud_llm.py`: `LLM_PROVIDER=groq` serves the intent fallback, side-question answers
  and the web assistant chat; `STT_PROVIDER=groq` transcribes call answers with Groq Whisper large-v3. Both
  off by default; personal identifiers masked before text is sent; any failure (no key, no internet, rate
  limit, timeout) falls back to the local model at once and pauses the cloud for 60 s; the key is never
  logged. `scripts/cloud_check.py` checks the key and the model names. Tests with a fake Groq server
  (masking, fallback, cooldown, speech-to-text); not run against the real Groq (no key, and the cloud
  sandbox cannot reach it).

- 2026-12-07: **voice_check on the laptop: 3 of 5 passed, local speech-to-text slow (8-31 s per answer).**
  Causes and fixes: XTTS-v2 babbles on after very short Hindi lines ("हाँ जी।" came out as 8.3 s), so a
  piece much longer than its text is made again (temperature 0.3) and otherwise cut, silence trimmed
  (`tts._xtts_piece`); the Whisper hint no longer lists "हाँ / नहीं" (it was copied into the babble) and
  is only used for answers of 2.5 s or more; faster-whisper skips silence (bundled VAD), beam 1 by
  default, at most 160 new tokens; a repeated word loop is cut and marks the answer unsure (read back).
  Short prompts recorded before the fix: `generate_prompts.py --short 30 --force`. Groq Whisper
  (`STT_PROVIDER=groq`, D13) is the faster option on this laptop's CPU.

- 2026-12-07: **Wider understanding on calls and SMS.** The user found scam-related sentences not understood:
  7 of 18 typical ones were "unknown" (e.g. "online job ke naam pe 5000 le liye", "bank wala bankar call
  aaya, OTP maanga", "link pe click kar diya", "account hack ho gaya"). Now: more loss phrasings; a new
  `at_risk` intent (shared OTP/PIN, clicked a link, remote / screen-share app, account taken over, scam
  call or message) with urgent advice for the situation, then "has any money gone?" (yes -> the report);
  text written to the reader ("You are under digital arrest") stays a message to check. Meaning matching
  (`backend/services/meaning.py`): example sentences (`backend/data/understanding.json`) compared by an
  open multilingual embedding model in Ollama (BGE-M3), between the rules and the LLM; only fixed labels.
  All 18 sentences now understood by the rules alone.
  Groq speech-to-text on the laptop: 0.3-1.7 s per answer (local CPU 8-31 s). Hindi detected as Urdu came
  back in Urdu script: now transcribed again as Hindi; no word hint for short answers.
  Next: scam-type tags, an evaluation set, a separate responder console with a "user / responder" start.

- 2026-12-07: **Scam-type tags, responder console, evaluation set.**
  - Every case (SMS, call, web) is tagged with a scam type from the victim's words: keywords, then meaning
    matching (`backend/services/scam_types.py`, types in `backend/data/understanding.json`). 15 types: the
    existing 8 (kept for the mock NCRP sub-category) plus job / task, lottery, online buying / selling, fake
    customer care, friend / relative in trouble, loan app, sextortion. The desk shows the type, its source
    and "what to ask"; a responder can correct it. A label only: never priority, filing or closing.
    `GET /incidents/stats` (responders, admins): open cases by status, past the golden hour, filed today,
    cases per type over 7 / 30 / 90 days. "7000 le liye" now also reads the amount.
  - Responder console: responders and admins land on an Overview page and have their own menu (Overview,
    Case Desk, Scam Detector, Link Checker, SMS & call demo, Settings); the victim pages are not shown to
    them. The sign-in page asks "I need help" / "Responder / authority" (the user's idea): the responder side
    is email sign-in only, no sign-up, no Google; the account's role decides, never the choice. Footer link
    "Responder login". Sign-in page no longer wider than a 360 px phone. Browser-checked at 1366 and 390 px.
  - Evaluation: `backend/data/understanding_eval.json` (74 synthetic sentences, not the matching examples)
    and `scripts/eval_understanding.py`: rules alone 66/74 (89 %), scam-type keywords 23/23; meaning
    matching and the LLM are measured on the laptop (BGE-M3 cannot be downloaded in the cloud sandbox).

- 2026-12-07: **Real calls: the caller's voice never reached Asterisk.** Laptop log: `answer ...: no audio
  recorded`, `reply 0.0 s`, then goodbye after three "आवाज़ नहीं आई". Reproduced here with a caller that
  sends no RTP: identical log. Cause: `pjsip.conf.tmpl` listed 10/8, 172.16/12 and 192.168/16 as `local_net`,
  so phones on the Wi-Fi (and calls through Docker Desktop's port forwarding) got the container's address in
  the SDP and their audio went nowhere; the system's audio still reached the phone (one-way audio). Now only
  127.0.0.1 is local, so every phone is told ASTERISK_EXTERNAL_IP. Call control now logs each recording's
  length and why it ended, and warns when no audio arrived; the warm-up no longer prints the whole voice model.

- 2026-12-07: Laptop check after the local_net fix: Asterisk sent 1100 RTP packets to the phone and got 0; its
  SDP answer still said `c=IN IP4 172.20.0.2` (the container) although external_media_address was the
  laptop IP, so neither voice nor RFC 4733 keys could arrive. Endpoints now set `media_address` to
  ASTERISK_EXTERNAL_IP (checked on Asterisk 20.6 here: the answer carries that address); the entrypoint drops
  the line when no IP is given.

- 2026-12-07: Calls now work both ways on the laptop (Got RTP 509). Callers found the Hindi voice hard to
  follow: XTTS speaking Hindi garbled Latin text ("OTP", "UPI", UPI IDs, the English sentence in the
  greeting) into a Hindi-English mix. backend/voice/hindi_text.py: English sentences are split off and
  spoken in English by the same voice; inside Hindi, known words go to Devanagari (OTP -> ओटीपी), capitals
  letter by letter, symbols by name, other Latin words phonetically (ramesh -> रमेश). Hinglish answers
  ("mere paise kat gaye") count as Hindi, and a call switches to English replies mid-call only for real
  English (not a dictated UPI ID). Cached live lines are remade (VOICE_VERSION 2); re-record the Hindi
  prompts with `generate_prompts.py --language hi --force`.

- 2026-12-07: A real 1930 call recording (Linphone, 4 min 47 s), transcribed here with open Whisper
  large-v3-turbo (sherpa-onnx): network audio clean (4 short gaps in 287 s, no clipping), normal Hindi
  lines clear, but the short prompts played after each answer ("जी।", "अच्छा।", "एक सेकंड रुकिए।") were 3-10 s
  of XTTS babble ("I can't say no on son", "जानुनौनौनौ..."); answers given over them were lost ("मुझे कुछ सुनाई
  नहीं दिया"). generate_prompts.py now plays every recording back through Whisper at phone quality and keeps
  the first of up to 4 tries that says its words (PASS_SCORE 0.65), listing any that never pass; call control
  never plays an ack or "one moment" file far longer than its words (Voice.prompt_sounds_right).
  scripts/transcribe_recording.py writes out a test call with times.

---

## 16. Decisions from the plan review (5 Dec 2026)
| # | Decision | Where applied |
|---|---|---|
| D0 | Claude Code runs on the user's laptop in the `rakshak-guardian` folder and never commits, pushes or changes GitHub. The Link Checker files (`link_fetcher`, `link_checks`, `link_analyzer`) are on GitHub in `nitishgautam48/suraksha-ai`, so Prompt S imports them. | CLAUDE.md, Prompt S |
| D1 | Step 1 **disables** gamification / habits / learning / EDUCATOR (UI, routes, XP calls removed) and **keeps the DB tables**. Code and tables are deleted in a later cleanup (step 8) once tests pass. | §4, §12 |
| D2 | Test one Asterisk call with audio on day one: SIP over TCP, external address = laptop LAN IP, RTP 10000–10100 mapped. If Docker audio fails, run Asterisk in WSL2. | §10.2 |
| D3 | Accept the self-signed wss certificate once in the demo browser; document it in `docs/ASTERISK_SETUP.md`. | §10.2 |
| D4 | Whisper **small** is approved. Call control uses **httpx + websockets**, not `ari-py`. | §10.2 |
| D5 | Urgent safety advice first, then a one-line consent ("Reply YES…"); STOP withdraws. | §9 |
| D6 | SMS limits: 160 / 70 characters single part; 306 / 134 for 2 parts (English / Hindi); max 2 parts. | §10.1 |
| D7 | `cases:approve` is not inheritable; a test proves ADMIN gets 403 on approve. | §8 |
| D8 | Keep the existing Ollama Docker volume (no 10 GB re-download). | §5 |
| D9 | Every statistic has a source link in README and deck. | §2, §12 step 7 |
| D10 | Confirm the Indic Parler-TTS licence before use; XTTS is the fallback. | §10.2, §14 |
| D11 | Build order: steps 1–4, then 6, then 5, then 7, then 8 (cleanup). | §12 |
| D12 | (6 Dec 2026, user) SMS and calls are a natural back-and-forth, not keywords or a keypad menu: calls start with "tell me what happened" and free speech; one shared understanding step (rules first, local LLM fallback within a time limit, fixed intents only) serves SMS and calls, so WhatsApp / a real number are new adapters later. Hybrid AI (the demo laptop has an NVIDIA GPU); keywords and keypad stay as a backup. | §9, §10 |
| D13 | (7 Dec 2026, user) Groq may serve the call / SMS conversation (`LLM_PROVIDER=groq`) and call speech-to-text (`STT_PROVIDER=groq`, Whisper large-v3): each opt-in, off by default, free tier, key only in `.env`. Text is masked first (phone, UPI ID, e-mail, UTR / account numbers); audio cannot be masked, so with STT on Groq the caller's voice leaves the laptop. Any failure falls back to Ollama / local Whisper at once (no internet needed for a demo). Fact extraction, scam analysis and embeddings stay local. Gemini's free tier is not used for victim data. Exception to "no paid APIs / local only" (§2). | §9, §10 |
