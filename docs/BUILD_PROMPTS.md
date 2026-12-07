# Build prompts for Claude Code

Use one prompt per session/step, in order. Before each step, make sure `CLAUDE.md` (repo root) and
`docs/PROJECT_PLAN.md` are in the repo. Start every session in the repo folder.
After each step: review the diff, run the app, then YOU commit and push (Claude Code must never commit or push).

---

Reminder for every prompt: Claude Code must never commit, push or change anything on GitHub. You do that yourself.

## Prompt S — Bring the Suraksha code into this repo (run once, before Prompt 0)
Setup before this prompt: create an empty GitHub repo `rakshak-guardian`, clone it to your laptop,
put CLAUDE.md in the root and PROJECT_PLAN.md + BUILD_PROMPTS.md in docs/, then open Claude Code in that folder.
```
This folder is the new repo "rakshak-guardian". It currently holds only CLAUDE.md and docs/.
Bring in the code from our earlier public project https://github.com/nitishgautam48/suraksha-ai:
1. Clone suraksha-ai into a temporary folder OUTSIDE this repo.
2. Copy all of its files into this repo EXCEPT its .git folder and any .env file. Do not overwrite
   CLAUDE.md or anything in docs/ that already exists here (merge docs/ if both have files).
3. Delete the temporary clone.
4. Check .gitignore still excludes .env, data, models and build output.
5. Do NOT commit or push. Suggest this commit message for me: "Import Suraksha AI as the base for Rakshak Guardian (source: nitishgautam48/suraksha-ai)".
6. Show me the folder tree (top two levels) and confirm no secret or .env file is in the folder.
Do not rename or change any code yet; that is step 1.
```

## Prompt 0 — Orientation (first session only)
```
Read CLAUDE.md and docs/PROJECT_PLAN.md completely. Then explore the codebase (backend/, frontend/,
docker-compose*.yml, tests/) and give me:
1. a short summary of how the current Suraksha code maps to the plan (what is reused, what is removed, what is new),
2. any conflicts or risks you see in the plan,
3. a checklist for step 1 (fork, rename, cut).
Do not change any code yet.
```

## Prompt 1 — Rename and cut
```
Do build step 1 from docs/PROJECT_PLAN.md (§4 and §5).
- Rename the project from "Suraksha AI" to "Rakshak Guardian" (slug "rakshak-guardian") everywhere: README, compose
  service/container names, env vars, DB name, frontend title/branding, i18n files (all 12 languages),
  frontend/config.js, the docker-entrypoint config script, Prometheus job, favicon text.
- Remove gamification, habits, learning (lessons/quizzes) and the EDUCATOR role: models, routers,
  services, schemas, tests, frontend screens, nav items. Add an Alembic migration that drops their tables.
- Keep the AI models exactly as they are (llama3.1:8b, gemma2:9b, nomic-embed-text, Whisper, XTTS, Tesseract).
- Reposition copy from investor protection to UPI / everyday payment fraud; rebalance rag/knowledge as in §4.
- Update README: add "Built on our earlier open-source project Suraksha AI" and a "New for Code Relay" section (placeholders are fine).
Then run the test suite and the smoke test, fix anything you broke, and show me a summary of the changes.
```

## Prompt 2 — Golden-hour case + mock integrations
```
Do build step 2 from docs/PROJECT_PLAN.md (§7, §11, §6.2 mock endpoints).
- Add the Incident model + Alembic migration, the status machine, and incident_service.
- Priority score must be RULES ONLY and return human-readable reasons (minutes left in golden hour,
  amount, vulnerability/elder mode, ongoing danger).
- Every status change writes an audit entry (who, when, reason) via audit_service.
- Add integrations/mock_ncrp.py, mock_bank.py, mock_chakshu.py (+ /mock/* routes) using real NCRP-style
  fields, synthetic data, random latency and a configurable failure rate; retries on failure.
- Upgrade report_service so "Report this scam" creates an Incident instead of only copy-paste text.
- Write tests: draft → awaiting_approval → filed with audit entries; mock failure → retry; priority reasons.
Do not build any UI yet.
```

## Prompt 3 — Responder role, dashboard, notifications
```
Do build step 3 from docs/PROJECT_PLAN.md (§8 and §11).
- Add Role.RESPONDER with cases:read, cases:approve, cases:escalate. Change rbac.py so ADMIN does NOT
  inherit cases:approve (separation of duties). Add tests for this.
- Add /incidents/queue and approve / edit / reject (reason required) / escalate / ask-victim endpoints.
- Build the responder dashboard in the frontend: queue sorted by priority with timer + reasons; case card
  showing AI summary, each field next to its source text, per-field confidence, missing fields, audit trail.
- Notifications: a Celery job sends a templated message on EVERY status change (received, under review,
  info needed, filed + ack no., bank hold requested, rejected, escalated), with retries and delivery logging.
  Delivery for now = Mailpit / the SMS chat box outbox.
- Time-based jobs: no responder action in 10 min → backup responder; 20 min → victim gets "call 1930 now"
  + drafted complaint text. Never auto-file.
- Seed one RESPONDER demo account.
```

## Prompt 4 — Channel gateway, SMS chat box, dialog
```
Do build step 4 from docs/PROJECT_PLAN.md (§6.1, §6.2, §9, §10.1).
- backend/routers/channels.py: convert every input into the internal request format (§6.1); persist the
  request_id BEFORE processing; ignore duplicate idempotency keys; verify a shared secret on webhooks;
  unknown caller → phone-only profile + consent step.
- dialog_service: guided Q&A shared by all channels (one question per turn, max ~5, any-order answers,
  Hinglish, validation of UTR/amount/time, read-back confirmation, yes/no + keypad alternatives, danger
  override, guardrail on off-topic, automated-assistant disclosure). State in Redis + Postgres by phone.
- SMS reply pipeline with templates in all 12 languages, FRAUD and STATUS <case> keywords, length limits
  (160 EN / 70 Hindi, max 2 parts), gemma2 translation fallback, "details" link to the full explanation.
- Frontend /phone page: a messaging thread with contact "1930X" (optional keypad-phone skin) that calls
  POST /channels/sms/inbound and shows replies from the outbox. It must look like SMS, not a chatbot.
- Tests for: link SMS → critical verdict; genuine debit alert → no scam; FRAUD → guided questions → case;
  STATUS → current stage; duplicate message ignored.
```

## Prompt 5 — Asterisk voice
```
Do build step 5 from docs/PROJECT_PLAN.md (§10.2).
- Add an Asterisk service to docker-compose with pjsip.conf (extensions 1001, 1002, userpass auth,
  passwords from env) and extensions.conf (1930 → Answer → Stasis(golden-hour)). Use a small RTP port
  range (10000–10100) so it works with Docker Desktop on Windows. Enable WebRTC (wss) for a browser phone.
- Write a Python call-control service over ARI: language choice, menu (1 lost money, 2 check a message,
  3 status, 0 human), DTMF, record-until-silence, send recordings to POST /channels/voice/event, play
  results. Convert XTTS output to 8 kHz for Asterisk. Fillers while the LLM works. Keep models loaded.
- Missed call (hangup before answer) → backend originates a callback to the caller's extension.
- Press 0 → transfer to the responder extension with the case open.
- Add scripts/generate_prompts.py that creates the fixed Hindi/English audio prompts (use AI4Bharat Indic
  Parler-TTS if available, otherwise XTTS) and a prompts list I can review.
- Add a browser WebRTC phone (JsSIP or SIP.js) on the /phone page next to the SMS thread.
- Write docs/ASTERISK_SETUP.md: how to run it, Linphone account settings (server = laptop IP, user 1001),
  firewall notes, troubleshooting.
```

## Prompt 6 — Failure paths and link-on-call
```
Do build step 6 from docs/PROJECT_PLAN.md (§10.2 Path 2, spoken-link fallback, §11 failure drill).
- SMS↔call matching: after "check a message" on a call, match an SMS from the same caller within 5 min,
  run the link check, call back and speak the verdict + send an SMS copy; one reminder if nothing arrives.
- Spoken-link converter (डॉट/dot, डैश/dash/hyphen, spelled letters) with read-back; shortened links → ask to forward.
- LLM down → rule engine reply + case still created (flag llm_used=false).
- Call drop / abandonment → request kept, callback scheduled, trusted contact SMS.
- Backend unreachable → Asterisk dialplan fallback message + recording stored and processed on recovery.
- Prometheus alert when API or Ollama is down.
- Tests for each failure path.
```

## Prompt 7 — Accuracy, seed data, README
```
Do build step 7 from docs/PROJECT_PLAN.md (§12 step 7, §13, §14).
- scripts/generate_synthetic.py: draft 50 realistic synthetic Hindi/Hinglish/English UPI-fraud messages
  and genuine messages (bank OTP, debit alerts, awareness posts) across all 22 detector types, in the
  dataset.jsonl format with a holdout split. Mark them as needing human review; do not add them to the
  dataset until I approve.
- Run evaluate.py before and after (rules only and with LLM) and write the results table to docs/EVALUATION.md.
- Demo seed: persona "Ramesh, 65, Kota", fake UTR and UPI IDs ending @demo, phones starting 90000,
  using Faker en_IN; one command to load it.
- Rewrite README: problem, what it does, architecture diagram, judge quick start, demo walkthrough,
  what is simulated, synthetic data statement, honest limits (§14), built-on-Suraksha note, licences.
- Final check: no secrets in tracked files, .env.example complete, tests green, docker compose up from clean works.
```

---

## Useful follow-up prompts
- "Run the full test suite and the smoke test; fix failures without changing the plan."
- "Update docs/PROJECT_PLAN.md §15 progress log with what we finished today."
- "Review the diff for security issues (secrets, webhook auth, PII in logs) before I commit."
- "Walk me through the demo script in §13 and tell me what is still missing."
