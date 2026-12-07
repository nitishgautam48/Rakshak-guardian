# CLAUDE.md — Rakshak Guardian (built on Suraksha AI)

Read this first, then read `docs/PROJECT_PLAN.md` in full before changing any code.
`docs/PROJECT_PLAN.md` is the source of truth for every decision below. Do not re-decide them.

## What this project is
Entry for **Code Relay 5.0 (IIT Bhubaneswar) · Web2 track "AI for Bharat" · sub-track FinTech & Financial Inclusion**.
A basic-phone-first service that (1) warns people about scam SMS/links and (2) when money is already
lost, turns a call or SMS into a complete, **human-approved** fraud complaint inside the "golden hour",
with status updates back to the victim. It covers two of the brief's examples: a UPI scam-warning
companion and a fraud triage agent.

This repo is a fork of the team's earlier project **Suraksha AI** (FastAPI + React + local Ollama).
About two-thirds of the code is reused. Be open about that in the README.

## Fixed decisions (do not change without asking the user)
- **Keep the current AI models**: Ollama `llama3.1:8b` (analysis, extraction), `gemma2:9b`
  (translation), `nomic-embed-text`; Whisper (speech-to-text); Coqui XTTS (dynamic speech);
  Tesseract (OCR). All local. No paid APIs.
- **Voice = Asterisk** (Docker) with internal extensions: `1930` = service, `1001`/`1002` = test users
  (Linphone softphone or a browser WebRTC phone). **No Exotel and no real phone number for now**;
  they are added at the finals through the same gateway.
- **SMS = a chat-box UI that looks like an SMS thread with "1930X"**. It calls the same gateway
  endpoint a real SMS provider would. Replies are short SMS templates (≤160 chars English, ≤70 Hindi),
  NOT a free-form chatbot.
- **No TrueForge.** **Disable** gamification, habits and learning (lessons/quizzes) in step 1 (UI, routes,
  XP calls; keep DB tables); delete code + tables in the step-8 cleanup (`docs/PROJECT_PLAN.md` §4, §12).
- **Human approval before any irreversible action** (filing a complaint, bank hold request, Chakshu
  report, sharing victim data, closing a case). The LLM never files and never decides priority.
- **Mock** NCRP / bank / Chakshu APIs only (real form fields, synthetic data). No real external calls.
- Synthetic or open data only. Never put secrets in tracked files — only `.env.example`.

## Working rules
- **NEVER run `git commit`, `git push`, `git tag`, create branches on the remote, open pull requests, or
  use `gh` to change anything on GitHub.** The user commits and pushes everything himself. You may run
  read-only git commands (`git status`, `git diff`, `git log`). At the end of each step, list the changed
  files and suggest a commit message for the user to use.
- Follow the build order in `docs/PROJECT_PLAN.md` §12, one step at a time; run tests after each step.
- Keep Suraksha's privacy masking, guardrails and score fusion intact (rules can never be lowered by
  the LLM).
- Every channel (Asterisk, chat box, later Exotel) converts into ONE internal request format in
  `backend/routers/channels.py`; nothing after the gateway may know which channel was used.
- Keep each step's changes small and reviewable. Update `docs/PROJECT_PLAN.md` §15 (progress log) when a step is done.
- If something in the plan is unclear or impossible, stop and ask the user rather than guessing.
