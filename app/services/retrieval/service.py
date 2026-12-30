from __future__ import annotations

import asyncio
import time
from typing import Any, cast

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.chunk import Chunk, ChunkPassage
from app.observability.metrics import metrics
from app.services.indexing.embeddings import EmbeddingProvider
from app.services.indexing.passages import passage_texts
from app.services.reranking.models import Reranker
from app.services.reranking.service import RerankingError
from app.services.retrieval.bm25 import LocalBM25
from app.services.retrieval.fusion import reciprocal_rank_fusion
from app.services.retrieval.models import (
    ChunkMetadata,
    DenseResult,
    HybridResult,
    RetrievalDiagnostics,
    RetrievalMode,
    RetrievalQuery,
    RetrievalResponse,
    SparseResult,
)
from app.services.retrieval.query import QueryProcessor

# Passages per clause given to the reranker.
RERANKED_PASSAGES = 3


def _metadata(chunk: Chunk) -> ChunkMetadata:
    return ChunkMetadata(
        chunk_id=chunk.id, document_id=chunk.document_id, document_version_id=chunk.document_version_id,
        text=chunk.text, physical_page_start=chunk.physical_page_start,
        physical_page_end=chunk.physical_page_end, printed_page_label=chunk.printed_page_label,
        section_identifier=chunk.section_identifier, section_title=chunk.section_title,
        clause_number=chunk.clause_number, clause_title=chunk.clause_title,
        chunk_type=chunk.chunk_type.value if hasattr(chunk.chunk_type, "value") else str(chunk.chunk_type),
        extraction_method=chunk.extraction_method,
        source_block_provenance=chunk.source_block_provenance,
        tenant_id=chunk.tenant_id,
    )


class RetrievalService:
    def __init__(self, provider: EmbeddingProvider | None = None, rrf_k: int = 60,
                 reranker: Reranker | None = None) -> None:
        self.provider = provider
        self.query_processor = QueryProcessor()
        self.bm25 = LocalBM25()
        self.rrf_k = rrf_k
        self.reranker = reranker

    def _scope_query(self, query: Select[tuple[Chunk]], request: RetrievalQuery) -> Select[tuple[Chunk]]:
        scope = request.scope
        if scope.tenant_id is None:
            raise PermissionError("tenant scope is required for retrieval")
        statement = query.where(Chunk.tenant_id == scope.tenant_id)
        if scope.document_id is not None:
            statement = statement.where(Chunk.document_id == scope.document_id)
        if scope.document_version_id is not None:
            statement = statement.where(Chunk.document_version_id == scope.document_version_id)
        if scope.filters is not None:
            filters = scope.filters
            if filters.section_identifier is not None:
                statement = statement.where(Chunk.section_identifier == filters.section_identifier)
            if filters.clause_number is not None:
                statement = statement.where(Chunk.clause_number == filters.clause_number)
            if filters.chunk_type is not None:
                statement = statement.where(Chunk.chunk_type == filters.chunk_type)
        return statement

    async def _authorized_chunks(self, session: AsyncSession, request: RetrievalQuery) -> list[Chunk]:
        result = await session.execute(self._scope_query(select(Chunk), request).order_by(Chunk.id.asc()))
        return list(result.scalars().all())

    async def dense(self, session: AsyncSession, request: RetrievalQuery, candidate_k: int) -> list[DenseResult]:
        started = time.perf_counter()
        provider = self.provider
        if provider is None:
            raise RuntimeError("RetrievalService requires an embedding provider for dense retrieval")
        vector = await asyncio.to_thread(provider.embed_query, request.query)
        # A clause is as close as its closest passage. Clauses indexed before
        # passages existed fall back to their single vector.
        distance = func.coalesce(func.min(ChunkPassage.embedding.cosine_distance(vector)),
                                 Chunk.embedding.cosine_distance(vector)).label("distance")
        result = await session.execute(
            self._scope_query(select(Chunk, distance), request)
            .outerjoin(ChunkPassage, ChunkPassage.chunk_id == Chunk.id).group_by(Chunk.id)
            .order_by(distance.asc(), Chunk.id.asc()).limit(candidate_k)
        )
        rows = cast(list[tuple[Chunk, Any]], result.all())
        output = [DenseResult(metadata=_metadata(chunk), score=1.0 - float(distance_value), rank=rank)
                for rank, (chunk, distance_value) in enumerate(rows, start=1)]
        metrics.observe("retrieval_dense_latency_ms", (time.perf_counter() - started) * 1000)
        return output

    async def sparse(self, session: AsyncSession, request: RetrievalQuery, candidate_k: int) -> list[SparseResult]:
        started = time.perf_counter()
        chunks = await self._authorized_chunks(session, request)
        output = self.bm25.search(request.query, [_metadata(chunk) for chunk in chunks], candidate_k)
        metrics.observe("retrieval_bm25_latency_ms", (time.perf_counter() - started) * 1000)
        return output

    async def _attach_passages(self, session: AsyncSession, query: str, results: list[HybridResult]) -> None:
        """Give each candidate its few passages closest to the question."""
        if self.provider is None or not results:
            return
        vector = await asyncio.to_thread(self.provider.embed_query, query)
        rows = await session.execute(
            select(ChunkPassage.chunk_id, ChunkPassage.passage_index)
            .where(ChunkPassage.chunk_id.in_([item.metadata.chunk_id for item in results]))
            .order_by(ChunkPassage.embedding.cosine_distance(vector), ChunkPassage.passage_index))
        closest: dict[Any, list[int]] = {}
        for chunk_id, index in rows:
            closest.setdefault(chunk_id, []).append(index)
        for item in results:
            texts = passage_texts(item.metadata.section_title, item.metadata.text)
            item.passages = [texts[index] for index in closest.get(item.metadata.chunk_id, [])[:RERANKED_PASSAGES]
                             if index < len(texts)]

    async def search(self, session: AsyncSession, request: RetrievalQuery) -> RetrievalResponse:
        started = time.perf_counter()
        request.query = self.query_processor.normalize(request.query)
        self.query_processor.validate_scope(request.scope)
        candidate_k = max(request.top_k, request.top_k * 5)
        if request.rerank and self.reranker is not None:
            candidate_k = max(candidate_k, self.reranker.candidate_limit)
        dense: list[DenseResult] = []
        sparse: list[SparseResult] = []
        diagnostics = RetrievalDiagnostics(mode=request.mode, requested_top_k=request.top_k, scope=request.scope)
        if request.mode in (RetrievalMode.DENSE, RetrievalMode.HYBRID):
            dense = await self.dense(session, request, candidate_k)
        if request.mode in (RetrievalMode.SPARSE, RetrievalMode.HYBRID):
            sparse = await self.sparse(session, request, candidate_k)
        result_limit = candidate_k if request.rerank else request.top_k
        if request.mode == RetrievalMode.DENSE:
            results = [HybridResult(metadata=item.metadata, dense_rank=item.rank, dense_score=item.score,
                                    rrf_score=item.score, original_rrf_rank=item.rank,
                                    final_rank=item.rank) for item in dense[:result_limit]]
        elif request.mode == RetrievalMode.SPARSE:
            results = [HybridResult(metadata=item.metadata, sparse_rank=item.rank, sparse_score=item.score,
                                    rrf_score=item.score, original_rrf_rank=item.rank,
                                    final_rank=item.rank) for item in sparse[:result_limit]]
        else:
            fusion_started = time.perf_counter()
            results = reciprocal_rank_fusion(dense, sparse, result_limit, self.rrf_k)
            metrics.observe("retrieval_rrf_latency_ms", (time.perf_counter() - fusion_started) * 1000)
        diagnostics.dense_candidate_count = len(dense)
        diagnostics.sparse_candidate_count = len(sparse)
        dense_ids = {str(item.metadata.chunk_id) for item in dense}
        sparse_ids = {str(item.metadata.chunk_id) for item in sparse}
        diagnostics.fused_candidate_count = len(dense_ids | sparse_ids)
        metrics.observe("retrieval_candidate_count", diagnostics.fused_candidate_count)
        if request.rerank:
            if self.reranker is None:
                raise RerankingError("Reranking was requested but no reranker is configured")
            rerank_started = time.perf_counter()
            try:
                shortlist = results[:self.reranker.candidate_limit]
                await self._attach_passages(session, request.query, shortlist)
                # Inference is CPU-bound; keep the event loop free to serve requests.
                reranked = await asyncio.to_thread(self.reranker.rerank, request.query, shortlist)
            except RerankingError:
                metrics.increment("reranker_failures_total")
                raise
            ranked: list[HybridResult] = []
            for ranked_item in reranked[:request.top_k]:
                ranked_item.result.reranker_score = ranked_item.score
                ranked_item.result.original_rrf_rank = ranked_item.original_rank
                ranked_item.result.final_rank = ranked_item.final_rank
                ranked.append(ranked_item.result)
            # Anything past the shortlist keeps its place behind it.
            rest = results[self.reranker.candidate_limit:][:request.top_k - len(ranked)]
            for final_rank, item in enumerate(rest, start=len(ranked) + 1):
                item.final_rank = final_rank
            results = ranked + rest
            diagnostics.reranker_enabled = True
            diagnostics.reranker_model = self.reranker.model
            diagnostics.reranker_candidate_count = len(reranked)
            diagnostics.reranker_final_count = len(results)
            diagnostics.reranker_latency_ms = (time.perf_counter() - rerank_started) * 1000
            diagnostics.reranker_batch_size = self.reranker.batch_size
            metrics.observe("reranker_latency_ms", diagnostics.reranker_latency_ms or 0.0)
            metrics.observe("reranker_candidate_count", len(reranked))
        else:
            for item in results:
                item.original_rrf_rank = item.original_rrf_rank or item.final_rank
                item.reranker_score = None
        diagnostics.result_count = len(results)
        diagnostics.latency_ms = (time.perf_counter() - started) * 1000
        return RetrievalResponse(results=results, diagnostics=diagnostics)
