"""Test configuration. Environment variables must be set before the app imports
its settings, so they are set here at import time. Qdrant runs in memory and
the manifest is a temporary SQLite file."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.setdefault("QDRANT_URLS", ":memory:")
os.environ.setdefault("COLLECTION_NAME", "test_policies")
os.environ.setdefault("MANIFEST_DB", ":memory:")
os.environ.setdefault("LOG_LEVEL", "WARNING")
os.environ.setdefault("SCORE_THRESHOLD", "0.50")
os.environ.setdefault("LLM_BASE_URL", "http://mock-llm.local/v1")
os.environ.setdefault("EMBEDDING_THREADS", "2")
