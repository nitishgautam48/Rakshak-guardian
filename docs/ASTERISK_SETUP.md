# Voice calls with Asterisk (step 5)

Callers reach Rakshak Guardian on **1930** from a free softphone (Linphone, Wi-Fi, no SIM) or from the
browser phone on `/phone`. Asterisk answers; the call-control app runs the call; the backend decides
what to say (the same guided report as SMS, verdicts, status). Nothing here dials real phone numbers:
a real number (Exotel / SIP trunk) is for the finals (docs/PROJECT_PLAN.md §10.3).

```
Linphone 1001/1002 ─┐                 ┌─ call control (Python, ARI: httpx + websockets)
browser phone 1003 ─┼─ SIP/RTP ─► Asterisk ─┤     ├─ Whisper (speech → text), XTTS / prompts (text → speech)
responder 2001 ─────┘   (1930)        └─ backend POST /channels/voice/event  (signed)
```

| Extension | Who | Can call |
|---|---|---|
| 1001, 1002 | demo callers (Linphone on a laptop or phone); demo numbers +91 90000 12345 / 23456 | 1930, 600, each other |
| 1003 | the browser phone on `/phone`; demo number +91 90000 34567 | 1930 and 600 only (the page is public) |
| 2001 | the responder's softphone: **press 0** on a call rings it, with "Case 4821" as the caller name | 1930, 600, others |
| 600 | echo test (you hear yourself) - the day-one audio check | |

## 1. Settings in `.env`

Add (values below are examples - make your own passwords):

```ini
ASTERISK_EXTERNAL_IP=192.168.1.20      # your laptop's Wi-Fi IPv4 address (PowerShell: ipconfig)
ARI_PASSWORD=change-me-ari-5f2a
SIP_1001_PASSWORD=change-me-1001-x9
SIP_1002_PASSWORD=change-me-1002-k3
SIP_1003_PASSWORD=change-me-1003-m7    # also given to the browser phone on /phone
SIP_2001_PASSWORD=change-me-2001-q4
CHANNEL_WEBHOOK_SECRET=<python -c "import secrets; print(secrets.token_hex(32))">   # signs call events
VOICE_CALLBACK_MODE=asterisk           # call-backs ring the softphones instead of the /phone thread
COQUI_TOS_AGREED=1                     # Hindi voice (XTTS-v2, non-commercial licence)
```

A random password in PowerShell: `-join ((48..57)+(97..122) | Get-Random -Count 16 | % {[char]$_})`.

## 2. Start

```powershell
docker compose --profile voice up -d --build
docker compose ps                         # asterisk and callcontrol: healthy / running
docker compose logs callcontrol --tail 20 # "connecting to ARI ... (app golden-hour)", no errors
```

Record the fixed Hindi / English prompts once (menu, advice, questions, busy message; about 2-5 minutes
on a CPU). The wording is in `docs/VOICE_PROMPTS.md`:

```powershell
docker compose --profile voice run --rm callcontrol python scripts/generate_prompts.py
```

Lines with values (amounts, case numbers, read-backs) are spoken live with XTTS; the first one after a
restart takes a few seconds while the voice model loads (the caller hears "one moment please").
AI4Bharat Indic Parler-TTS sounds more natural in Hindi (`--engine parler`), but per decision D10 its
licence must be confirmed and noted in the README before you use it; it also needs `pip install parler-tts`.

**No softphone yet?** A scripted test call checks the whole path (keypad report -> case -> SMS, and a
missed call):

```powershell
docker compose --profile voice exec callcontrol python scripts/test_call.py
```

## 3. Day-one audio test (decision D2) - do this before anything else

1. Install **Linphone** (Windows, Android or iPhone). Add a **SIP account** (not a Linphone account):
   - Username `1001`, password `SIP_1001_PASSWORD`, domain / server = `ASTERISK_EXTERNAL_IP` (e.g. `192.168.1.20`)
   - **Transport: TCP**
   - A phone must be on the same Wi-Fi as the laptop.
2. The account should show as registered (green). `docker compose exec asterisk asterisk -rx "pjsip show contacts"`
   lists it.
3. Call **600**. You should hear "echo test" and then your own voice. Audio both ways = ready.

No audio, or only one way?
- **You hear the system, but it does not hear you** (the echo test plays "echo test" but not your own voice; on
  1930 the log says `no audio from the phone reached Asterisk`): the phone is sending its audio to the wrong
  address. Only `127.0.0.1` may be listed as `local_net` in `deploy/asterisk/conf/pjsip.conf.tmpl` (fixed 7 Dec):
  every phone, on the Wi-Fi or through Docker Desktop's port forwarding, must be told the laptop's Wi-Fi address
  (`ASTERISK_EXTERNAL_IP`). Rebuild with `docker compose --profile voice up -d --build asterisk`. During a call,
  `docker compose exec asterisk asterisk -rx "pjsip show channelstats"` shows the packets received (Receive
  Count): it must keep rising while you talk.
- Still nothing arriving, and `pjsip set logger on` shows Asterisk answering with `c=IN IP4 172.x.x.x`: Docker
  Desktop hides the phone's real address from Asterisk, so it gives the phone its container address. The
  endpoints therefore set `media_address=${ASTERISK_EXTERNAL_IP}` (fixed 7 Dec): Asterisk always answers with
  the laptop's Wi-Fi address. Check: the answer's `c=IN IP4` line is the laptop's IP, and `Got  RTP` lines appear
  with `rtp set debug on`.
- `ASTERISK_EXTERNAL_IP` must be the laptop's current Wi-Fi address (it changes between networks), then
  `docker compose --profile voice up -d asterisk`.
- Windows firewall: allow the ports (PowerShell as administrator):
  ```powershell
  New-NetFirewallRule -DisplayName "Rakshak SIP" -Direction Inbound -Protocol TCP -LocalPort 5060,8089 -Action Allow
  New-NetFirewallRule -DisplayName "Rakshak SIP UDP" -Direction Inbound -Protocol UDP -LocalPort 5060,10000-10100 -Action Allow
  ```
- Still silent under Docker Desktop: run Asterisk in **WSL2** instead (same config files). In an Ubuntu
  WSL2 shell: `sudo apt install asterisk asterisk-modules asterisk-core-sounds-en-gsm gettext-base`, copy
  `deploy/asterisk/conf`, `golden-hour-fallback.conf` and `docker-entrypoint.sh` in, run
  `sudo -E ./docker-entrypoint.sh asterisk -f` with the same variables exported, and set
  `ARI_URL=http://<WSL2 IP>:8088` for callcontrol. Use the laptop's IP for Linphone as before.

## 4. Call 1930

Call **1930** from Linphone. It rings for ~3 seconds, then: "नमस्ते। मैं रक्षक गार्डियन का स्वचालित सहायक हूँ,
पुलिस या बैंक नहीं। For English, please speak in English. बताइए, आपके साथ क्या हुआ?" There is no menu: just
talk, like you would to a person (decision D12). The first answer decides the language (Whisper hears
Hindi or English). You can interrupt the voice by speaking or pressing a key; there is no beep. Take your
time to start (up to 8 seconds); an answer ends about a second after you stop talking.

| Say (Hindi, Hinglish or English) | What happens |
|---|---|
| "mere account se bees hazar kat gaye das minute pehle" / "I lost 20000 rupees on UPI" | Urgent advice, then "क्या आपकी शिकायत लिखकर जाँचकर्ता को भेज दूँ? हाँ या ना बोलिए।" Say **haan** / **yes**. Only the missing details are asked (what you said first is used): "Okay, I have noted: twenty thousand rupees..." UTR: type it and press **#**, or say "nahi hai". Read-back -> "haan, sahi hai" -> "registered as case 4821" + SMS. |
| "paise wapas milenge kya?", "UTR kya hota hai?", "aap kaun ho?" (in the middle of a report too) | A short answer, then the report carries on with the same question. Unknown questions: a short answer from the local AI (guardrailed), or "I can't answer that one". |
| "ek message aaya hai, sahi hai kya?" | "Read the message out to me, or just say the link" -> read it out -> the verdict on the call + an SMS copy. Or hang up and forward it to 1930X (verdict on a call-back). Saying "s b i dash k y c dot x y z" gets it read back -> "haan" -> verdict. |
| "kisi ne call kiya bola KYC update karo warna account band" | Checked straight away (the words after "bola" / "saying"). |
| "meri complaint ka kya hua" | The status of your latest case, then "anything else?" |
| "officer se baat karni hai" | Transfer to the responder's softphone **2001** with "Case 4821" as the caller name. Nobody answers in 25 s -> "no responder is free, we will call you back". |
| "rehne do" (during a report) / "nahi, bas" / "thank you" | Stops the report (nothing saved) / goodbye. |
| (silence) | "Sorry, I could not hear you" -> then the keypad is offered -> then goodbye and a call-back. |

The **keypad still works** at any point: 1 lost money, 2 check a message, 3 status, 0 responder; 1 / 2 =
yes / no; type numbers and end with #; * skips a question.

- **Hang up while it rings** -> missed call: an SMS now and a call-back (Linphone rings) shortly. The
  call-back asks "how can I help you now?" and the conversation goes on.
- **Hang up in the middle of a report** -> the report is saved for a responder, call-back, trusted
  contact SMS (step 6).

Settings (`.env`): `CALL_START_SECONDS=8` (how long to wait for the caller to start), `CALL_END_SILENCE_MS=900`
(an answer ends this long after they stop talking), `CALL_BEEP=false`, `CALL_BARGE_IN=true` (turn it off if
the voice keeps stopping by itself on a noisy line or a phone without echo cancellation),
`CALL_LLM_TIMEOUT_SECONDS=4` (the most a caller waits for the local AI per turn; "one moment please" plays
after 1.2 s).

### 4a. Check that speech and the keypad get through

1. **Speech-to-text without a phone** (Whisper hears 8 kHz phone audio, Hindi and English):
   ```powershell
   docker compose --profile voice exec callcontrol python scripts/voice_check.py
   ```
   Every line should say PASS. A FAIL names the step (no voice, Whisper missing, wrong words).
2. **Watch a real call**: `docker compose logs -f callcontrol`, call 1930, say something, press a key.
   Each answer logs its length and loudness (never its words):
   `answer ast-...-1: 2.4 s, level -28 dBFS (peak -9) -> 31 characters (hi) in 1.2 s`, and each key
   `call ast-...: key 1`.

| The log says | Meaning / fix |
|---|---|
| `answer ...: 8.0 s, silent (level -62 dBFS)` | Asterisk got no voice from the phone. Linphone: allow the microphone permission, unmute, check the 600 echo test. |
| `answer ...: level -45 dBFS ... -> 0 characters` | Very quiet line: speak closer to the phone; Linphone Settings > Audio: microphone gain up. `CALL_TALK_THRESHOLD=128` makes talk detection more sensitive. |
| `-> 0 characters` at a normal level (-35 to -10 dBFS) | Whisper heard nothing it could write down: run `voice_check.py`; `WHISPER_MODEL=medium` hears Hindi better (slower). |
| `speech-to-text unavailable` | Whisper is not installed or did not load: rebuild with `INSTALL_VOICE=true`. |
| no `key` lines when you press keys | Linphone Settings > Calls (Android: Settings > Calls; iPhone: Settings > Advanced): **DTMF: RFC 2833 on** (or SIP INFO). The server accepts RFC 4733/2833, SIP INFO and in-band tones (`dtmf_mode=auto`). |

To hear what the system heard, set `CALL_DEBUG_RECORDINGS=true`, restart callcontrol, make a call: each
answer is kept as `voice-spool/debug/<call>-<n>.wav` plus the text. It holds what callers said: set it back
to `false` afterwards.

How answers end (`backend/callcontrol/call.py`, `listen`): Asterisk talk detection (`TALK_DETECT`) reports
when the caller starts and stops talking; the recording is stopped ~0.9 s after they stop. Asterisk's own
silence cut-off is not used: it trims everything it judges silent, so a slow start or a quiet line came
back as an empty answer ("आवाज़ नहीं आई"). Nobody talking for 8 s: the recording is still checked (a voice
too quiet for talk detection is heard). Phones that stop sending audio in pauses (silence suppression) end
an answer after ~4 s instead of ~1 s.

### 4c. What makes the call feel like a person

| On the call | How | Setting |
|---|---|---|
| A short "जी, मैंने सुन लिया" / "जी, मैंने नोट कर लिया" ("Okay" / "Right") the moment you stop talking, while the reply is prepared | recorded prompts `voice_hmm_1..3` (run `generate_prompts.py` once after updating) | - |
| Long replies start after their first sentence is ready, the rest is made while it plays | `backend/callcontrol/media.py` `parts` | - |
| Faster speech-to-text | faster-whisper (the same Whisper model, int8 on the CPU), openai-whisper if it cannot load | `STT_ENGINE=auto`, `WHISPER_BEAM_SIZE=3` |
| An answer ending in "...aur" / "matlab" / "and" is listened to a little longer and joined | `call.py` `listen` | `CALL_CONTINUE_SECONDS=2.5` |
| A detail heard on a bad line is read back first: "मैंने सुना: बीस हज़ार रुपये। क्या यह सही है?" | Whisper's own confidence | `CALL_CONFIRM_BELOW=0.45` |
| Switching between Hindi and English mid-call is followed ("in English please" too) | language checked on every answer of 1.2 s or more | `CALL_SWITCH_LANGUAGE_PROB=0.85` |
| Every recorded prompt is checked by Whisper (played back at phone quality) and recorded again until it says its words; a "जी" or "one moment" file that is far too long (babble) is never played | `generate_prompts.py` (`--tries`, `--keys`, `--no-verify`); `media.py` `prompt_sounds_right` | - |
| Check a test call: what was said, with times | Linphone records calls; `scripts/transcribe_recording.py <file>` | - |
| Hindi lines are spoken without English letters (OTP -> "ओटीपी", ramesh@ybl -> "रमेश एट वाई बी एल"); an English sentence in a Hindi line is spoken in English by the same voice; Hinglish answers keep Hindi replies | `backend/voice/hindi_text.py`; after updating run `generate_prompts.py --language hi --force` | - |
| Repeated lines change wording ("आवाज़ नहीं आई" -> "मुझे कुछ सुनाई नहीं दिया") | `<key>_v2`, `<key>_v3` in `backend/i18n/voice/*.json` | `CALL_LINE_VARIANTS=true` |
| A returning caller: "आपका केस 4821 हमारे पास दर्ज है, उसी के बारे में?" | their open case from the last 14 days | `CALL_RECOGNISE_DAYS=14` |
| Asking for an officer: the caller hears an Indian ringback tone; the responder (2001) hears a short summary (amount, time, UTR, where it went) before being connected, so the caller does not repeat it | `call.py` `transfer` | `RESPONDER_LANGUAGE=en` |
| A call-back after a dropped call recaps what was said and asks for the missing detail; the answer (said or typed) updates the case | `followup_service.abandon`, `call_service._update_waiting_case` | - |

The log shows how long each turn took, so it can be measured instead of guessed:
`call ast-...: turn 3: caller stopped -> ack 0.4 s, reply 1.6 s`.

After updating, record the new prompts once (only the missing ones are made). Short lines recorded before
the voice-overrun fix (7 Dec) may hold seconds of babble after the word: record those again with
`--short 30 --force`.
```powershell
docker compose --profile voice exec callcontrol python scripts/generate_prompts.py
docker compose --profile voice exec callcontrol python scripts/generate_prompts.py --short 30 --force
```

### 4d. Optional: Groq for faster, better replies (decision D13)

Off by default; everything works without it. With a free Groq key the conversation replies and/or call
speech-to-text run on Groq, and fall back to the local models whenever Groq is unreachable or rate-limited.

1. Get a key at console.groq.com (free tier). Add to `.env` (never to a tracked file):
   ```
   GROQ_API_KEY=gsk_...
   LLM_PROVIDER=groq      # call / SMS replies: intent when the rules found none, answers to side questions
   STT_PROVIDER=groq      # call answers transcribed by Whisper large-v3 (better Hindi, under a second)
   ```
2. `docker compose --profile voice up -d` (recreates the containers with the new settings), then:
   ```powershell
   docker compose exec backend python scripts/cloud_check.py
   docker compose --profile voice exec callcontrol python scripts/voice_check.py
   ```
   `cloud_check.py` says whether the key works and whether `GROQ_MODEL` / `GROQ_STT_MODEL` are still offered
   (Groq retires models; it lists the current ones if not). The default chat model is `openai/gpt-oss-120b`
   (`openai/gpt-oss-20b` is faster); these think before answering, kept short by `GROQ_REASONING_EFFORT=low`.

What leaves the laptop: with `LLM_PROVIDER=groq`, the caller's words with phone numbers, UPI IDs, e-mail
addresses and long numbers (UTR, account) masked. With `STT_PROVIDER=groq`, the **audio** of each answer:
audio cannot be masked, so a UTR or phone number said aloud is in it. Use demo numbers and synthetic details
on demo calls. Fact extraction, scam analysis and embeddings always stay on the laptop.

The logs say which side answered: `LLM reply by Groq (...) in 0.4 s`, `speech-to-text by Groq (...) in 0.6 s`,
or `Groq llm unavailable (...): using the local model for 60 s`.

## 4b. Fast Hindi voice on an NVIDIA GPU

Lines built during a call (the read-back, "got it: twenty thousand rupees", the case number) are spoken
live. On a laptop CPU the Hindi voice (XTTS-v2) needs 20-40 s for each of them; on an NVIDIA GPU about
1-3 s. English (VITS) is quick on a CPU. To use the GPU:

1. Docker Desktop with the WSL 2 backend and a current NVIDIA driver. Check that Docker sees the GPU:
   `docker run --rm --gpus all ubuntu nvidia-smi` lists your card.
2. In `.env`: `TORCH_INDEX=cu126` (the CUDA build of PyTorch, ~3 GB more to download once) and
   `TTS_DEVICE=auto`.
3. Rebuild and start with the GPU override (it gives Ollama and call control the GPU):
   ```powershell
   docker compose --profile voice build backend
   docker compose -f docker-compose.yml -f docker-compose.gpu.yml --profile voice up -d
   docker compose exec callcontrol python -c "import torch; print(torch.cuda.is_available(), torch.cuda.get_device_name(0))"
   ```
   It prints `True` and your card. `docker compose logs callcontrol` then says
   `warm-up done: ... (voices on cuda)`.

GPU memory: Ollama's llama3.1 8B (~5-6 GB) and XTTS (~2 GB) share the card. On an 8 GB card that is
tight: if the AI gets slow, keep `OLLAMA_MAX_LOADED_MODELS=1`, and leave Whisper on the CPU
(`WHISPER_DEVICE=cpu`, the default). While a line is being made, the caller hears "one moment please".

## 5. Browser phone on `/phone`

1. `SIP_1003_PASSWORD` set and the voice profile running. Restart the web app after changing it:
   `docker compose up -d frontend`.
2. **Once per browser (decision D3):** open **https://localhost:8089/ws** and accept the self-signed
   certificate ("Advanced -> continue"). The page then shows a short error such as "Upgrade Required" -
   that is fine.
3. Open http://localhost:3000/phone -> **Real call from this browser** -> **Call 1930** and allow the
   microphone. Talk as in section 4; the on-screen keys are the keypad.

The microphone works on `localhost` without HTTPS. From another device, serve the site over HTTPS
(`--profile https`) and set `SIP_WSS_URL=wss://<laptop-ip>:8089/ws` (accept that certificate too).

## 6. When the backend is down (failure drill 3)

Stop it: `docker compose stop backend`. Calls to 1930 now hear the busy message (Hindi, then English),
are recorded and leave a note in the `voice-spool` volume; when the backend is back, the beat job sends
an SMS and calls back (docs/FAILURE_DRILL.md). If call control itself is stopped, Asterisk's dial plan
does the same (`deploy/asterisk/golden-hour-fallback.conf`).

## Ports

| Port | What | Open to |
|---|---|---|
| 5060 TCP/UDP | SIP | the Wi-Fi (softphones) |
| 10000-10100 UDP | RTP audio | the Wi-Fi |
| 8089 TCP | wss for the browser phone | the Wi-Fi |
| 8088 TCP | ARI (call control, scripts/test_call.py) | 127.0.0.1 only |

## Troubleshooting

| You see | Do this |
|---|---|
| Linphone "registration failed" | username = extension, password from `.env`, server = laptop IP, transport TCP; `docker compose logs asterisk` |
| 1930 plays "service busy" right away | call control is not connected: `docker compose logs callcontrol` (ARI_PASSWORD, CHANNEL_WEBHOOK_SECRET set?) |
| Beeps instead of words | prompts not recorded (step 2) or the TTS models are missing: callcontrol logs say "TTS unavailable" |
| "आवाज़ नहीं आई" / keys ignored | section 4a: `voice_check.py`, then the `answer ...` / `key` lines in `docker compose logs callcontrol` |
| Your answers are not understood | Whisper loads at start (`CALL_PRELOAD_VOICE=true`); run `voice_check.py`; or type digits and press # |
| The voice keeps stopping by itself | Line noise or echo triggers the barge-in: `CALL_BARGE_IN=false` in `.env`, then `docker compose --profile voice up -d` |
| Press 0 always says "no responder is free" | register extension 2001 on a softphone |
| Call-backs never ring | `VOICE_CALLBACK_MODE=asterisk`, the softphone for that demo number is registered |
| Browser phone "Cannot reach Asterisk" | do section 5 step 2 (certificate), check port 8089 |
| `asterisk` container exits: "Set these in .env" | add the passwords from section 1 |
