"""Call control for Asterisk (docs/PROJECT_PLAN.md §10.2, step 5).

A small asyncio program that runs every call to 1930 through the Asterisk REST Interface (ARI):
httpx for the REST calls and websockets for the event stream (decision D4; no ari-py). It does not
decide anything itself: each thing that happens on a call is sent to the backend
(POST /channels/voice/event, signed), and the backend answers with what to say and what to expect
next. This program only does the telephony and the audio: ringing, answering, playing prompts
(pre-recorded files, or XTTS speech converted to 8 kHz), reading the keypad, recording an answer until
silence and transcribing it with Whisper, transfers to the responder, and the call-backs the backend
schedules. Run: python -m backend.callcontrol
"""
