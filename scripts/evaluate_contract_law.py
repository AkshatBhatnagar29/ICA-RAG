"""Score contract law search on plain questions whose sections are known.

    python scripts/evaluate_contract_law.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.models.legal import LegalCorpusVersion
from app.services.indexing.embeddings import shared_embedding_provider
from app.services.legal.bundled import CONTRACT_LAW, load_corpus
from app.services.legal.query import build_legal_query
from app.services.legal.retrieval import LegalRetrievalService

SHORT = {"ICA": "Indian Contract Act, 1872", "SRA": "Specific Relief Act, 1963", "SGA": "Sale of Goods Act, 1930"}


async def main() -> None:
    settings = get_settings()
    provider = shared_embedding_provider(settings)
    engine = create_async_engine(settings.database_url)
    questions = json.loads((CONTRACT_LAW.folder / "questions.json").read_text(encoding="utf-8"))
    async with async_sessionmaker(engine)() as session:
        await load_corpus(session, provider, CONTRACT_LAW)
        corpus_id = await session.scalar(select(LegalCorpusVersion.id).where(LegalCorpusVersion.corpus_name == CONTRACT_LAW.name))
        service = LegalRetrievalService(provider, min_similarity=settings.legal_min_similarity)
        for name, items in questions.items():
            ranks = await score(session, service, corpus_id, items)
            print(name, ", ".join(f"top {limit}: {sum(1 for rank in ranks if rank and rank <= limit)} of {len(ranks)}"
                                  for limit in (1, 3, 5, 10)))
    await engine.dispose()


async def score(session: AsyncSession, service: LegalRetrievalService, corpus_id: uuid.UUID,
                questions: list[tuple[str, list[str]]]) -> list[int | None]:
    ranks: list[int | None] = []
    for question, sections in questions:
        expected = {f"Section {name.split()[1]}, {SHORT[name.split()[0]]}" for name in sections}
        query = build_legal_query(question, uuid.UUID(int=1), corpus_id).model_copy(update={"top_k": 10})
        found = [item.source_citation for item in await service.search(session, query)]
        rank = next((place for place, citation in enumerate(found, 1) if citation in expected), None)
        ranks.append(rank)
        if rank is None or rank > 3:
            print(f"{rank or 'missed'}: {question} (first: {found[:1]})")
    return ranks


if __name__ == "__main__":
    asyncio.run(main())
