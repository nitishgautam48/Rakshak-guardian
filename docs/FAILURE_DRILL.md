# Failure drill (for the demo video and the deck)

docs/PROJECT_PLAN.md §11: nobody who reaches out is dropped, even when parts of the system fail.
Every inbound SMS and call event is saved as a request (`R-000123`) **before** any processing, so
there is always something to follow up. Run these on the laptop stack (`docker compose up -d`), with
the `/phone` page open at http://localhost:3000/phone. Voice calls arrive through Asterisk in step 5;
until then the **Simulate a call to 1930** panel on `/phone` sends the same call events, and call-backs
appear in the SMS thread as "📞 1930X called you: …". Call-backs are made by the Celery beat job
`rakshak.channel_followups` (every 30 s), so allow up to a minute.

With `--profile monitoring`, open Prometheus at http://localhost:9090/alerts to show the alerts firing.

## 1. The AI (Ollama) is down

```powershell
docker compose stop ollama
```

1. `/phone` → **Forward a fake KYC SMS** → the reply is still `DANGER …`: the rule engine and link
   checks do not need the LLM.
2. Send `FRAUD`, `YES`, then answer the questions (`bees hazar gaye 10 min pehle`, a UTR, a UPI ID,
   `1`). The case is created and goes to the responder queue.
3. Log in as the responder (`responder@example.com` / `ChangeMe123`) → **Responder Desk** → open the
   case: "Facts read by the rules only …" (`llm_used = false`; the audit trail shows "AI unavailable"
   if the AI was asked and did not answer).
4. Prometheus: **OllamaDown** fires after 2 minutes (`rakshak_dependency_up{dependency="ollama"} == 0`).

```powershell
docker compose start ollama
```

## 2. The call drops, or the victim stops replying

* **Dropped mid-report:** send `FRAUD`, `YES`, `Rs 20000` by SMS, then **Call 1930** → **Hang up**.
  The half-finished report is saved as a case (with what is known) and sent to a responder, the
  victim gets "case received" and a call-back ("Our call was cut off. Your report is saved as case
  4821 …"), and the trusted contact gets one SMS with the name and case number only. (A trusted
  contact exists when the number belongs to an app account with a family contact.)
* **Dropped before choosing anything:** **Call 1930** → **Hang up** → call-back.
* **Missed call:** **Missed call** → SMS "we missed your call …" now and a call-back shortly; calling
  again cancels the pending call-back.
* **Stopped replying by SMS:** after `SMS_ABANDON_MINUTES` (default 15; set 1 in `.env` for the video)
  a consented report is saved and followed up the same way. Before `YES` nothing is stored (D5).

## 3. The backend is down

```powershell
docker compose stop backend
```

* Prometheus: **RakshakApiDown** fires after 2 minutes.
* Callers (step 5): Asterisk cannot reach the call-control app, so `Stasis()` fails and the dialplan
  fallback (`deploy/asterisk/golden-hour-fallback.conf`) plays "service busy — if money was taken,
  call 1930 now — speak after the beep, we will call you back", records the message and leaves a note
  in the `voice-spool` volume.
* To show the recovery before step 5, leave such a note yourself (the file name carries the caller,
  time and language; it must be older than 90 s, so a call still being recorded is not picked up):

```powershell
docker compose exec worker sh -c "touch -d '3 minutes ago' /data/voice-spool/20261205083000-demo.1_+919000012345_hi.call"
docker compose start backend
```

  Within about a minute the thread of +91 90000 12345 shows the SMS "we got your call at 14:00 while
  our service was busy …" and the call-back. **OfflineCallsWaiting** fires if notes are not processed
  for 10 minutes.

## 4. Path 2: "check a message" on a call

* **Call 1930** → **Press 2** → "hang up and forward the suspicious message to 1930X" → **Hang up**
  → **Forward a fake KYC SMS**. The SMS reply comes at once, and a call-back says the verdict
  ("Warning. This looks like a scam, risk 90 out of 100 …"). No SMS within 5 minutes → one reminder
  SMS, then the request expires.
* **Spoken link:** **Call 1930** → **Press 2** → **Say a link** ("s b i dash k y c dash update dot x y
  z slash claim") → read back letter by letter → **Press 1** → the verdict on the call and an SMS copy
  with the details link. A shortened link (bit.ly …) is never guessed: the caller is asked to forward
  the message instead.

## Also covered (earlier steps)

* No responder action for 10 minutes → backup responder alerted; 20 minutes or the golden hour
  running out → the victim is told to call 1930 now (step 3).
* Mock NCRP down (`MOCK_FAILURE_RATE=1`) → retried with back-off; the case stays unfiled and the
  responder sees the error (step 2).
* Low confidence → "Not sure", never "safe" (step 4).
