"""Environment configuration. Secrets only via env vars — never hardcode keys."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

CO_API_KEY = os.getenv("CO_API_KEY", "")
CHAT_MODEL = os.getenv("COHERE_CHAT_MODEL", "command-a-plus-05-2026")
# Cohere offers no North vision model, so vision defaults to the
# vision-capable chat model.
VISION_MODEL = os.getenv("COHERE_VISION_MODEL", CHAT_MODEL)
FAST_CHAT_MODEL = os.getenv("COHERE_FAST_CHAT_MODEL", "north-internal-experimental")
EMBED_MODEL = os.getenv("COHERE_EMBED_MODEL", "embed-v5.0-pro")
RERANK_MODEL = os.getenv("COHERE_RERANK_MODEL", "rerank-v5.0-pro")
PARSE_MODEL = os.getenv("COHERE_PARSE_MODEL", "parse-v5.0")
TRANSLATE_MODEL = os.getenv("COHERE_TRANSLATE_MODEL", "north-small-translate-1.0")
TRANSCRIBE_MODEL = os.getenv("COHERE_TRANSCRIBE_MODEL", "cohere-transcribe-03-2026")

EXPORTED_MODEL_PATH = os.getenv("EXPORTED_MODEL_PATH", "./models/mock_model.json")

# SQLite file holding patients, notes, risk assessments and the structured clinical record
DATABASE_PATH = os.getenv(
    "DATABASE_PATH", str(Path(__file__).resolve().parent.parent / "data" / "patients.sqlite3")
)

# SMS alerting (Twilio, outbound only). Empty credentials or recipients disable
# sending; the rule still evaluates and records skipped alerts.
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER", "")  # the sending number
ALERT_PHONE_NUMBERS = os.getenv("ALERT_PHONE_NUMBERS", "")  # comma-separated on-call recipients
ALERT_THRESHOLD = float(os.getenv("ALERT_THRESHOLD", "0.7"))  # fire at or above this score
ALERT_RE_DELTA = float(os.getenv("ALERT_RE_DELTA", "0.1"))  # re-alert after climbing another this much
