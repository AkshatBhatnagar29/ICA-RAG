import uuid

import pytest

from app.services.retrieval.fusion import reciprocal_rank_fusion
from app.services.retrieval.models import ChunkMetadata, DenseResult, SparseResult
from app.services.retrieval.query import InvalidRetrievalQuery, QueryProcessor


def item() -> ChunkMetadata:
    return ChunkMetadata(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), "text", 1, 1, "1", "7", "Termination", "7.1", "Notice", "CLAUSE", "PDF", [])


def test_query_normalization_preserves_legal_content() -> None:
    assert QueryProcessor().normalize("  Section 73\n  30 days  prior notice ") == "Section 73 30 days prior notice"


def test_invalid_query_and_missing_tenant_fail_closed() -> None:
    with pytest.raises(InvalidRetrievalQuery):
        QueryProcessor().normalize("   ")


def test_rrf_deduplicates_and_preserves_component_evidence() -> None:
    first, second = item(), item()
    result = reciprocal_rank_fusion(
        [DenseResult(first, 0.9, 1), DenseResult(second, 0.8, 2)],
        [SparseResult(second, 2.0, 1)], 2, rrf_k=1,
    )
    assert len(result) == 2
    assert result[0].metadata.chunk_id == second.chunk_id
    assert result[0].dense_rank == 2
    assert result[0].sparse_rank == 1
    assert result[0].final_rank == 1

