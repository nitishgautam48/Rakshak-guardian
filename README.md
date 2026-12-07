<p align="center">
  <img src="docs/images/banner.jpg" alt="Rakshak Guardian: golden-hour help for UPI fraud victims" width="100%">
</p>

<p align="center">
  <img alt="Python 3.11" src="https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="PostgreSQL 16" src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white">
  <img alt="Asterisk 20" src="https://img.shields.io/badge/Asterisk-20-F68F1E">
  <img alt="Ollama" src="https://img.shields.io/badge/AI-local%20(Ollama)-6E56CF">
  <img alt="Docker Compose" src="https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white">
</p>

<p align="center">
  <b>Code Relay 5.0 · AI for Bharat · FinTech &amp; Financial Inclusion</b><br>
  <a href="#-what-it-does">What it does</a> ·
  <a href="#-screenshots">Screenshots</a> ·
  <a href="#-a-real-phone-call">Live call</a> ·
  <a href="#-architecture">Architecture</a> ·
  <a href="#-tech-stack">Tech stack</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="docs/PROJECT_DETAILS.md">Full details</a>
</p>

---

Rakshak Guardian is an AI helpline against UPI and payment fraud. It helps **someone who got a
suspicious message** (is this a scam, and why?) and **someone who has just lost money** (what to do in
the first hour, a complaint ready for an officer, updates by SMS). It works over **SMS, a phone call and a
web app**, in **Hindi, Hinglish and English**, so a person on a basic keypad phone gets the same help.
Every AI model runs locally, and a human responder approves every case.

## 🚨 The problem

| | |
|---|---|
| **24 lakh+** financial-fraud complaints on the National Cybercrime Reporting Portal in 2025, with ₹22,495 crore reported lost | [News Karnataka, Feb 2026](https://newskarnataka.com/india/over-24-lakh-cyber-fraud-complaints-reported-in-2025/21022026) |
| **₹8,189 crore+** saved by freezing money quickly once fraud was reported (by 31 Dec 2025) | [PIB](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2205201&reg=3&lang=1) |
| **1930** is the national helpline for reporting financial cyber fraud straight away | [MHA, Lok Sabha reply](https://www.mha.gov.in/MHA1/Par2017/pdfs/par2025-pdfs/LS16122025/2645.pdf) |

Money can only be frozen while it is still moving, so **the minutes right after the fraud decide whether
any of it comes back**. The people most at risk, elderly and first-time UPI users, often don't recognise
the scam, don't know where to report, and give incomplete complaints (no UTR, no time, no UPI ID).

## ✨ What it does

| Channel | For the person |
|---|---|
| 💬 **SMS (1930X)** | Forward a suspicious message and get **DANGER / careful / looks normal** with the exact reason ("sbi-kyc-update.xyz is not SBI's website"). Send **FRAUD** to start a report, **STATUS 4821** for updates. Works on any keypad phone. |
| 📞 **Phone call (1930)** | Just talk, in Hindi, Hinglish or English. It gives urgent advice first, asks consent, collects only what is missing (amount, time, UTR, where the money went), reads it back, and files the case. Keypad works too. Says "officer se baat karni hai" → warm transfer to a human. |
| 🌐 **Web app** | Message scanner (paste, screenshot or speak), link checker, voice assistant, family SOS, senior mode, Hindi interface. |
| 🛡️ **Responder console** | Queue sorted by golden-hour urgency, each fact shown with the words it came from and its confidence, scam type, and **approve / ask the victim / reject / escalate**. Only a human files. |

## 📸 Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/images/landing.jpg" alt="Landing page"><br><sub><b>Landing page.</b> Check before you pay, act fast if scammed.</sub></td>
    <td width="50%"><img src="docs/images/scanner.jpg" alt="Message scanner verdict"><br><sub><b>Message scanner.</b> Risk level, score and the reasons, in plain words.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/link_checker.jpg" alt="Link checker"><br><sub><b>Link checker.</b> Automatic fact checks on where a link really goes.</sub></td>
    <td><img src="docs/images/report.jpg" alt="Report a loss"><br><sub><b>Report a loss.</b> Steps for the golden hour and a ready complaint summary.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/dashboard.jpg" alt="Victim dashboard"><br><sub><b>Dashboard.</b> Checks per week and a "lost money just now?" card.</sub></td>
    <td><img src="docs/images/sos.jpg" alt="Senior safety and SOS"><br><sub><b>Senior safety.</b> One-tap SOS to family, large text, voice navigation.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/sms.jpg" alt="SMS conversation with 1930X"><br><sub><b>SMS channel.</b> A fake KYC SMS forwarded to 1930X gets a DANGER reply with the reason.</sub></td>
    <td><img src="docs/images/signin_responder.jpg" alt="Responder sign-in"><br><sub><b>Sign in.</b> "I need help" or "Responder / authority": two different apps.</sub></td>
  </tr>
  <tr>
    <td><img src="docs/images/responder_overview.jpg" alt="Responder console overview"><br><sub><b>Responder console.</b> Open cases, waiting for approval, past the golden hour, cases by scam type.</sub></td>
    <td><img src="docs/images/case_desk.jpg" alt="Case desk"><br><sub><b>Case desk.</b> Golden-hour timer, summary, each field with its source and confidence.</sub></td>
  </tr>
</table>

## 📞 A real phone call

<img src="docs/images/call_screen.jpg" alt="A real call to the prototype, shown with live captions" width="100%">

A real call from Linphone on a phone to the prototype (shown here with live captions and English
translation). The caller's number is recognised and their open case found, the answer goes through
Whisper and the understanding layers, a short acknowledgement plays at once, and the reply is spoken by
the Hindi voice. Asking for a person triggers a **warm transfer**: the responder hears a case brief
first, so the caller never repeats themselves. If no responder is free, a call-back is saved.

## 🏗️ Architecture

```mermaid
flowchart LR
  subgraph PEOPLE["People"]
    V1["Basic phone<br/>SMS to 1930X"]
    V2["Any phone<br/>calls 1930"]
    V3["Smartphone<br/>web app"]
    R["Responder<br/>cyber cell / 1930 desk"]
  end
  subgraph EDGE["Voice and web"]
    AST["Asterisk 20<br/>PJSIP · RTP · ARI"]
    CC["Call control<br/>Whisper STT · XTTS voice"]
    FE["Web app<br/>HTML/JS · nginx"]
  end
  subgraph CORE["Backend · FastAPI"]
    GW["Channel gateway<br/>idempotent · logged first"]
    UND["Understanding<br/>rules, then BGE-M3, then LLM"]
    DET["Scam detection<br/>rules · link checks · RAG"]
    CASE["Case service<br/>rules-only priority · scam type"]
    DESK["Responder API<br/>approve · ask · reject"]
    NOTIF["Notifications<br/>SMS to the victim at every step"]
  end
  subgraph DATA["Data and local AI"]
    PG[("PostgreSQL 16")]
    RD[("Redis · Celery")]
    OL["Ollama<br/>Llama 3.1 · Gemma 2 · BGE-M3"]
    CH[("ChromaDB")]
  end
  subgraph MOCKS["Mock integrations"]
    NCRP["NCRP portal"]
    BANK["Bank hold"]
    CHK["Chakshu"]
  end
  V1 -->|SMS webhook| GW
  V2 --> AST
  AST --> CC
  CC --> GW
  V3 --> FE
  R --> FE
  FE --> GW
  FE --> DESK
  GW --> UND
  UND --> DET
  UND --> CASE
  DET --> OL
  DET --> CH
  CASE --> PG
  CASE --> DESK
  DESK -->|human approves| NCRP
  DESK --> BANK
  DESK --> CHK
  CASE --> NOTIF
  NOTIF --> RD
```

**How a message is understood.** Fast rules handle most messages instantly. Only what they miss goes to
meaning matching, and only then to the local LLM, within a time limit. Every layer can only pick one of a
fixed set of actions; the AI never files a case and never sets priority.

```mermaid
flowchart LR
  T["What the person said or wrote"] --> RU{"Rules<br/>instant"}
  RU -- understood --> ACT["Fixed action<br/>check · report · status · human · answer"]
  RU -- not sure --> M{"Meaning match<br/>BGE-M3 embeddings"}
  M -- clear match --> ACT
  M -- not sure --> L{"Local LLM<br/>time-limited"}
  L --> ACT
```

**One call, step by step.**

```mermaid
sequenceDiagram
  autonumber
  actor C as Caller
  participant A as Asterisk
  participant CC as Call control
  participant W as Whisper
  participant B as Backend
  participant R as Responder
  C->>A: calls 1930 (SIP, audio over RTP)
  A->>CC: new call (ARI)
  CC->>C: greeting, recorded and Whisper-checked
  C->>A: "mere account se bees hazar kat gaye"
  A->>CC: recording ends on silence
  CC->>W: speech to text
  W-->>CC: Hindi / Hinglish text
  CC->>C: instant "जी, मैंने सुन लिया"
  CC->>B: what the caller said
  B-->>CC: next question and the facts so far
  CC->>C: reply in the Hindi voice (XTTS)
  B->>R: case in the queue with a golden-hour timer
  R->>B: approve
  B-->>C: SMS: filed, bank hold requested
```

**Failure paths are designed in.** If the AI is down, rules still give a verdict and reports still become
cases. If a call drops, the report is saved and a call-back is scheduled. If the backend is down,
Asterisk plays "call 1930 now", records the caller and calls back later. If an integration fails, it
retries and then shows the case to a human. See [docs/FAILURE_DRILL.md](docs/FAILURE_DRILL.md).

## 🧰 Tech stack

<img src="docs/images/tech_stack.jpg" alt="Tech stack" width="100%">

| Layer | Built with |
|---|---|
| Voice | Asterisk 20 (PJSIP, ARI), Linphone softphone, Whisper (faster-whisper, or Groq Whisper large-v3 opt-in), Coqui XTTS-v2 Hindi voice, VITS English voice |
| AI | Ollama with Llama 3.1 8B and Gemma 2 9B, BGE-M3 meaning matching, ChromaDB + nomic-embed RAG, optional Groq with personal data masked |
| Backend | Python 3.11, FastAPI, Pydantic, SQLAlchemy + Alembic, PostgreSQL 16, Redis + Celery, httpx + websockets |
| Web | Single-page HTML/JS app served by nginx, Hindi and English UI, SMS templates in 12 languages |
| Ops | Docker Compose, Caddy (HTTPS), Prometheus + Grafana, Mailpit, pytest, Playwright, GitHub Actions |

## 🚀 Quick start

Needs Docker Desktop and about 25 GB of disk (the AI models are about 11 GB). The app works with rules
only while the models download.

```bash
git clone https://github.com/nitishgautam48/Rakshak-guardian.git && cd Rakshak-guardian
cp .env.example .env
docker compose up -d --build
docker compose exec backend python scripts/seed_demo.py   # demo story: Ramesh, 65, Kota
```

| Open | What |
|---|---|
| http://localhost:3000 | Web app. Responders: **Log in → Responder / authority**, `responder@example.com` / `ChangeMe123` |
| http://localhost:3000/phone | SMS conversation with 1930X and the call simulator, no login |
| http://localhost:8025 | Mailpit: the simulated SMS and emails |
| http://localhost:8000/docs | API (Swagger) |

Real voice calls: `docker compose --profile voice up -d --build`, after the setup in
[docs/ASTERISK_SETUP.md](docs/ASTERISK_SETUP.md).

<details>
<summary><b>Project structure</b></summary>

```
backend/        FastAPI app: routers, services (understanding, cases, channels), AI, voice
  callcontrol/  the phone line: Asterisk ARI client, call flow, speech in and out
  services/     understand.py, meaning.py, scam_types.py, incident_service.py, call_service.py
  i18n/         SMS, chat and call lines in Hindi and English
frontend/       single-page web app (victim app and responder console)
deploy/         Asterisk config, Prometheus, Grafana, Caddy
scripts/        demo seed, prompt recording, evaluation, call checks
tests/          pytest suite and Playwright browser flows
docs/           setup guides, evaluation, failure drill, project plan
```
</details>

## 🔒 Safety and privacy

- **A human approves every case.** The AI never files and never sets priority (priority comes from rules: time since the fraud, amount, age).
- **Nothing is stored before consent** on SMS and calls ("haan" / "yes").
- **Sensitive numbers are masked** (OTP, PIN, card, account) before storage or any cloud call.
- **Local first:** every model runs on the laptop; the Groq option is off by default and masks personal data.
- **Synthetic data only:** demo victims use `+91 90000…` numbers, `@demo` UPI IDs and `MOCK-` filing references.

## 🧪 What is simulated

| Part | In this prototype | In real use |
|---|---|---|
| SMS | `/phone` page and Mailpit | An SMS gateway (signed webhooks supported) |
| Number 1930 | Asterisk on a laptop, called from Linphone | A SIP trunk / Exotel number into the same Asterisk |
| NCRP, bank hold, Chakshu | Mocks with realistic fields, delays and failures | An officer's access in a pilot, I4C onboarding at scale |

**Honest limits:** accuracy is measured on 182 hand-written test messages ([docs/EVALUATION.md](docs/EVALUATION.md)),
not yet on real traffic. Reporting fast improves the chance of recovery but never guarantees a refund.
XTTS-v2 voice weights are non-commercial and must be replaced before paid use.

## 📚 Docs

[Full project details](docs/PROJECT_DETAILS.md) ·
[Asterisk and phone setup](docs/ASTERISK_SETUP.md) ·
[Evaluation](docs/EVALUATION.md) ·
[Failure drill](docs/FAILURE_DRILL.md) ·
[Project plan](docs/PROJECT_PLAN.md) ·
[Call prompts](docs/VOICE_PROMPTS.md)

---

<p align="center">
  <b>Lost money to a scam? Call 1930 or report at <a href="https://cybercrime.gov.in">cybercrime.gov.in</a>.</b>
</p>
