"""Download the embedding model into EMBEDDING_CACHE_PATH at image build time."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings
from app.services.indexing.embeddings import shared_embedding_provider

if __name__ == "__main__":
    settings = Settings()
    vector = shared_embedding_provider(settings).embed_query("warm up")
    print(f"{settings.embedding_model} ({settings.embedding_model_file}) ready, {len(vector)} dimensions")
