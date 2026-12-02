"""Settings from environment (.env locally, App Runner env vars in prod)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")

DATA_DIR = ROOT / "data"
SAMPLE_ARTWORK = DATA_DIR / "artwork.pdf"
SAMPLE_SPEC = DATA_DIR / "content_sheet.xlsx"
SAMPLE_EMAIL = DATA_DIR / "email.txt"
STATE_DIR = Path(os.getenv("STATE_DIR", ROOT / "var"))
STATE_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = STATE_DIR / "sessions.sqlite3"
UPLOAD_DIR = STATE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
STATIC_DIR = Path(os.getenv("STATIC_DIR", ROOT / "frontend" / "dist"))

AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
ERGO_MODEL_ID = os.getenv("ERGO_MODEL_ID", "")
# "bedrock" = real Ergo calls. "replay" = replay a recorded transcript from
# eval/fixtures (offline dev / demo fallback; clearly labelled in the UI).
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "bedrock")
REPLAY_FIXTURE = os.getenv("REPLAY_FIXTURE", "")
MAX_TOOL_CALLS = int(os.getenv("MAX_TOOL_CALLS", "40"))
PRICE_IN_PER_M = float(os.getenv("PRICE_IN_PER_M", "1.0"))
PRICE_OUT_PER_M = float(os.getenv("PRICE_OUT_PER_M", "3.0"))
