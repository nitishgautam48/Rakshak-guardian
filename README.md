# Rakshak Guardian: golden-hour help for UPI fraud victims

**Code Relay 5.0 · AI for Bharat · FinTech & Financial Inclusion (fraud triage + scam warning)**

Rakshak Guardian helps two kinds of people:

1. **Someone who received a suspicious message.** It says whether the message is a scam, and why, in
   plain words and in the person's language.
2. **Someone who has just lost money.** It walks them through the first hour after the fraud: what to
   do now, a complaint ready for a human officer, and updates by SMS.

It works by SMS and by phone call as well as in a web app, so a person on a basic keypad phone gets the
same help. Every AI model runs locally. There are no paid APIs, and victims' data never leaves the
server.

> **Built on our earlier open-source project Suraksha AI** (an investor-protection assistant). From it
> we kept the scam detection, Link Checker, privacy masking, guardrails and score fusion. New for Code
> Relay: the golden-hour case flow, the SMS and voice channels (Asterisk), the responder desk with human
> approval, the mock NCRP / bank / Chakshu integrations, the failure paths, and the Hindi / Hinglish
> accuracy work. The investor-education parts (lessons, quizzes, XP, habit tracker, educator role)
> were removed.

**Links:** demo video: _add link_ · pitch deck: _add link_ · Agent Card: _add link_

---

## 1. The problem

Statistics (decision D9: every number has a source. Click each link and check it before you quote it):

| Fact | Source |
|---|---|
| 24,02,579 financial-fraud complaints were registered on the National Cybercrime Reporting Portal (NCRP) in 2025, up from 19,18,835 in 2024. Victims reported ₹22,495 crore lost in 2025. | News report of a parliamentary answer: [News Karnataka, Feb 2026](https://newskarnataka.com/india/over-24-lakh-cyber-fraud-complaints-reported-in-2025/21022026) |
| The Citizen Financial Cyber Fraud Reporting and Management System (CFCFRMS), which banks use to freeze money quickly once a fraud is reported, had saved more than ₹7,130 crore across more than 23 lakh complaints. | Ministry of Home Affairs, Lok Sabha reply, 16 Dec 2025: [mha.gov.in](https://www.mha.gov.in/MHA1/Par2017/pdfs/par2025-pdfs/LS16122025/2645.pdf) |
| By 31 Dec 2025 that figure was more than ₹8,189 crore. | PIB press release: [pib.gov.in](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2205201&reg=3&lang=1) |
| The toll-free helpline **1930** exists so victims can report financial cyber fraud straight away. | Same MHA reply as above |

Money can only be frozen while it is still moving between accounts. So **the minutes right after the
fraud decide whether any of it comes back**. This is the "golden hour". We do not quote a fixed number
of minutes, because we found no official source for one.

**The last user** is an elderly or first-time UPI user, often on a basic phone, who:

- does not recognise the scam in time ("approve this request to receive your refund");
- after losing money, does not know where to report, or loses time finding out;
- gives an incomplete complaint over the phone (no UTR, no time, no UPI ID), so the bank cannot act;
- hears nothing back and gives up.

## 2. What it does

SMS and calls are a **conversation, not a form or a menu** (decision D12). People write or say what
happened in their own words, in Hindi, Hinglish or English ("mere account se 20000 kat gaye", "ye message
sahi hai kya?", "meri complaint ka kya hua", "officer se baat karni hai"). Side questions ("paise wapas
milenge?", "UTR kya hota hai?") are answered and the conversation goes back to where it was. Fast rules
understand most messages instantly. The local AI (GPU) helps only with what the rules miss, within a time
limit, and only chooses among fixed actions. Keywords (FRAUD, YES, STATUS, STOP) and the phone keypad
still work as a backup. The same engine serves SMS and calls; a WhatsApp webhook or a real phone number
will be one more adapter (`backend/services/understand.py`, `conversation.py`).

| For the person | How |
|---|---|
| **Check a message** | Forward it by SMS to the demo number **1930X**, paste it in the app, or read the link out on a call. The reply says DANGER / careful / looks normal with the specific reason ("sbi-kyc-update.xyz is not SBI's website", "approving this collect request SENDS Rs 4,999"). Rules and link checks answer even when the AI is down. |
| **Report a loss** | Say or write what happened (or SMS **FRAUD**), by SMS or on a call to **1930** (Asterisk). Urgent advice comes first ("call 1930 now, block your card"). Then it asks for consent ("haan" / "yes"): nothing is stored before yes. At most 5 short questions follow, asking only for what is missing (amount, time, UTR, where the money went), in any language or Hinglish ("bees hazar gaye 10 min pehle"). The facts are read back (amounts in words) for the person to confirm. |
| **Get updates** | An SMS at every step: case received, under review, details needed, filed with the acknowledgement number, bank hold requested. **STATUS 4821** on SMS, or option 3 on the call. A missed or dropped call gets a call-back. |
| **Assisted mode** | A trusted family member gets one SMS when a report is left half-way. Elder mode in the app. Say "officer se baat karni hai" (or press 0) on a call to reach a human. |

| For the responder (district cyber cell / 1930 operator) | How |
|---|---|
| **Queue** | Cases sorted by rules-only priority with reasons ("22 min left in golden hour · ₹48,000 · age 67") and a live timer. |
| **Case card** | A plain summary, each field next to the text it came from and its confidence, missing fields, messages sent, and the full audit trail. |
| **Decide** | Approve (optionally after editing), ask the victim, reject (reason required) or escalate. **Only a human responder files.** The AI never files and never sets priority. Approving files with the mock NCRP portal, requests a mock bank hold and sends a mock Chakshu report. |

## 3. Architecture

```
 Basic phone ── SMS ──► /phone SMS simulator (1930X)  ┐
 Softphone / browser ── call 1930 ──► Asterisk 20     ├─► Channel gateway  (request saved first, idempotent)
   (Linphone 1001/1002, WebRTC 1003)   │  ARI         │        │
                         call control (Python, httpx + websockets; Whisper speech-to-text, XTTS voice)
 Web app (smartphone, elder mode) ────────────────────┘        │
                                                               ▼
                    masking (OTP / card / Aadhaar hidden) → rules + link checks → local LLM (Ollama,
                    llama3.1:8b, optional) → score fusion: the AI can raise the rules' score, never lower it
                                                               │
                    dialog service: consent, ≤5 questions, values checked in code, read-back
                                                               │
                    incident service: case number, golden-hour deadline, rules-only priority, audit log
                                                               │
                    responder desk ── human approves ──► mock NCRP · mock bank hold · mock Chakshu
                                                               │
                    notifications + follow-ups (Celery): status SMS, call-backs, SLA alerts, retries
 Data: PostgreSQL · Redis · ChromaDB     Monitoring: Prometheus + Grafana (alerts when the API, AI,
                                         Redis or database is down)
```

Failure design (details in [docs/FAILURE_DRILL.md](docs/FAILURE_DRILL.md)):

- **AI down or slow:** a rules-only verdict and case within 15 s. The desk shows "facts read by the
  rules only".
- **Call dropped:** the report is saved as a case, the person gets a call-back, and the trusted
  contact gets an SMS.
- **Backend down:** Asterisk plays "call 1930 now", records the caller, and calls back when the backend
  recovers.
- **Integration fails:** retries, then the case is shown to a human.

## 4. Judge quick start

Needs Docker Desktop and about 25 GB of disk (the AI models are about 11 GB). The app works before
the models finish downloading, using rules only.

```bash
git clone <this repo> && cd rakshak-guardian
cp .env.example .env
docker compose up -d --build                         # first run builds images and pulls models
docker compose exec backend python scripts/seed_demo.py   # demo story: Ramesh, 65, Kota + a full desk
```

| Open | What |
|---|---|
| http://localhost:3000/phone | SMS thread with 1930X and the call simulator, no login needed. |
| http://localhost:3000 | The web app. Responders: **Log in → "Responder / authority"** (or the footer link *Responder login*), `responder@example.com` / `ChangeMe123` → the **responder console** (Overview, Case Desk). |
| http://localhost:8025 | Mailpit: the simulated SMS and emails. |
| http://localhost:8000/docs | API (Swagger). |

Real voice calls (Asterisk, Linphone, browser phone): `docker compose --profile voice up -d --build`
after the setup in [docs/ASTERISK_SETUP.md](docs/ASTERISK_SETUP.md).

## 5. Demo walkthrough (the 3-minute video)

1. **Check a message.** On `/phone`, send the fake SBI KYC SMS with its link → DANGER, with the reason
   (the link is not SBI's site). Send a genuine bank debit alert → "this looks like a normal bank
   alert".
2. **Report a loss by voice.** Call 1930 from Linphone as Ramesh (softphone 1001). "बताइए, आपके साथ क्या
   हुआ?" → "mere account se bees hazar kat gaye das minute pehle" → urgent advice → "haan ji" → "UTR kya
   hota hai?" (answered, then the question again) → "nahi hai" → the UPI ID → read-back → "haan, sahi
   hai" → "registered as case 4821", and the SMS arrives.
3. **Live human approval.** Responder Desk: Ramesh's case is on top with the golden-hour timer and
   reasons. Check the fields against the source text → **Approve**.
4. **Status.** The thread shows "filed, acknowledgement MOCK-NCRP-…, bank hold requested". Send
   `STATUS 4821`.
5. **Failure path.** Stop the AI (`docker compose stop ollama`) → a new scam SMS still gets a
   rules-based verdict, and a FRAUD report still becomes a case marked "rules only". Or hang up
   mid-report → the case is saved, a call-back comes, and Ramesh's son gets an SMS.

## 6. What is simulated

| Part | In this prototype | In real use |
|---|---|---|
| SMS | `/phone` page and Mailpit. Only `+91 90000…` demo numbers are answered. | An SMS gateway (signed webhook already supported: `X-Rakshak-Signature`). |
| Phone number 1930 | Asterisk on the laptop. Callers use Linphone (Wi-Fi, no SIM) or the browser phone. | A SIP trunk / Exotel number into the same Asterisk (finals). |
| NCRP complaint, bank hold, Chakshu report | Mocks with realistic fields, random delay and failures. References start with `MOCK-`. | There is no public API for third-party NCRP filing: an officer's own access in a pilot, I4C onboarding at scale. |
| Call-backs | Shown in the `/phone` thread, or they ring the softphone (`VOICE_CALLBACK_MODE=asterisk`). | Outbound calls through the trunk. |

## 7. Synthetic data statement

No real victim data is used anywhere. All test and demo data is synthetic or from public material:

- **Demo story** (`scripts/seed_demo.py`): Ramesh, 65, Kota, and six other victims with names and
  cities from Faker `en_IN` (fixed seed). Phone numbers are in the `+91 90000 xxxxx` range, UPI IDs end
  in `@demo`, UTRs are random 12-digit numbers, and filing references start with `MOCK-`.
- **Scam examples**: `backend/ai/eval/dataset.jsonl` (132 hand-written messages) and
  `backend/ai/eval/synthetic_draft.jsonl` (50 Hindi / Hinglish / English drafts from
  `scripts/generate_synthetic.py`, marked *needs review* and kept out of the dataset until approved).
- **Knowledge base**: public RBI, NPCI, I4C and SEBI awareness material (`backend/rag/knowledge/`).

## 8. Accuracy

Rules only, on the holdout split (messages the rules were not tuned on): warning-level precision 1.00
and recall 1.00. Scam-level (score ≥ 50) recall is 0.55: messages with one red flag get the warning
reply instead. With 50 new Hindi / Hinglish / English examples, recall went from 0.75 to 1.00 after
adding Hindi and Hinglish patterns. There is one known false alarm. Full tables, misses and the
command for the run with the LLM: [docs/EVALUATION.md](docs/EVALUATION.md).

## 9. Honest limits

- **No public API for filing on NCRP** by a third party: the demo uses mocks with real fields; a pilot
  needs an officer's own access; scale needs I4C onboarding.
- **SMS is simulated**, and calls come from softphones until a real number is connected (finals).
- **Accuracy comes from hand-written test data** (182 messages). Real-world performance is not
  measured yet.
- **Reporting fast improves the chance of recovery. It does not guarantee a refund**, and the app
  never promises one.
- **XTTS-v2 voice weights are non-commercial** (Coqui Public Model License). Replace them before any
  paid deployment. **Indic Parler-TTS** stays off until its licence is confirmed (decision D10).
- **Legal review is needed** before real use: DPDP Act 2023, the privacy notice, consent wording.
- The Hindi interface, SMS templates in 12 languages and call prompts are drafts that need review by
  native speakers.

## 10. Open-source stack and licences

Everything runs locally. Rows marked *check* were not confirmed: check each licence on the project's
page before production use.

| Project | Use in Rakshak Guardian | Licence |
|---|---|---|
| **Phone and SMS** | | |
| Asterisk 20 | Answers 1930: menu, keypad, recording, call-back, transfer to the responder | GPL v2 |
| Linphone | Free softphone (laptop or phone, Wi-Fi, no SIM) for demo calls | GPL v3 |
| JsSIP 3.10.1 | Browser phone on `/phone` (WebRTC to Asterisk) | MIT |
| httpx + websockets | Call-control program talking to Asterisk's REST interface (ARI) | BSD |
| Mailpit | Catches simulated SMS and emails in development | MIT |
| **AI and language** | | |
| Ollama | Runs the AI models locally | MIT |
| Llama 3.1 8B | Scam analysis, explanations, reading complaint details from speech or text | Llama 3.1 Community Licence |
| Gemma 2 9B | Translating replies into Indian languages | Gemma Terms of Use |
| nomic-embed-text | Embeddings for the safety knowledge base | Apache 2.0 |
| OpenAI Whisper (small) | Speech-to-text for callers in Hindi and English | MIT |
| Coqui TTS + XTTS-v2 | Spoken replies for the parts that change (amounts, case numbers) | MPL 2.0; XTTS-v2 weights non-commercial |
| AI4Bharat Indic Parler-TTS | Optional: more natural fixed prompts (off by default, D10) | *check* |
| Tesseract OCR | Reading text from scam screenshots and PDFs | Apache 2.0 |
| **Backend, data and operations** | | |
| FastAPI | API, channel gateway, case and responder endpoints | MIT |
| PostgreSQL | Main database: users, cases, audit log, conversations | PostgreSQL Licence |
| Redis (`redis:7-alpine`) | Cache, live conversation state, job queue | *check*: 7.2 and older are BSD-3; 7.4+ are RSALv2 / SSPLv1 |
| Celery | Background jobs: call-backs, status SMS, escalations, retries | BSD |
| ChromaDB | Vector store for the knowledge base | Apache 2.0 |
| React | Web app, SMS chat box, responder desk | MIT |
| Caddy | HTTPS reverse proxy (optional `https` profile) | Apache 2.0 |
| Prometheus + Grafana | Monitoring and alerts | Apache 2.0 / AGPL v3 |
| Docker Compose | Runs the whole stack with one command | Apache 2.0 |
| pytest, Playwright | Automated and browser tests | MIT / Apache 2.0 |
| **Demo data** | | |
| Faker (`en_IN`) | Names and cities for the demo persona and desk | MIT |

Not open source, finals only: Exotel (a real phone number and SMS). Llama and Gemma are open-weight
models under their own licences.

---

# Reference

Everything below is the detailed technical reference: hardware, services, the scam-detection
pipeline, API, modules, privacy, operations and development.

## Setup details

* Every setting in `.env.example` has a working default. It also creates an admin
  (`admin@example.com` / `ChangeMe123`) and the demo responder (`responder@example.com` /
  `ChangeMe123`): change these before any deployment.
* Readiness (DB, Redis, Ollama models, ChromaDB): http://localhost:8000/health/ready · end-to-end
  check: `python3 scripts/smoke_test.py http://localhost:8000` · model download:
  `docker compose logs -f ollama-init`.
* Already ran Suraksha AI on this machine? Set `OLLAMA_VOLUME_NAME=suraksha-ai_ollama` and
  `MODELS_VOLUME_NAME=suraksha-ai_models` in `.env` (check with `docker volume ls`) to reuse the
  downloaded models instead of fetching ~11 GB again.
* Optional profiles: `voice` (Asterisk, see [docs/ASTERISK_SETUP.md](docs/ASTERISK_SETUP.md)),
  `monitoring` (Grafana on http://localhost:3001), `https` (Caddy), `offsite` (backup copies).
* Until the models are downloaded, analysis runs on the rule engine (`engine.llm_used: false`).

### Hardware

| Machine | Works? | Notes |
|---|---|---|
| 16 GB RAM + 8 GB NVIDIA GPU (RTX 4060 / 3060 Ti / 4060 Ti 8 GB) | **Yes, recommended minimum** | Use the GPU override (below). Answers in roughly 2–10 s |
| 16 GB RAM, no GPU | Yes, slowly | LLM answers take 30–90 s; set `WEB_CONCURRENCY=1`, or `INSTALL_VOICE=false` if RAM runs out |
| 32 GB RAM and/or 12 GB+ GPU | Comfortably | Can raise `OLLAMA_NUM_PARALLEL` / `OLLAMA_MAX_LOADED_MODELS` to 2 |

Disk: about 25 GB (images ~8 GB with voice, models ~11 GB, and Docker build cache).

**Running on 16 GB RAM + an 8 GB GPU (e.g. RTX 4060)**

1. Start with the GPU override so Ollama runs on the graphics card:
   `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d`
   * Linux: install the NVIDIA driver and the NVIDIA Container Toolkit.
   * Windows: Docker Desktop with the WSL 2 backend and a current NVIDIA Game Ready / Studio driver
     (no CUDA install needed inside WSL).
   * Check that Docker sees the GPU: `docker compose exec ollama nvidia-smi` should list the card,
     and after the first analysis `docker compose exec ollama ollama ps` should show `100% GPU`.
2. Windows only: WSL 2 gives Docker **half of your RAM (8 GB) by default**, which is too little.
   Create `%UserProfile%\.wslconfig` with:
   ```ini
   [wsl2]
   memory=12GB
   swap=8GB
   ```
   then run `wsl --shutdown` and restart Docker Desktop.
3. In `.env`, set `WEB_CONCURRENCY=1`. Each API process loads its own Whisper + Coqui voice models
   (about 2.5 GB of RAM) the first time voice is used, and one process is plenty for one user.

What the defaults already do for an 8 GB card: one LLM plus the small `nomic-embed-text` embedding
model (~0.5 GB) in VRAM at a time (`OLLAMA_MAX_LOADED_MODELS=2`), one request at a time, flash
attention and an 8-bit KV cache.

* `llama3.1:8b` (scam analysis, chat, voice) needs ~4.9 GB + ~1 GB cache and fits fully on the GPU.
* `gemma2:9b` (translating replies into Indian languages) needs ~5.4 GB + cache. That is close to the
  8 GB limit, so Ollama may keep a few layers on the CPU.
* When a translation follows a scan, Ollama unloads one LLM and loads the other. The first request
  after a switch waits an extra 3–10 s.
* Whisper, Coqui and Tesseract run on the CPU, so the GPU stays free for the LLMs.

**Single-model option:** to skip the swap and the extra 5.4 GB download, set
`OLLAMA_SECONDARY_MODEL=llama3.1:8b` and remove `gemma2:9b` from `OLLAMA_PULL_MODELS`. Everything gets
faster; Indian-language translations may read slightly less naturally.

Expected RAM use with this setup: about 6–8 GB for the containers once voice has been used, plus
Windows and a browser. Stop the optional `monitoring` profile if memory is tight.

### Services

| Service | Image | Purpose |
|---|---|---|
| `postgres` | postgres:16-alpine | Primary database |
| `redis` | redis:7-alpine | Cache, rate-limit storage, token revocation, Celery broker |
| `ollama` | ollama/ollama | Local LLM runtime (port 11434) |
| `ollama-init` | ollama/ollama | One-shot pull of `nomic-embed-text`, `llama3.1:8b`, `gemma2:9b` |
| `chromadb` | chromadb/chroma | Vector database for RAG |
| `backend` | built from `backend/Dockerfile` | FastAPI app: runs migrations, seeds, then serves on :8000 |
| `worker` | same image | Celery worker + beat (case messages, call-backs, SLA alerts, follow-ups, RAG ingestion) |
| `mailpit` | axllent/mailpit | Local SMTP catcher; web inbox on 127.0.0.1:8025 |
| `frontend` | built from `frontend/Dockerfile` (nginx) | Web app on :3000, proxies `/api/` to the backend on the same origin |
| `db-backup` | postgres:16-alpine | Daily `pg_dump` + archive of uploads/knowledge into `./backups` |
| `asterisk`, `callcontrol` | profile `voice` | Phone system for calls to 1930 and the Python call-control app (docs/ASTERISK_SETUP.md) |
| `prometheus`, `grafana` | profile `monitoring` | Metrics, alert rules and a provisioned dashboard |
| `caddy` | profile `https` | Reverse proxy with automatic Let's Encrypt certificates |
| `backup-offsite` | profile `offsite` (rclone) | Copies `./backups` to S3 / B2 / Drive / SFTP hourly |

---

## Architecture

```
   web app (nginx :3000, same-origin /api proxy)
                 │
            ┌────▼─────── FastAPI (backend) ─────────────┐
            │ security middleware: request-id, audit log, │
            │ security headers, CORS, rate limit (Redis)  │
            │ JWT / Google OAuth / phone OTP  ·  RBAC      │
            ├─────────────────────────────────────────────┤
            │ routers → services                           │
            │  scan/analyze ─► OCR (Tesseract, PyMuPDF)     │
            │               ─► clean text ─► rule engine    │
            │               ─► Ollama llama3.1 (JSON) ─► fuse│
            │  chat/voice   ─► guardrail ─► RAG (Chroma +   │
            │                  nomic-embed) ─► Ollama ─► guardrail
            │  voice        ─► Whisper STT … Coqui TTS      │
            │  channels     ─► dialog ─► incidents ─► desk  │
            └───────┬───────────────┬───────────────┬──────┘
                PostgreSQL        Redis ◄── Celery worker/beat
```

### Scam-detection pipeline (Modules 1–3)

`OCR → content cleaning → rule-based risk detection → LLM analysis → score fusion`

1. **OCR**: Tesseract (`eng+hin+guj+mar`) with screenshot preprocessing (upscaling, dark-mode
   inversion, autocontrast). For PDFs, embedded text is used where present and scanned pages are
   rasterised and OCR'd.
2. **Cleaning**: Unicode normalisation, removal of zero-width characters and WhatsApp timestamps.
3. **Rule engine** (`backend/ai/patterns.py`): 22 explainable detectors in English, Hinglish and
   Hindi. They cover guaranteed returns, unrealistic profits, Ponzi referral income, fake advisers,
   pump language, impersonation, "digital arrest", OTP/PIN requests, phishing, lottery bait,
   advance-fee demands, task-job scams, "sent by mistake" refund tricks, payment deadlines, secrecy
   requests, urgency, FOMO, fear, emotional manipulation, fake success stories, payment requests and
   missing disclosures. Link analysis checks look-alike bank domains, shorteners, raw IPs, punycode
   and risky TLDs. Negation handling and "awareness context" damping stop genuine warnings such as
   "never share your OTP" or a cyber-safety tip from being flagged.
4. **LLM** (`llama3.1:8b`, JSON mode): returns a calibrated score, categories, reasons and an
   explanation in the user's language. Results are cached in Redis.
5. **Fusion**: `final = max(rules, (1-w)·rules + w·llm)` with `w = RISK_LLM_WEIGHT` (0.6), so a strong
   rule hit is never diluted. Levels: `low` < 25 ≤ `medium` < 50 ≤ `high` < 75 ≤ `critical`
   (configurable with `RISK_*_THRESHOLD`).

High or critical results and dangerous links create **SafetyAlerts** automatically.

Risk categories: Ponzi Scheme, Guaranteed Returns, Fake Advisor, Pump and Dump, Impersonation,
Phishing, Urgency Manipulation, Social Engineering.

### Detection quality and calibration

`backend/ai/eval/dataset.jsonl` holds 132 labelled messages: 76 scams across all categories and 56
legitimate messages. The legitimate set deliberately includes hard negatives, such as genuine bank OTP
SMS, debit alerts and awareness posts that quote scam phrases. A third of the examples are a
**holdout** split that was set aside before tuning and is only used for reporting.

Rule engine alone (no LLM), at the default thresholds:

| Split | Warning (≥ medium) precision / recall | Scam (≥ high) precision / recall |
|---|---|---|
| tune (97) | 1.00 / 1.00 | 1.00 / 0.73 |
| holdout (35) | 1.00 / 1.00 | 1.00 / 0.55 |

**Caveat:** every example was written by hand, so these numbers show the engine generalises within
that style, not how it will do on real-world traffic. The gap between tune and holdout at the "high"
level shows where more tuning would only overfit. With Ollama running, the LLM layer raises scores
further.

To grow the dataset with real data:

1. Users mark results right or wrong with `POST /analyze/history/{id}/feedback`. Sharing the message
   excerpt requires `share_text: true`, which is explicit consent.
2. Admins review likely false positives and negatives with `GET /admin/feedback?disagreements_only=true`.
3. `GET /admin/feedback/export` downloads consented examples in the dataset format.
4. `python scripts/evaluate_risk.py --dataset feedback.jsonl --split all --calibrate` reports
   precision and recall, misses per category, and a suggested `RISK_MEDIUM_THRESHOLD`. Add `--llm` to
   score with the full hybrid engine.

`tests/test_risk_quality.py` is a CI quality gate: precision must stay ≥ 0.95, recall ≥ 0.90, and no
legitimate message may reach "high".

### RAG

Pipeline: `documents (PDF / Markdown / text / HTML) → loaders → markdown-aware chunking (900 chars,
150 overlap) → nomic-embed-text → ChromaDB`. At query time, the top-k chunks above a relevance
threshold are injected as numbered context, and the model must cite them as `[1]`, `[2]`. PDF chunks
keep their **page number**, so sources come back as, for example, "RBI booklet, page 2".

Every indexed document is tracked in the `knowledge_documents` table with its status, chunk count,
page count and any error. Re-indexing a document replaces its old chunks, so edits never leave stale
passages behind. There are three origins:

* **bundled:** `backend/rag/knowledge/*.md` are seven short summaries written for this project. They
  are a starting point, not the official text.
* **upload:** an admin uploads official documents with
  `POST /admin/knowledge/documents` (multipart: `file`, `title`, `source`, `url`, `topic`). Scanned
  PDF pages are OCR'd.
* **fetched:** list official PDF or page URLs in `backend/rag/sources.json` (format in
  `sources.example.json`), then call `POST /admin/knowledge/fetch` or run
  `python scripts/ingest_knowledge.py --fetch`. The fetcher accepts HTTPS only, refuses private or
  internal addresses (SSRF protection), re-checks every redirect, and caps size at `KNOWLEDGE_MAX_MB`.

**Recommended next step:** replace the bundled summaries with the regulators' own current documents.
For example, upload SEBI investor-awareness booklets, the RBI "BE(A)WARE" fraud booklet, NCFE
financial-literacy material and I4C cyber-hygiene guides. Admins can list, re-index or delete
documents under `/admin/knowledge/documents`.

---

## API

All endpoints except `/health*`, `/languages` and the public `/auth/*` calls (register, login, google,
phone OTP, refresh, password reset) need
`Authorization: Bearer <access_token>`.

| Method | Path | Module | Description |
|---|---|---|---|
| POST | `/auth/register` | Auth | Email + password sign-up, returns tokens |
| POST | `/auth/login` | Auth | Login, returns access + refresh tokens |
| POST | `/auth/google` | Auth | Google ID-token login (OAuth / OIDC) |
| POST | `/auth/phone/request-otp` · `/auth/phone/verify` | Auth | Phone + SMS OTP sign-up / login (no password) |
| POST | `/auth/phone/link/request` · `/auth/phone/link/confirm` | Auth | Add and verify a phone on an existing account |
| POST | `/auth/refresh` | Auth | Rotate tokens (old refresh token revoked) |
| POST | `/auth/logout` | Auth | Revoke tokens |
| POST | `/auth/verify-email/request` · `/auth/verify-email/confirm` | Auth | Send / confirm the email-verification link |
| POST | `/auth/password/forgot` · `/auth/password/reset` | Auth | Emailed single-use reset link → new password (signs out all sessions) |
| POST | `/auth/password/change` | Auth | Change password while logged in (other sessions signed out) |
| GET/PATCH/DELETE | `/auth/me` | Auth | Profile (name, language, city, user type, add email), account deletion |
| GET/PATCH | `/me/preferences` | Prefs | Elder mode, theme, text size, voice, notifications, privacy |
| GET | `/languages` | i18n | The 12 languages with OCR / speech-to-text / server-voice support flags |
| POST | `/scan/image` | 1 | Screenshot/photo → OCR → analysis (`async=true` queues it on Celery) |
| POST | `/scan/pdf` | 1 | PDF → text/OCR → analysis |
| POST | `/scan/text` | 1 | Any pasted text |
| POST | `/analyze/message` | 2 | WhatsApp message analyzer |
| POST | `/analyze/message-image` | 2 | Chat screenshot → OCR in memory (never stored) → message analysis |
| POST | `/analyze/link` | 3 | Link Checker: open an Instagram / YouTube / Telegram / X / web link, fact-check its claims, reasoned verdict |
| POST | `/analyze/social` | 3 | Paste a caption / transcript instead: highlighted manipulation tactics |
| GET | `/analyze/history[/{id}]` | 1–3 | Your past analyses |
| POST | `/analyze/history/{id}/feedback` | 1–3 | "Was this right?", the labelled data used for calibration |
| GET | `/analyze/history/{id}/report` | Report | Complaint summary (English, for the police portal) + steps for 1930, cybercrime.gov.in, Chakshu, bank, SEBI SCORES |
| POST | `/analyze/history/{id}/reported` | Report | Mark that the user started reporting (impact metric) |
| POST | `/analyze/history/{id}/incident` | Cases | "Report this scam": open a golden-hour case pre-filled from the message |
| POST | `/incidents` · GET `/incidents/mine` | Cases | Report a loss (any facts known so far) · your cases |
| GET · PATCH | `/incidents/{id}` | Cases | Case with priority reasons, missing fields and audit history · add details (victim while draft) |
| POST | `/incidents/{id}/submit` | Cases | Victim confirms + consents → `awaiting_approval` (or `awaiting_info` if details are missing) |
| POST | `/incidents/{id}/approve` | Cases | RESPONDER only, optional `changes` (edit + approve): file with mock NCRP, then mock bank hold and Chakshu (retries; 503 if NCRP stays down) |
| GET | `/incidents/queue[?include_closed=true]` | Cases | Responders / admins: submitted open cases, most urgent first (drafts stay private) |
| POST | `/incidents/{id}/reject` · `/escalate` · `/ask` | Cases | Responder actions: reject or escalate (reason required), ask the victim one question (sent by SMS) |
| GET | `/incidents/status?case_no=&phone=` | Cases | Public status by case number + phone (no personal data) |
| POST | `/channels/sms/inbound` | Channels | Inbound SMS `{from, text, message_id?}`: signed gateway webhook, or the simulator (demo numbers only); returns `request_id`, `duplicate`, `replies` |
| GET | `/channels/sms/outbox?caller=&after=` | Channels | SMS thread of a demo number (what the `/phone` page shows) |
| GET | `/channels/details/{token}` | Channels | Full explanation behind an SMS verdict (signed link, no login) |
| POST | `/channels/voice/event` | Channels | Call event `{event: call_start/missed_call/digits/speech/hangup/transfer_failed, from, call_id, digits?, text?, language?, event_id?}` from the signed call-control app (or the `/phone` simulator for demo numbers / extensions) → `say` lines, `expect`, `hangup`, `transfer`, `case_no` |
| POST | `/channels/voice/callbacks/claim` · `/channels/voice/callbacks/{id}/result` | Channels | Signed call-control app only: take due call-backs (with the lines to speak) · report answered / no answer (retried) |
| POST · GET | `/mock/ncrp/complaints[/{ack}]`, POST `/mock/bank/hold`, POST `/mock/chakshu/report` | Mock | Synthetic NCRP / bank / Chakshu (responders and admins) |
| POST | `/chat` | RAG | Grounded safety assistant |
| GET | `/chat/history` | RAG | Conversation history |
| POST | `/voice/chat` | 5 | Audio → Whisper → Ollama → Coqui TTS |
| GET | `/dashboard` | Dash | Checks by risk level, threats caught, recent checks, alerts, checks per week |
| GET | `/alerts` | Dash | Safety alerts (`/alerts/{id}/read`, `/alerts/read-all`) |
| GET/POST/PATCH/DELETE | `/contacts[/{id}]` | Family | Up to 5 trusted contacts, one primary |
| POST | `/help/alert` · GET `/help/history` | Family | "Get Help": SMS trusted contacts (+ optional location) and show 1930 / 112 |
| GET · PUT | `/family/readiness[/{item}]` · GET `/family/readiness/summary` | Family | Nominee & family-readiness checklist (no numbers or amounts stored) and a shareable summary |
| POST | `/voice/command` | Voice | Voice navigation: phrase (text or audio) in any of the 12 languages → app command |
| GET | `/tasks/{task_id}` | — | Poll an async scan |
| GET | `/me/export` | — | Download your data as JSON |
| GET | `/privacy` · POST `/me/consent` | Privacy | Plain-language privacy notice (12 languages) and consent; content endpoints return 428 until accepted |
| GET/PATCH | `/admin/users…`, `/admin/audit-logs` | Admin | RBAC-protected administration |
| POST | `/admin/knowledge/ingest` | Admin | Re-index every knowledge document |
| GET/POST/DELETE | `/admin/knowledge/documents[/{id}[/reingest]]` | Admin | List, upload, re-index or remove documents |
| POST | `/admin/knowledge/fetch` | Admin | Download and index official documents (one URL, or `sources.json`) |
| GET | `/admin/feedback[/export]` | Admin | Review user feedback, export the labelled JSONL |
| GET | `/admin/impact` | Admin | Anonymous impact numbers: checks by risk level, reports started, family alerts, cases opened and filed, users by language |
| GET | `/metrics` | Ops | Prometheus metrics (optionally behind `METRICS_TOKEN`; blocked by Caddy) |

### Examples

```bash
API=http://localhost:8000
TOKEN=$(curl -s -X POST $API/auth/register -H 'Content-Type: application/json' \
  -d '{"name":"Asha","email":"asha@example.com","password":"Passw0rd!x","language":"hi"}' | jq -r .access_token)

# Module 2 - WhatsApp message
curl -s -X POST $API/analyze/message -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"message_text":"Guaranteed 5% daily returns! Only 3 slots left. Pay Rs 999 to win@ybl"}' | jq

# Module 1 - screenshot
curl -s -X POST $API/scan/image -H "Authorization: Bearer $TOKEN" -F file=@whatsapp.png -F language=en | jq

# Module 3 - YouTube transcript
curl -s -X POST $API/analyze/social -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"platform":"youtube","text":"This multibagger will go to the moon 🚀🚀 I turned 10k into 5 lakh!"}' | jq '.segments'

# Module 5 - voice (Hindi)
curl -s -X POST $API/voice/chat -H "Authorization: Bearer $TOKEN" -F audio=@question.wav -F language=hi \
  | jq -r .audio_base64 | base64 -d > answer.wav
```

Sample `/analyze/message` response (abridged):

```json
{
  "risk_score": 98,
  "risk_level": "critical",
  "warning_flags": [
    {"key": "guaranteed_returns", "label": "Guaranteed returns", "category": "guaranteed_returns",
     "reason": "Promises guaranteed or risk-free returns...", "evidence": ["Guaranteed 5% daily returns"]}
  ],
  "explanation": "This looks like a scam...",
  "safe_practices": ["Treat any promise of guaranteed or fixed high returns as a red flag.", "..."],
  "highlights": [{"start": 0, "end": 27, "text": "Guaranteed 5% daily returns", "label": "Guaranteed returns"}],
  "engine": {"rule_score": 98, "llm_score": 95, "llm_used": true, "model": "llama3.1:8b"},
  "disclaimer": "Rakshak Guardian provides scam-awareness and financial-literacy information only..."
}
```

---

## Modules

* **Link Checker (3):** `POST /analyze/link` takes a link to an Instagram reel or post, a YouTube
  video or short, a Telegram channel or post, an X post, a WhatsApp chat or group invite, or any web
  page. The server opens it (`backend/ai/link_fetcher.py`) and reads the title, author, caption or
  description, the spoken words (YouTube subtitles, or a local Whisper transcript of short videos in
  the voice build) and the page text. It never logs in: when a platform hides a post behind a login,
  the result says so and suggests pasting the caption or a screenshot. Every request is SSRF-guarded:
  http(s) on ports 80/443 only, private / loopback / link-local addresses refused at every redirect,
  12 s timeout, 2 MB cap. Deterministic fact checks (`backend/ai/link_checks.py`) then test the claims:
  promised returns are compounded to a yearly figure ("3% daily" is about 48 lakh % a year), "turned
  10k into 5 lakh in 2 weeks" stories are checked the same way, SEBI-registration claims without an
  INA / INH number fail, trading calls without registration are flagged, payment to a personal UPI ID
  fails (a SEBI `@valid` handle passes), private WhatsApp / Telegram funnels and celebrity
  endorsements are flagged, and shortened links are followed to their real destination. The local LLM
  gets these checks as facts and returns a verdict, the claims it found with an assessment (false,
  misleading, unverifiable, plausible), red flags with quoted evidence, genuine signals and next steps.
  As everywhere, the AI can raise the rules score but never lower it, and advice sentences are removed.
  `yt-dlp` (metadata and subtitles, no download) is used for YouTube, Instagram and X when available.
  The caption / transcript analyzer is still available as "Paste text instead".
* **Message scanner without copy-paste (2):** one-tap *Paste & scan* (clipboard), pasting or dropping
  a screenshot straight into the box, *Screenshot* upload (`POST /analyze/message-image`: OCR in
  memory, the image is never stored), and *Speak it* (browser speech recognition). A pasted link is
  sent to the Link Checker automatically.
* **Senior tools only for seniors:** the Senior-mode switch and the "Elderly Protection" page are
  shown to users who signed up as senior citizens. Everyone else sees **Family Safety** (trusted
  contacts, Get Help, scam warnings) to protect their parents and grandparents, and can turn on
  *Larger text* in Settings.
* **Voice (5):** Whisper (`WHISPER_MODEL`, default `small`) transcribes all 12 languages. Coqui VITS
  speaks English replies and XTTS-v2 speaks Hindi; other languages need a voice in
  `TTS_CUSTOM_MODELS`, otherwise replies come back as text with `tts_note` explaining why (see
  [Languages](#languages)). XTTS-v2 is
  released under the Coqui Public Model License (non-commercial). The image sets
  `COQUI_TOS_AGREED=1`, so review that licence before any commercial use.
* **Read aloud (web app):** replies are spoken by the device's own voice, chosen by script (Devanagari
  → Hindi voice, otherwise Indian English; Google / Microsoft Natural voices preferred), in
  sentence-sized chunks so long answers are not cut off, with markdown, emoji and full URLs removed.
  If the device has no voice for the language (e.g. Windows without a Hindi voice), the app uses the
  server's Coqui voice (`GET /voice/tts` reports availability, `POST /voice/tts` returns WAV).
  `tests/e2e/read_aloud.py` checks both paths in a browser.
* **Story lessons:** narrated slide stories (the UPI collect-request story opens from **Scam stories**
  in the footer) and a product walkthrough behind **Watch Demo**.
  They run offline, with captions always shown and narration from the browser's built-in voice
  (Hindi needs a Hindi voice installed, e.g. Windows Settings → Time & language → Speech). Each
  story ends with links to official sources: RBI Kehta Hai, SEBI investor education, Cyber Dost
  (I4C) and cybercrime.gov.in.
* **Dashboard:** total checks split by risk level, threats caught, checks per week (8 weeks), recent
  checks and alerts, and a "Lost money just now?" golden-hour card (call 1930, block the account,
  cybercrime.gov.in).

---

## Phone login, family protection, elder mode and languages

### Phone + OTP login

* `POST /auth/phone/request-otp` → `POST /auth/phone/verify` signs a user in, or creates the account
  on first use (optional `name`, `language`, `city`, `user_type`). Numbers are normalised to E.164 (`DEFAULT_COUNTRY_CODE=91`).
  Email becomes optional; phone-only users can add an email later via `PATCH /auth/me`.
* OTPs are 6 digits, valid 5 minutes, stored in Redis only as an HMAC (keyed by `SECRET_KEY`), burned
  after 5 wrong attempts, with a 60 s resend cooldown and at most 5 per number per hour. If Redis is
  down, OTP login **fails closed** (503) rather than skipping checks. Requesting a code behaves the
  same whether or not the number already has an account.
* `SMS_PROVIDER` picks the gateway: `console` (log), `email_bridge` (development: each SMS appears in
  Mailpit as mail to `<number>@sms.rakshak.local`, the compose default), `webhook` (POST JSON to any
  gateway, including a self-hosted Android SMS gateway, which costs nothing), `twilio`, `msg91` or
  `fast2sms`. SMS is sent by the Celery worker with retries. **Commercial SMS to Indian numbers needs
  DLT registration** (entity, sender ID and approved templates) with your provider.

### Trusted contacts and "alert family"

* Up to 5 contacts with a relationship and one primary. Adding a contact sends them a courtesy SMS so
  they know who listed them.
* `POST /help/alert` (the app's **Get Help** button) texts every contact, optionally with a Google
  Maps link if the user shares location, and always returns the official helplines (1930 cyber
  crime, 112 emergency) plus a "call your primary contact" link. Limit: 3 alerts per 10 minutes.
* **Automatic alerts:** when a scan comes back *critical* (or *high* in elder mode), contacts get an
  SMS naming the risk category and asking them to call, at most once every 6 hours. This is on by default in elder mode and opt-in
  otherwise (`auto_alert_family` preference). The SMS never includes the scanned message itself.
* All alerts are logged in `help_requests` (`GET /help/history`).

### Elder mode and preferences

`/me/preferences` stores theme, text size, voice navigation, TTS autoplay, notification and privacy
switches. Turning on `elder_mode` also turns on large text and spoken answers unless the user chose
otherwise. Picking user type `senior_citizen` at sign-up switches it on. In elder mode:

* scan responses carry a `simple_verdict` (one short sentence, a single action and who to call),
  which the web app shows in big print with a "Call <contact>" button;
* chat answers are shorter and simpler;
* high-risk results also alert family automatically (above).

`auto_delete_scans` purges a user's analyses and uploads after 24 hours (hourly Celery job), and
`weekly_report` sends a short weekly summary.

### Languages

* **Web app interface: Hindi and English.** Every screen, button, message and detector reason is
  translated (`frontend/i18n/hi.json`, about 800 strings).
* **API and AI: 12 languages.** English, Hindi, Gujarati, Marathi, Tamil, Bengali, Telugu, Kannada,
  Malayalam, Punjabi, Odia and Assamese (`GET /languages`): answers, guardrails, privacy notice,
  report steps, readiness tips, voice commands and SMS. Adding another interface language means
  adding one `frontend/i18n/<code>.json` and the language to `LANGS` in `index.html`.

* **AI replies:** the analysis explanation and chat are generated in the user's language.
  `OLLAMA_LANGUAGE_MODELS` can route a language to a different local model.
* **Fixed strings** (refusals, verdicts, OTP and alert SMS, level names) live in
  `backend/i18n/strings/<code>.json`. English and Hindi are reviewed; **the other ten are drafts
  that need review by native speakers** before launch, and are marked so in each file.
* **OCR:** the image ships Tesseract data for all 12 scripts. Each scan loads English + Hindi + the
  user's script.
* **Speech-to-text:** Whisper handles all of them; Odia has no Whisper language code, so it
  auto-detects (`small` or larger is recommended for Indic languages).
* **Text-to-speech:** English and Hindi are built in. For the others, add a Coqui-compatible voice
  (for example AI4Bharat Indic-TTS) with `TTS_CUSTOM_MODELS`; otherwise the reply comes back as
  text with a `tts_note`, and the web app uses the device's own speech synthesis.
* Emails (verification, reset) are in English or Hindi; other languages get English for now.

---

## Trust, privacy and safety

### Guardrails in every language

`backend/ai/guardrails.py` combines precise English / Hinglish / Hindi patterns with a multilingual
lexicon (`backend/ai/guardrail_lexicon.py`) of product, buy/sell, "which / best / should" and
price-movement words in all 12 scripts. "कौन सा शेयर खरीदूं?", "எந்த பங்கை வாங்க வேண்டும்?" or
"Nifty kal upar jayega?" are refused before the LLM runs; "they say this share will double tomorrow,
is it a fraud?" is still answered, because scam-checking and verification context is exempt. Model
output is checked sentence by sentence: advice-like sentences are removed (or the whole answer is
replaced by the refusal), while safety guidance such as "never buy on WhatsApp tips" is kept.
`tests/test_guardrails_multilingual.py` covers every language. The word lists need review by native
speakers.

### What the regulators say (official guidance on results)

Every risky result carries up to three short statements from Indian authorities, each linked to the
official source: SEBI (no guaranteed returns, registered advisers only, SEBI-name impersonation,
"@valid" UPI handles), RBI (BUDS Act / Sachet, forex Alert List, "banks never ask for OTP",
customer liability for unauthorised transactions), NPCI (no PIN to receive money), I4C (no "digital
arrest") and DoT (Chakshu). They are picked deterministically from the rule signals in
`backend/ai/official_guidance.py`, never generated. The same statements are given to the LLM as the
*only* regulations it may cite, so explanations can say "SEBI says..." without inventing rules,
circular numbers or dates. The chat assistant gets them through the knowledge base
(`09_official_guidance_quick_reference.md`). The statements are paraphrases, written in English and
Hindi (other languages are drafts); the linked official pages are authoritative, so review the file
when regulators update their guidance.

### Sensitive numbers and retention

`backend/utils/redact.py` masks OTPs, UPI PINs, CVVs, card numbers (Luhn-checked), Aadhaar, PAN,
bank account numbers and passwords with `••••` right after text cleaning, so they never reach the
rule engine, the LLM, the database, logs or responses. Phone numbers, UPI IDs and links are kept,
because they identify the scammer and are needed for a report. Each result says what was hidden
(`privacy.redacted`). Chat questions, feedback comments and Get Help notes are redacted the same way.

* Screenshots and PDFs are deleted as soon as their text is read (`uploaded_files.deleted_at`).
* An hourly job deletes any leftover upload after 24 hours and analyses after
  `ANALYSIS_RETENTION_DAYS` (default 180). Users can choose 24-hour deletion in Settings.

### How sure are we?

Every scan, message and social analysis returns `confidence`: a level (high / medium / low), the
reasons in the user's language (AI unavailable, rules and AI disagree, very short text, score near a
boundary, little text read from an image, language with few rule phrases), a plain warning that the
result can be wrong, and where to verify (1930, cybercrime.gov.in, SEBI's intermediary list). The
web app shows this on every result, including offline checks (always "low").

### Consent and privacy notice

`GET /privacy?language=hi` returns the notice in any of the 12 languages. Sign-up requires ticking
it (`consent: true`); existing users see it once (`POST /me/consent`). Until then, scan, analyze,
chat, voice and family endpoints return **428** `consent_required`, so no personal content is
processed without authorization. Bump `CONSENT_VERSION` when the notice changes to ask everyone
again.

### Report this scam

Medium-or-higher results have a **Report this scam** button. It shows the official steps (call 1930
within the first hours if money was lost, cybercrime.gov.in, Sanchar Saathi Chakshu, the bank,
SEBI SCORES for adviser frauds) and a ready-to-paste English complaint summary with the scammer's
phone numbers, UPI IDs and links (the user's own numbers stay masked). Rakshak Guardian never files a
complaint itself.

### Family readiness (nominees)

A checklist for 11 kinds of holdings (bank, FD, demat, mutual funds, insurance, EPF/PPF, NPS, post
office, locker, property papers, will): is a nominee recorded, does the family know where the papers
are. No account numbers, amounts or nominee details are stored, and notes are redacted. The tips
are awareness only, with a clear "not legal or financial advice" notice and a pointer to RBI's UDGAM
portal for forgotten deposits. **Share with family** produces a plain-text summary for WhatsApp/SMS.

### Voice navigation

With **Voice Navigation** on (Senior Safety screen), each screen is read aloud in the user's
language and a floating **Say a command** button listens for commands such as "संदेश जाँचो",
"मदद", "पढ़कर सुनाओ" or "check message". Browser speech recognition is used where available;
otherwise a 4-second recording is transcribed by Whisper. Commands are understood in all 12
languages (`backend/voice/commands.py`). "Help" opens Get Help and asks the user to press it; it
never sends an alert on its own.

---

## Web app (`frontend/`)

The design prototype is now a working app served by nginx on http://localhost:3000. It talks to the
API through `/api` on the same origin, so no CORS setup is needed, and refreshes tokens
automatically. Every screen is wired: phone/OTP, email and Google sign-in, password reset and email
verification links, dashboard, scan (text, screenshot, PDF), WhatsApp and social analyzers, chat,
voice, trusted contacts and Get Help, alerts, settings and elder mode.

* React, ReactDOM and all fonts (Poppins, Noto Sans Devanagari, Material Symbols) are vendored
  under `frontend/vendor/`, so the page makes **no third-party requests**. nginx sets a strict CSP
  and blocks `/api/metrics`.
* **Low bandwidth:** a first visit transfers about **410 KB** (it was about 6 MB). The icon font is
  cut to the ~140 icons the app uses (5.3 MB → 154 KB, `scripts/subset_icons.py`), nginx gzips all
  text, and the Hindi dictionary (28 KB compressed) loads only when Hindi is chosen. To add icons,
  download the full font (`material-symbols` npm package, `material-symbols-rounded.woff2`) and
  re-run the script.
* **Translation runtime** (`frontend/i18n.js`): translates the rendered page in place from
  `i18n/<code>.json`, keeps it translated as React re-renders, and never touches inputs, user
  messages, AI answers or complaint summaries (`translate="no"`).
* `frontend/docker-entrypoint.d/40-rakshak-config.sh` writes `config.js` at container start
  (`GOOGLE_CLIENT_ID`, API base).
* With the `https` profile, Caddy serves the web app on `DOMAIN` and the API under `/api`.

---

## Accounts: email verification and password reset

* On registration a verification link is emailed to `{FRONTEND_URL}/verify-email?token=…`. Your
  frontend posts the token to `/auth/verify-email/confirm`. Set `REQUIRE_EMAIL_VERIFICATION=true` to
  block password logins until the email is verified. Google accounts count as verified.
* `POST /auth/password/forgot` always answers the same way, so it cannot be used to discover which
  emails have accounts. Reset links are **single-use**, expire after 60 minutes, are stored only as
  SHA-256 hashes, and any older link stops working when a new one is requested. Each user can receive
  at most one email per minute.
* A reset or change sets `users.tokens_valid_after`, which rejects **every existing access and
  refresh token** ("sign out everywhere"). A "your password was changed" email follows.
* Emails are sent by the Celery worker with retries, in English or Hindi based on the user's
  language; other languages get English for now. Delivery goes to Mailpit by default; set
  `SMTP_*` for a real provider (any SMTP service, e.g. Gmail with an app password, Zoho, Brevo or
  Amazon SES), and set `FRONTEND_URL` to your public domain so links point at it.

---

## Operations

### Monitoring (`--profile monitoring`)

* `/metrics` exposes Prometheus metrics in multi-process mode across uvicorn workers: request rate
  and latency per route, analyses by source and risk level, Ollama call outcomes and latency, RAG
  hit rate, email, auth and guardrail-block counters, plus `rakshak_dependency_up{dependency=ollama|redis|database}`
  (checked at most every 15 s), `rakshak_callbacks_overdue` and `rakshak_voice_spool_pending`.
* Prometheus (`127.0.0.1:9090`) loads alert rules from `deploy/prometheus/alerts.yml`: API down,
  Ollama down, Redis down, Postgres down, call-backs overdue, offline calls not processed, 5xx above
  5%, Ollama failing above 20%, p95 analysis latency above 60 s, and RAG rarely grounding. Check the
  rules with `docker run --rm --entrypoint promtool -v ${PWD}/deploy/prometheus:/p prom/prometheus:v3.5.0
  check rules /p/alerts.yml`. Hook up Alertmanager to receive notifications.
* Grafana (`127.0.0.1:3001`, user `admin`, password `GRAFANA_ADMIN_PASSWORD`) comes with the
  "Rakshak Guardian - Overview" dashboard already provisioned.
* Limitation: metrics from the Celery worker process (async scans, ingestion) are not scraped yet.

### Backups

`db-backup` waits `BACKUP_INITIAL_DELAY_SECONDS` (15 minutes), then every 24 hours writes a verified
`pg_dump` and tarballs of the `uploads` and `knowledge` volumes to `./backups`. It keeps 7 days.
ChromaDB is not backed up because it is rebuilt from the documents (`POST /admin/knowledge/ingest`).

**Off-machine copies (`--profile offsite`).** `backup-offsite` runs `rclone copy` of `./backups` to
`BACKUP_REMOTE` every hour (`OFFSITE_INTERVAL_SECONDS`) and deletes remote copies older than
`BACKUP_REMOTE_RETENTION_DAYS` (30). The remote is configured entirely with `RCLONE_CONFIG_*`
variables in `.env`, so any rclone backend works: S3, Backblaze B2, Cloudflare R2, Google Drive,
SFTP and so on (see `.env.example`). Test it once with
`docker compose --profile offsite run --rm backup-offsite --once`.

```bash
docker compose run --rm db-backup sh /scripts/backup.sh --once           # backup now
docker compose stop backend worker
docker compose run --rm db-backup sh /scripts/restore_db.sh /backups/rakshak-db-<timestamp>.dump
docker compose start backend worker
```

### HTTPS (`--profile https`)

Point your domain's DNS at the server, then set `DOMAIN`, `ACME_EMAIL`, `API_BIND=127.0.0.1` and
`FORWARDED_ALLOW_IPS=*` in `.env` and run `docker compose --profile https up -d`. Caddy obtains and
renews Let's Encrypt certificates, redirects HTTP to HTTPS, adds HSTS, and hides `/metrics`. With
`DOMAIN=localhost` it uses its own local CA, which is useful for testing.

### CI (`.github/workflows`)

* `ci.yml` runs on every push and PR: ruff lint and format, 254 tests including the detection quality
  gate, a risk-evaluation report artifact, migrations upgrade → downgrade → upgrade → drift check on
  PostgreSQL 16, and a Docker build. It then brings up the stack and runs the smoke test, a Mailpit
  delivery check, a backup/restore round trip, and a Playwright browser test of the web app
  (`tests/e2e/ui_flow.py`: OTP sign-up with consent via Mailpit, scan with confidence, report sheet,
  trusted contact + Get Help, voice navigation, family readiness, alerts, Hindi interface). A screenshot is uploaded as an artifact. A dependency audit (`pip-audit`) runs as advisory.
* `voice-image.yml` builds the full voice image (PyTorch, Whisper, Coqui) weekly, on demand, and when
  its dependencies change. It checks the imports and runs a real Whisper transcription.
* Dependabot keeps pip, Docker and Actions dependencies current.

---

## Security

| Control | Implementation |
|---|---|
| JWT authentication | HS256 access (30 min) and refresh (7 days) tokens with `jti`, issuer check, refresh rotation, Redis revocation list on logout |
| Consent | Privacy notice accepted before any content is processed (428 otherwise); version stored per user |
| Sensitive data | OTP / PIN / CVV / card / Aadhaar / PAN / account numbers / passwords masked before analysis, storage and logs; screenshots deleted after text extraction; analyses expire after 180 days |
| Phone OTP | HMAC-hashed codes in Redis, 5-minute expiry, attempt limit, resend cooldown, hourly cap per number, fails closed without Redis |
| Google OAuth | ID token verified with `google-auth` against `GOOGLE_CLIENT_ID`; verified email required |
| Passwords | bcrypt (cost 12), strength rules, timing-safe login (dummy hash for unknown users) |
| Rate limiting | slowapi + Redis, keyed by user ID or IP; stricter limits for auth, AI and uploads |
| Input validation | Pydantic schemas with length limits and enums; validation errors never echo input |
| File validation | Size caps, extension allow-list, **magic-byte sniffing**, Pillow verify, decompression-bomb guard, encrypted-PDF rejection, random server-side filenames, path-traversal guard |
| RBAC | `user` < `responder` < `admin` roles with permission sets (`backend/security/rbac.py`) |
| SQL injection | SQLAlchemy ORM / bound parameters only |
| XSS | HTML stripped from stored user text (nh3), strict CSP, `nosniff`, `X-Frame-Options: DENY`; JSON-only API |
| Audit logs | Every state-changing request (user, IP, path, status, request ID) plus auth and admin events in `audit_logs` |
| Prompt injection | User content is fenced as data in prompts, and LLM JSON is schema-checked and clamped |
| Containers | Non-root user, `init: true` (tini), health checks, CPU-only torch |

**Production checklist:**

* Set `ENVIRONMENT=production` and a random `SECRET_KEY`. The app refuses to start without one.
* Change the Postgres, admin and Grafana passwords.
* Restrict `CORS_ORIGINS`.
* Enable the `https` profile with `API_BIND=127.0.0.1`.
* Configure real SMTP and consider `REQUIRE_EMAIL_VERIFICATION=true`.
* Choose a real `SMS_PROVIDER` (with DLT registration for Indian numbers).
* Enable the `offsite` profile so backups leave the machine.
* Have native speakers review the draft translations in `backend/i18n/strings/`, the guardrail word
  lists, and the Hindi interface (`frontend/i18n/hi.json`).
* Have a lawyer review the privacy notice against the DPDP Act 2023 before launch.
* Turn on the `monitoring` profile and connect alerting.
* Replace the bundled knowledge summaries with official documents.

---

## Development

```bash
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r backend/requirements-dev.txt
pytest                      # ~880 tests: rule engine + quality gate, guardrails (12 languages), redaction,
                            # cases + status machine, responder desk, SMS + voice dialogs, failure paths,
                            # Asterisk config, demo seed, accounts, family alerts, languages
BASE_URL=http://localhost:3000 python tests/e2e/ui_flow.py   # browser tests against a running stack (Playwright):
                            # also sms_flow.py, call_flow.py, read_aloud.py
ruff check backend tests scripts
PYTHONPATH=. DATABASE_URL=sqlite:// python scripts/evaluate_risk.py --calibrate   # detection report

# run against local services
export DATABASE_URL=postgresql+psycopg://rakshak:rakshak@localhost:5432/rakshak REDIS_URL=redis://localhost:6379/0 \
       OLLAMA_BASE_URL=http://localhost:11434 CHROMA_HOST=localhost UPLOAD_DIR=./uploads
alembic -c backend/alembic.ini upgrade head && python -m backend.seed.seed
uvicorn backend.main:app --reload
```

### Database migrations

Alembic lives in `backend/database/migrations` and the container runs `alembic upgrade head` on every
start. `0001`–`0005` are the Suraksha AI schema (users, scans, chats, alerts, audit log, accounts,
knowledge, phone login, family, consent, readiness). New for Code Relay: `0006_incidents` (cases),
`0007_responder_notifications` (case messages, SLA), `0008_channel_gateway` (channel requests, SMS
threads, dialog sessions), `0009_failure_paths` (call-backs, call matching), `0010_case_counter`
(case numbers that only count up) and `0011_drop_gamification_learning` (step 8: drops the 12
gamification / habit / learning tables and `users.xp`, and turns educator accounts into users; its
downgrade recreates the empty tables). New revision:
`alembic -c backend/alembic.ini revision --autogenerate -m "describe change"`.

### Project structure

```
backend/
  main.py               FastAPI app, middleware, error handlers
  config.py             settings (env vars)
  api/                  router aggregation, auth/RBAC dependencies
  routers/              auth, scan, analyze, chat, voice, dashboard, family, incidents (cases + desk),
                        channels (SMS + voice events), mock (NCRP / bank / Chakshu), admin, system
  services/             business logic (scan, chat, dashboard, alerts, audit, files, otp, sms, family,
                        preferences, maintenance, report, readiness, incident, priority, filing,
                        notification, channel, dialog, call, followup, evidence, spoken_link)
  callcontrol/          Asterisk call control (ARI over httpx + websockets, prompts, TTS)
  integrations/         mock NCRP, bank and Chakshu
  i18n/                 12 languages + translated strings (strings/<code>.json)
  models/               SQLAlchemy models
  schemas/              Pydantic request/response models
  database/             engine/session, declarative base, Alembic migrations
  ai/                   Ollama client, prompts, rule patterns, risk engine, URL analysis, guardrails
                        (+ guardrail_lexicon for 12 languages), confidence
  ai/eval/              labelled dataset + evaluation / calibration
  ocr/                  Tesseract + PyMuPDF
  voice/                Whisper STT, Coqui TTS, voice-navigation commands
  rag/                  loaders (pdf/md/txt/html), chunker, ingest, fetcher, ChromaDB store, retriever,
                        knowledge/ (bundled docs), sources.json (official documents to fetch)
  security/             JWT, passwords, rate limit, RBAC, sanitisation, file validation, middleware
  workers/              Celery app and tasks
  seed/                 start-up seeder (admin, demo responder)
  utils/                logging, Redis cache, text cleaning, redaction, Prometheus metrics
frontend/               web app (index.html + support.js), i18n.js + i18n/hi.json, vendored libraries
                        and fonts, nginx config
scripts/                start.sh, start_worker.sh, pull_models.sh, wait_for_db.py, ingest_knowledge.py,
                        evaluate_risk.py, generate_synthetic.py, seed_demo.py, generate_prompts.py,
                        test_call.py, backup.sh, restore_db.sh, offsite_sync.sh, smoke_test.py,
                        subset_icons.py
deploy/                 Asterisk image + config, Caddyfile, Prometheus config + alert rules, Grafana
docs/                   PROJECT_PLAN, ASTERISK_SETUP, FAILURE_DRILL, EVALUATION, VOICE_PROMPTS
tests/                  pytest suite, e2e/ (Playwright: ui, sms, call, read-aloud flows)
.github/                CI workflows, Dependabot
docker-compose.yml      postgres, redis, ollama (+init), chromadb, backend, worker, frontend, mailpit,
                        db-backup (+ asterisk, callcontrol, prometheus, grafana, caddy, backup-offsite
                        via profiles)
```

## Troubleshooting

* **`engine.llm_used` stays false.** The models are still downloading. Check
  `docker compose logs ollama-init` and `/health/ready`.
* **The first LLM call is slow.** On CPU, loading a model takes 20–60 s. `OLLAMA_KEEP_ALIVE` keeps it
  in memory afterwards.
* **Voice returns 503.** The image was built with `INSTALL_VOICE=false`, or the first request is
  still downloading Whisper or TTS weights into the `models` volume.
* **`knowledge_chunks: 0`.** Wait for `nomic-embed-text` to download, or trigger
  `POST /admin/knowledge/ingest`.
* **No emails arrive.** Check http://localhost:8025 (Mailpit) and `docker compose logs worker`. For a
  real provider, set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD` and `SMTP_STARTTLS`.
* **No OTP arrives.** With the default `email_bridge` provider it is in Mailpit
  (http://localhost:8025). Otherwise check `docker compose logs worker` for the gateway's error.
  A 429 means the per-number cooldown or hourly cap was hit.
* **A knowledge document shows `failed`.** The `error` column says why, for example a scanned PDF with
  OCR unavailable. Fix it and call `/admin/knowledge/documents/{id}/reingest`.

## Helplines surfaced to users

National Cyber Crime Helpline **1930** · cybercrime.gov.in · SEBI SCORES · RBI Sachet · RBI
Integrated Ombudsman (cms.rbi.org.in) · Sanchar Saathi Chakshu.
