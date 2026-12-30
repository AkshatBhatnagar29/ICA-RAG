from __future__ import annotations

import asyncio
import re
import uuid
from itertools import zip_longest
from typing import Any

from sqlalchemy import Select, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.models.legal import LegalChunk, LegalCorpusVersion, LegalDocument, LegalDocumentVersion
from app.services.indexing.embeddings import EmbeddingProvider
from app.services.legal.models import LegalEvidence, LegalQuery
from app.services.reranking.models import Reranker
from app.services.retrieval.bm25 import tokenize
from app.services.retrieval.fusion import reciprocal_rank_fusion
from app.services.retrieval.models import ChunkMetadata, DenseResult, RetrievalMode, SparseResult

# Ranking cost grows with the number of words, and a pasted page has hundreds.
MAX_KEYWORDS = 80
_SECTION = re.compile(r"\b(?:section|sec\.|s\.)\s*(\d{1,3}[a-z]{0,2})\b", re.IGNORECASE)


def expand_terms(text: str, glossary: object) -> str:
    """Add the words an old Act uses for the everyday words in a question."""
    if not isinstance(glossary, dict):
        return text
    added = [str(terms) for words, terms in glossary.items()
             if re.search(rf"\b(?:{'|'.join(re.escape(word) for word in str(words).split('|'))})\b", text, re.IGNORECASE)]
    return f"{text} ({'; '.join(added)})" if added else text


class LegalRetrievalService:
    """Hybrid retrieval over legal_chunks only.

    Contract chunks are never queried by this service. Legal evidence keeps its
    corpus/document/version provenance so callers can build an auditable result.
    """

    def __init__(self, provider: EmbeddingProvider | None = None,
                 reranker: Reranker | None = None, rrf_k: int = 60, min_similarity: float = 0.0) -> None:
        self.provider = provider
        self.reranker = reranker
        self.min_similarity = min_similarity
        self.rrf_k = rrf_k

    async def _dense_ids(self, session: AsyncSession, query: LegalQuery, source_type: str,
                         vector: list[float], limit: int) -> list[uuid.UUID]:
        # "+ 0" keeps the approximate index out: it filters by source after the
        # search and would miss the few statutes among thousands of judgments.
        distance = LegalChunk.embedding.cosine_distance(vector) + 0
        rows = await session.execute(self._in_corpus(select(LegalChunk.id), query, source_type).order_by(distance.asc()).limit(limit))
        return list(rows.scalars().all())

    async def _keyword_ids(self, session: AsyncSession, query: LegalQuery, source_type: str, limit: int) -> list[uuid.UUID]:
        # Tokens hold only letters, digits and inner punctuation, and quoting
        # keeps that punctuation from being read as a search operator.
        terms = [token.replace("'", " ") for token in dict.fromkeys(tokenize(query.text)) if len(token) > 1][:MAX_KEYWORDS]
        if not terms:
            return []
        words = func.to_tsquery('english', " | ".join(f"'{term}'" for term in terms))
        rank = func.ts_rank(LegalChunk.search_vector, words, 1)
        rows = await session.execute(self._in_corpus(select(LegalChunk.id), query, source_type)
            .where(LegalChunk.search_vector.op("@@")(words)).order_by(rank.desc(), LegalChunk.id.asc()).limit(limit))
        return list(rows.scalars().all())

    @staticmethod
    def _in_corpus(statement: Select[Any], query: LegalQuery, source_type: str) -> Select[Any]:
        return (statement.join(LegalDocumentVersion, LegalDocumentVersion.id == LegalChunk.legal_document_version_id)
                .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.legal_document_id)
                .where(LegalDocument.corpus_version_id == query.corpus_version_id, LegalDocument.source_type == source_type))

    @staticmethod
    def _metadata(row: tuple[LegalChunk, LegalDocumentVersion, LegalDocument, LegalCorpusVersion]) -> ChunkMetadata:
        chunk, version, document, corpus = row
        return ChunkMetadata(
            chunk_id=chunk.id, document_id=document.id, document_version_id=version.id,
            text=chunk.text, physical_page_start=chunk.physical_page_start,
            physical_page_end=chunk.physical_page_end, printed_page_label=None,
            section_identifier=chunk.section_identifier, section_title=document.title,
            clause_number=chunk.article_identifier, clause_title=chunk.section_identifier,
            chunk_type="LEGAL", extraction_method="legal-corpus",
            source_block_provenance=chunk.source_provenance, tenant_id=None, corpus="legal",
            source_type=document.source_type, source_citation=document.citation,
            corpus_version_id=corpus.id, legal_document_version_id=version.id,
            subsection_identifier=chunk.subsection_identifier,
            paragraph_identifier=chunk.paragraph_identifier)

    @staticmethod
    def _evidence(result: ChunkMetadata, rank: int, evidence_id: str) -> LegalEvidence:
        if result.corpus_version_id is None:
            raise ValueError("legal result is missing corpus version provenance")
        return LegalEvidence(evidence_id=evidence_id, legal_chunk_id=result.chunk_id,
            legal_document_version_id=result.legal_document_version_id or result.document_version_id,
            corpus_version_id=result.corpus_version_id, text=result.text,
            source_type=result.source_type or "unknown", source_citation=result.source_citation,
            title=result.section_title or "", section_identifier=result.section_identifier,
            subsection_identifier=result.subsection_identifier, article_identifier=result.clause_number,
            paragraph_identifier=result.paragraph_identifier, physical_page_start=result.physical_page_start,
            physical_page_end=result.physical_page_end, source_provenance=result.source_block_provenance)

    async def _load(self, session: AsyncSession, ids: list[uuid.UUID],
                    vector: list[float] | None) -> dict[uuid.UUID, tuple[ChunkMetadata, float]]:
        if not ids:
            return {}
        distance = LegalChunk.embedding.cosine_distance(vector) if vector is not None else literal(0.0)
        rows = await session.execute(select(LegalChunk, LegalDocumentVersion, LegalDocument, LegalCorpusVersion, distance)
            .options(defer(LegalChunk.embedding))
            .join(LegalDocumentVersion, LegalDocumentVersion.id == LegalChunk.legal_document_version_id)
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.legal_document_id)
            .join(LegalCorpusVersion, LegalCorpusVersion.id == LegalDocument.corpus_version_id)
            .where(LegalChunk.id.in_(set(ids))))
        return {row[0].id: (self._metadata((row[0], row[1], row[2], row[3])), 1.0 - float(row[4])) for row in rows.all()}

    @staticmethod
    def _best_per_document(items: list[ChunkMetadata]) -> list[ChunkMetadata]:
        """Keep the best passage of each source, so one judgment cannot fill the list."""
        seen: set[uuid.UUID] = set()
        return [item for item in items if not (item.document_id in seen or seen.add(item.document_id))]

    async def _named_sections(self, session: AsyncSession, query: LegalQuery) -> list[ChunkMetadata]:
        """The sections a question names, such as "section 27 of the Contract Act"."""
        numbers = {match.upper() for match in _SECTION.findall(query.text)}
        if not numbers:
            return []
        rows = (await session.execute(select(LegalChunk.id, LegalDocument.citation)
            .join(LegalDocumentVersion, LegalDocumentVersion.id == LegalChunk.legal_document_version_id)
            .join(LegalDocument, LegalDocument.id == LegalDocumentVersion.legal_document_id)
            .where(LegalDocument.corpus_version_id == query.corpus_version_id, LegalChunk.chunk_index == 0,
                   LegalChunk.section_identifier.in_(numbers)))).all()
        asked = query.text.casefold()
        named = [key for key, citation in rows if citation
                 and citation.partition(", ")[2].partition(" Act")[0].casefold().removeprefix("indian ") + " act" in asked]
        found = await self._load(session, named or [key for key, _ in rows], None)
        return [item for item, _ in found.values()]

    async def _ranked(self, session: AsyncSession, query: LegalQuery, source_type: str,
                      vector: list[float] | None, mode: RetrievalMode, min_best: float | None = None) -> list[ChunkMetadata]:
        # One long judgment can fill many places, so look well past top_k.
        limit = max(50, query.top_k * 10)
        dense_ids = await self._dense_ids(session, query, source_type, vector, limit) if vector is not None else []
        keyword_ids = [] if mode == RetrievalMode.DENSE else await self._keyword_ids(session, query, source_type, limit)
        found = await self._load(session, dense_ids + keyword_ids, vector)
        dense = [DenseResult(metadata=found[key][0], score=found[key][1], rank=rank)
                 for rank, key in enumerate(dense_ids, 1)]
        sparse = [SparseResult(metadata=found[key][0], score=1.0 / rank, rank=rank)
                  for rank, key in enumerate(keyword_ids, 1)]
        ordered = [item.metadata for item in reciprocal_rank_fusion(dense, sparse, limit, self.rrf_k)]
        if vector is not None and min_best is not None:
            # One question for the whole list: is this source about the subject at all?
            ordered = ordered if dense and dense[0].score >= min_best else []
        elif vector is not None:
            ordered = [item for item in ordered if found[item.chunk_id][1] >= self.min_similarity]
        return self._best_per_document(ordered)

    async def search(self, session: AsyncSession, query: LegalQuery, *, mode: RetrievalMode = RetrievalMode.HYBRID) -> list[LegalEvidence]:
        if query.tenant_id is None:
            raise PermissionError("tenant scope is required for legal retrieval")
        settings = (await session.scalar(select(LegalCorpusVersion.legal_metadata).where(
            LegalCorpusVersion.id == query.corpus_version_id))) or {}
        named = await self._named_sections(session, query)
        query = query.model_copy(update={"text": expand_terms(query.text, settings.get("glossary"))})
        min_best = settings.get("min_best_similarity")
        vector: list[float] | None = None
        if mode in (RetrievalMode.DENSE, RetrievalMode.HYBRID):
            if self.provider is None:
                raise RuntimeError("Legal dense retrieval requires an embedding provider")
            vector = await asyncio.to_thread(self.provider.embed_query, query.text)
        source_types = (await session.execute(select(LegalDocument.source_type).distinct().where(
            LegalDocument.corpus_version_id == query.corpus_version_id).order_by(LegalDocument.source_type.desc()))).scalars()
        # Rank each kind of source on its own and alternate between them, or
        # long judgments would push every short statute out of the results.
        ranked = [await self._ranked(session, query, source_type, vector, mode,
                                     float(str(min_best)) if min_best is not None else None) for source_type in source_types.all()]
        ordered = [item for group in zip_longest(*ranked) for item in group if item is not None]
        if self.reranker and ordered:
            from app.services.retrieval.models import HybridResult
            reranked = self.reranker.rerank(query.text, [HybridResult(metadata=x, final_rank=i) for i, x in enumerate(ordered, 1)])
            ordered = [item.result.metadata for item in reranked]
        ordered = self._best_per_document(named + ordered)
        return [self._evidence(item, rank, f"L{rank}") for rank, item in enumerate(ordered[:query.top_k], 1)]
