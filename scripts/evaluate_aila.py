"""Score legal search against AILA's answer key (50 questions).

    python scripts/evaluate_aila.py [number of questions]
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.models.legal import LegalCorpusVersion
from app.services.indexing.embeddings import shared_embedding_provider
from app.services.legal.bundled import AILA_FOLDER, AILA_NAME, load_aila
from app.services.legal.evaluation import mean_reciprocal_rank, recall_at_k
from app.services.legal.models import LegalQuery
from app.services.legal.retrieval import LegalRetrievalService
from app.services.retrieval.models import RetrievalMode


async def main(count: int) -> None:
    settings = get_settings()
    provider = shared_embedding_provider(settings)
    engine = create_async_engine(settings.database_url)
    key = json.loads((AILA_FOLDER / "answer-key.json").read_text(encoding="utf-8"))[:count]
    async with async_sessionmaker(engine)() as session:
        await load_aila(session, provider)
        corpus_id = await session.scalar(select(LegalCorpusVersion.id).where(LegalCorpusVersion.corpus_name == AILA_NAME))
        service = LegalRetrievalService(provider)
        for mode in (RetrievalMode.DENSE, RetrievalMode.SPARSE, RetrievalMode.HYBRID):
            for kind in ("STATUTE", "CASE_LAW"):
                recall, mrr = [], []
                for item in key:
                    expected = set(item["relevant"][kind])
                    if not expected:
                        continue
                    text = item["question"][:4000]
                    found = await service.search(session, LegalQuery(text=text, deterministic_text=text, top_k=50,
                        tenant_id=uuid.UUID(int=1), corpus_version_id=corpus_id), mode=mode)
                    ranked = [str(result.source_provenance[0]["document"]) for result in found if result.source_type == kind]
                    recall.append(recall_at_k(ranked, expected, 10))
                    mrr.append(mean_reciprocal_rank(ranked, expected))
                print(f"{mode.value:8} {kind:9} questions={len(recall)} recall@10={sum(recall)/len(recall):.3f} "
                      f"MRR={sum(mrr)/len(mrr):.3f}", flush=True)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 50))
