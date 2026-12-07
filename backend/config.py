"""Application configuration, loaded from environment variables (see .env.example)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- App ---
    APP_NAME: str = "Rakshak Guardian"
    APP_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"  # development | staging | production
    DEBUG: bool = False
    API_PREFIX: str = ""
    CORS_ORIGINS: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://localhost:5173"]
    )
    LOG_LEVEL: str = "INFO"
    LOG_JSON: bool = True

    # --- Security ---
    SECRET_KEY: str = "change-me-in-production-use-openssl-rand-hex-32"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    PASSWORD_MIN_LENGTH: int = 8
    GOOGLE_CLIENT_ID: str = ""
    PASSWORD_RESET_EXPIRE_MINUTES: int = 60
    EMAIL_VERIFY_EXPIRE_HOURS: int = 48
    REQUIRE_EMAIL_VERIFICATION: bool = False  # block password logins until the email is verified
    BOOTSTRAP_ADMIN_EMAIL: str = ""
    BOOTSTRAP_ADMIN_PASSWORD: str = ""

    # --- Email (any SMTP server; docker compose ships Mailpit for local testing) ---
    EMAIL_ENABLED: bool = True
    SMTP_HOST: str = "mailpit"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_STARTTLS: bool = False
    SMTP_SSL: bool = False
    SMTP_TIMEOUT_SECONDS: float = 15.0
    EMAIL_FROM: str = "Rakshak Guardian <no-reply@rakshak.example>"
    FRONTEND_URL: str = "http://localhost:3000"  # links in emails: {FRONTEND_URL}/reset-password?token=...

    # --- Monitoring ---
    METRICS_ENABLED: bool = True
    METRICS_TOKEN: str = ""  # if set, GET /metrics requires "Authorization: Bearer <token>"

    # --- SMS / phone OTP ---
    # console: log only | email_bridge: deliver SMS text to Mailpit (dev) | webhook: POST JSON to any gateway
    # (e.g. a self-hosted Android SMS gateway) | twilio | msg91 | fast2sms
    SMS_PROVIDER: str = "console"
    SMS_EMAIL_BRIDGE_DOMAIN: str = "sms.rakshak.local"
    SMS_WEBHOOK_URL: str = ""
    SMS_WEBHOOK_TOKEN: str = ""
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM_NUMBER: str = ""
    MSG91_AUTH_KEY: str = ""
    MSG91_OTP_TEMPLATE_ID: str = ""  # DLT-approved template ids (required for Indian SMS)
    MSG91_ALERT_TEMPLATE_ID: str = ""
    FAST2SMS_API_KEY: str = ""
    SMS_SENDER_NAME: str = "Rakshak Guardian"
    OTP_LENGTH: int = 6
    OTP_TTL_SECONDS: int = 300
    OTP_MAX_ATTEMPTS: int = 5
    OTP_RESEND_COOLDOWN_SECONDS: int = 60
    OTP_MAX_PER_HOUR: int = 5
    DEFAULT_COUNTRY_CODE: str = "91"

    # --- Rate limiting ---
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_DEFAULT: str = "120/minute"
    RATE_LIMIT_AUTH: str = "10/minute"
    RATE_LIMIT_AI: str = "20/minute"
    RATE_LIMIT_UPLOAD: str = "10/minute"

    # --- Database ---
    DATABASE_URL: str = "postgresql+psycopg://rakshak:rakshak@postgres:5432/rakshak"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # --- Redis / Celery ---
    REDIS_URL: str = "redis://redis:6379/0"
    CELERY_BROKER_URL: str = "redis://redis:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://redis:6379/2"
    CACHE_TTL_SECONDS: int = 3600

    # --- Storage ---
    UPLOAD_DIR: Path = Path("/data/uploads")
    # Privacy: uploads are deleted right after text extraction; leftovers after 24 h. Analyses
    # (which only keep a redacted 500-character excerpt) are deleted after this many days (0 = keep).
    ANALYSIS_RETENTION_DAYS: int = 180
    # Users must accept the current privacy notice (GET /privacy) before scans, chat, voice or family
    # features process their data. Bump the version when the notice changes to ask again.
    REQUIRE_CONSENT: bool = True
    CONSENT_VERSION: str = "2026-10"
    MAX_UPLOAD_MB: int = 10
    MAX_AUDIO_MB: int = 15
    MAX_PDF_PAGES: int = 10

    # --- Ollama ---
    OLLAMA_BASE_URL: str = "http://ollama:11434"
    OLLAMA_PRIMARY_MODEL: str = "llama3.1:8b"
    OLLAMA_SECONDARY_MODEL: str = "gemma2:9b"  # translations and longer answers
    OLLAMA_EMBED_MODEL: str = "nomic-embed-text"
    OLLAMA_TIMEOUT_SECONDS: float = 180.0
    OLLAMA_KEEP_ALIVE: str = "10m"
    OLLAMA_NUM_CTX: int = 8192  # context window; Indic scripts need more tokens per character
    LLM_ENABLED: bool = True
    # Optional per-language model override, e.g. {"ta": "<model you pulled>"} (JSON)
    OLLAMA_LANGUAGE_MODELS: dict[str, str] = Field(default_factory=dict)

    # --- Risk scoring (calibrate with scripts/evaluate_risk.py) ---
    RISK_MEDIUM_THRESHOLD: int = 25
    RISK_HIGH_THRESHOLD: int = 50
    RISK_CRITICAL_THRESHOLD: int = 75
    SCAN_MAX_TOKENS: int = 600  # cap on the AI's answer per scan; shorter = faster (the prompt asks for ~250)
    RISK_LLM_WEIGHT: float = 0.6  # blended = (1-w)*rules + w*llm; final = max(rules, blended)

    # --- ChromaDB / RAG ---
    CHROMA_HOST: str = "chromadb"
    CHROMA_PORT: int = 8000
    CHROMA_COLLECTION: str = "rakshak_knowledge"
    RAG_TOP_K: int = 4
    RAG_CHUNK_SIZE: int = 900
    RAG_CHUNK_OVERLAP: int = 150
    RAG_MIN_RELEVANCE: float = 0.35
    KNOWLEDGE_DIR: Path = Path(__file__).resolve().parent / "rag" / "knowledge"
    RAG_AUTO_INGEST: bool = True
    KNOWLEDGE_UPLOAD_DIR: Path = Path("/data/knowledge")  # admin uploads + fetched official documents
    KNOWLEDGE_MAX_MB: int = 25
    KNOWLEDGE_SOURCES_FILE: Path = Path(__file__).resolve().parent / "rag" / "sources.json"

    # --- OCR ---
    TESSERACT_CMD: str = "tesseract"
    OCR_LANGUAGES: str = "eng+hin"  # always loaded; the user's script is added per request

    # --- Link checker (Instagram / YouTube / Telegram / X / any web page) ---
    LINK_FETCH_TIMEOUT: float = 12.0
    LINK_MAX_BYTES: int = 2_000_000
    LINK_TRANSCRIBE: bool = True  # listen to short videos with Whisper when there are no subtitles
    LINK_MAX_MEDIA_SECONDS: int = 240
    LINK_USER_AGENT: str = "Mozilla/5.0 (compatible; RakshakGuardian-LinkCheck/1.0; scam-safety check)"

    # --- Golden-hour cases and mock integrations (NCRP / bank / Chakshu; never real) ---
    GOLDEN_HOUR_MINUTES: int = 60
    CASE_NO_START: int = 4821  # first case number; later ones count up
    MOCK_LATENCY_MS_MIN: int = 200  # each mock call waits a random time in this range
    MOCK_LATENCY_MS_MAX: int = 1200
    MOCK_FAILURE_RATE: float = Field(default=0.1, ge=0.0, le=1.0)  # share of mock calls that fail (503)
    MOCK_RETRIES: int = Field(default=3, ge=1, le=10)  # attempts per filing call before giving up
    MOCK_RETRY_BACKOFF_SECONDS: float = 0.5  # doubles after each failed attempt
    SLA_BACKUP_MINUTES: int = 10  # no responder action -> alert the backup responder(s)
    SLA_VICTIM_MINUTES: int = 20  # still nothing -> victim told to call 1930 now (cases are never auto-filed)
    BACKUP_RESPONDER_EMAILS: Annotated[list[str], NoDecode] = Field(default_factory=list)  # empty = all responders
    BOOTSTRAP_RESPONDER_EMAIL: str = ""  # demo responder account created at start-up
    BOOTSTRAP_RESPONDER_PASSWORD: str = ""

    # --- Channels (SMS chat box now; SMS provider / Asterisk later) ---
    SMS_SIMULATOR_ENABLED: bool = True  # the /phone chat box; turn off in production
    SMS_SIMULATOR_PREFIX: str = "+9190000"  # the simulator only accepts these demo numbers (+91 90000 xxxxx)
    CHANNEL_WEBHOOK_SECRET: str = ""  # HMAC-SHA256 secret for provider webhooks; empty = provider webhooks off
    CHANNEL_LLM_TIMEOUT_SECONDS: float = Field(
        default=15, ge=0, le=600
    )  # SMS / call: AI time budget, then rules only (0 = no limit)
    CALL_LLM_TIMEOUT_SECONDS: float = Field(default=4, ge=0, le=60)  # a caller waits at most this per turn (GPU: enough)
    # Failure paths (step 6): call-backs, call <-> SMS matching, abandoned reports, calls recorded while down
    VOICE_EXTENSION_PHONES: str = "1001:+919000012345,1002:+919000023456,1003:+919000034567"  # extension -> demo number
    VOICE_CALLBACK_MODE: str = "simulate"  # simulate (shown in the /phone thread) | asterisk (step 5 dials them)
    VOICE_CALLBACK_DELAY_SECONDS: int = Field(default=20, ge=0, le=3600)  # missed / dropped call -> call back after
    CALLBACK_MAX_ATTEMPTS: int = Field(default=3, ge=1, le=10)
    CALL_MATCH_MINUTES: int = Field(default=5, ge=1, le=60)  # "check a message": wait this long for the SMS
    SMS_ABANDON_MINUTES: int = Field(default=15, ge=1, le=1440)  # report left half-way -> save it and call back
    VOICE_SPOOL_DIR: str = "/data/voice-spool"  # Asterisk leaves calls recorded while the backend was down here
    RESPONDER_EXTENSION: str = "2001"  # press 0 on a call -> this softphone (the responder), case number shown
    # Call control (step 5): the Python app that runs calls through the Asterisk REST Interface
    ARI_URL: str = "http://asterisk:8088"
    ARI_USER: str = "rakshak"
    ARI_PASSWORD: str = ""
    ARI_APP: str = "golden-hour"
    CALLCONTROL_API_URL: str = "http://backend:8000"  # where call events go (signed with CHANNEL_WEBHOOK_SECRET)
    VOICE_MEDIA_DIR: str = "/data/voice-media"  # prompts + spoken replies, shared with Asterisk's sounds/rakshak
    CALL_RING_SECONDS: float = Field(default=3, ge=0, le=20)  # ring first: hanging up meanwhile = a missed call
    CALL_SILENCE_SECONDS: int = Field(default=2, ge=1, le=10)  # answer ends after this silence (only without TALK_DETECT)
    CALL_START_SECONDS: int = Field(default=8, ge=2, le=30)  # wait this long for the caller to start answering
    CALL_END_SILENCE_MS: int = Field(default=900, ge=300, le=5000)  # an answer ends this long after they stop talking
    CALL_MAX_ANSWER_SECONDS: int = Field(default=30, ge=5, le=120)  # one answer is cut off after this
    CALL_TALK_THRESHOLD: int = Field(default=0, ge=0, le=5000)  # TALK_DETECT loudness (0 = Asterisk's 256; quiet line: 128)
    CALL_SILENCE_DB: float = -50.0  # quieter than this (RMS, dBFS) = nothing said; Whisper is not run on silence
    CALL_CONTINUE_SECONDS: float = Field(default=2.5, ge=0, le=10)  # "...aur" / "and...": wait this long for the rest
    CALL_SWITCH_LANGUAGE_PROB: float = Field(default=0.85, ge=0.5, le=1.0)  # switch Hindi <-> English mid-call
    CALL_CONFIRM_BELOW: float = Field(default=0.45, ge=0, le=1)  # a detail heard with less confidence is read back
    CALL_RECOGNISE_DAYS: int = Field(default=14, ge=0, le=90)  # greet a caller with their open case from this period
    RESPONDER_LANGUAGE: str = "en"  # the summary the responder hears before a transferred caller is connected
    CALL_LINE_VARIANTS: bool = True  # repeated lines ("sorry, I could not hear you") change wording turn to turn
    CALL_DEBUG_RECORDINGS: bool = False  # keep each answer (WAV + what was heard) in VOICE_SPOOL_DIR/debug: privacy!
    CALL_BEEP: bool = False  # a beep before each answer (off: the conversation flows like a person talking)
    CALL_BARGE_IN: bool = True  # the caller can interrupt the voice by speaking (Asterisk TALK_DETECT)
    CALL_PRELOAD_VOICE: bool = True  # call control loads Whisper + the voices at start, not on the first call

    # --- Voice ---
    VOICE_ENABLED: bool = True
    WHISPER_MODEL: str = "small"
    # Meaning matching (backend/services/meaning.py): example sentences compared by an open multilingual
    # embedding model in the local Ollama (ollama pull bge-m3). Off or not pulled: rules and the LLM decide.
    MEANING_MATCH_ENABLED: bool = True
    INTENT_EMBED_MODEL: str = "bge-m3"
    MEANING_MATCH_MIN: float = Field(default=0.62, ge=0, le=1)  # similarity needed to trust the closest example
    MEANING_MATCH_MARGIN: float = Field(default=0.03, ge=0, le=1)  # and how much closer than the next label
    MEANING_MATCH_TIMEOUT_SECONDS: float = Field(default=1.5, ge=0.1, le=30)
    # Optional cloud models (decision D13, backend/ai/cloud_llm.py): off by default, local fallback always.
    LLM_PROVIDER: Literal["ollama", "groq"] = "ollama"  # groq = call / SMS conversation replies (text masked)
    STT_PROVIDER: Literal["local", "groq"] = "local"  # groq = call answers transcribed by Groq Whisper (the audio leaves)
    GROQ_API_KEY: str = ""  # .env only, never in a tracked file
    GROQ_BASE_URL: str = "https://api.groq.com/openai/v1"
    GROQ_MODEL: str = "openai/gpt-oss-120b"  # scripts/cloud_check.py lists what Groq offers now
    GROQ_REASONING_EFFORT: str = "low"  # gpt-oss / qwen3: low | medium | high ("" = the model's default)
    GROQ_REASONING_TOKENS: int = Field(default=400, ge=0, le=4000)  # thinking budget on top of each reply
    GROQ_STT_MODEL: str = "whisper-large-v3"
    GROQ_TIMEOUT_SECONDS: float = Field(default=4.0, ge=0.5, le=60)
    CLOUD_COOLDOWN_SECONDS: float = Field(default=60, ge=0, le=3600)  # after a failure, use the local model this long
    STT_ENGINE: str = "auto"  # phone answers: auto (faster-whisper, else openai-whisper) | faster | whisper
    WHISPER_BEAM_SIZE: int = Field(default=1, ge=1, le=5)  # faster-whisper: 1 = fastest, 5 = most careful
    WHISPER_DEVICE: str = "cpu"  # cpu | cuda (Whisper small is quick enough on a CPU; the GPU is kept for XTTS)
    TTS_DEVICE: str = "auto"  # auto (the GPU when PyTorch sees one) | cpu | cuda
    TTS_ENABLED: bool = True
    TTS_MODEL_EN: str = "tts_models/en/ljspeech/vits"
    TTS_MODEL_MULTILINGUAL: str = "tts_models/multilingual/multi-dataset/xtts_v2"
    TTS_HINDI_SPEAKER: str = "Ana Florence"
    # Extra Coqui-compatible voices per language (e.g. AI4Bharat Indic-TTS checkpoints), JSON:
    # {"ta": {"model_path": "/models/indic/ta/fastpitch/best_model.pth", "config_path": ".../config.json",
    #         "vocoder_path": ".../hifigan/best_model.pth", "vocoder_config_path": ".../config.json", "speaker": "female"}}
    TTS_CUSTOM_MODELS: dict[str, dict[str, str]] = Field(default_factory=dict)

    @field_validator("CORS_ORIGINS", "BACKUP_RESPONDER_EMAILS", mode="before")
    @classmethod
    def _split_origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json

                return json.loads(v)
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
