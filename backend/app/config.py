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
PARSE_TIMEOUT_SECONDS = float(os.getenv("COHERE_PARSE_TIMEOUT_SECONDS", "60"))
TRANSLATE_MODEL = os.getenv("COHERE_TRANSLATE_MODEL", "north-small-translate-1.0")
TRANSLATE_BATCH_MODEL = os.getenv("COHERE_TRANSLATE_BATCH_MODEL", CHAT_MODEL)
TRANSCRIBE_MODEL = os.getenv("COHERE_TRANSCRIBE_MODEL", "cohere-transcribe-03-2026")

EXPORTED_MODEL_PATH = os.getenv("EXPORTED_MODEL_PATH", "./models/mock_model.json")

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEMO_DATABASE_PATH = DATA_DIR / "demo.sqlite3"
DEMO_LABELS_DIR = DATA_DIR / "demo_labels"
DATABASE_PATH = os.getenv("DATABASE_PATH", str(DEMO_DATABASE_PATH))
# Keep the large cohort and optional seeds separate from the checked-in demo by default.
BATCH_DATABASE_PATH = os.getenv("DATABASE_PATH", str(DATA_DIR / "patients.sqlite3"))

# SMS alerting (Twilio, outbound only). Empty credentials or recipients disable
# sending; the rule still evaluates and records skipped alerts.
TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER", "")  # the sending number
# This server's public address, for exports that hand media to Twilio: the carrier
# fetches MMS pages from here, so it must be reachable from outside (empty = feature off).
EXPORTS_BASE_URL = os.getenv("EXPORTS_BASE_URL", "")
ALERT_PHONE_NUMBERS = os.getenv("ALERT_PHONE_NUMBERS", "")  # comma-separated on-call recipients
ALERT_THRESHOLD = float(os.getenv("ALERT_THRESHOLD", "0.7"))  # fire an SMS when the score crosses this

# The system is single-hospital: every patient record is stamped with this
# hospital, whatever the import source said (the number is a model input
# feature, not a site distinction).
HOSPITAL_NUM = 1


def _fraction(name: str, default: float) -> float:
    """A probability-scale setting from the environment: a number strictly between 0 and 1."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number between 0 and 1, got {raw!r}") from None
    if not 0 < value < 1:
        raise ValueError(f"{name} must be strictly between 0 and 1, got {value}")
    return value


# A patient is "worth investigating" when the embedding model's probability is at least this.
INVESTIGATE_THRESHOLD = _fraction("INVESTIGATE_THRESHOLD", 0.10)
# The narrow model (blind to ECG and troponin) "exceeds" the embedding model when its probability is higher by at
# least this much (probability points, so 0.10 is ten percentage points).
DISAGREEMENT_MARGIN = _fraction("DISAGREEMENT_MARGIN", 0.10)

# Folder holding the synthetic dataset's label files (labels_train.csv, ...). Labels are read without copying them
# into the database. Cohere demo cases use the bundled demo labels.
OUTCOME_LABELS_DIR = os.getenv("OUTCOME_LABELS_DIR") or os.getenv("SYNTHETIC_DATA_DIR") or ""
