import pytest

from app.services.indexing.chunking import HierarchicalChunker
from app.services.ingestion.processing_models import BlockType
from app.services.ingestion.structure import classify_block


@pytest.mark.parametrize("text", [
    "3. Termination. Either party may terminate on 30 days' notice.",
    "12) Governing Law",
    "7.1 Notice period",
    "7.1. Notice period",
])
def test_numbered_clauses_are_headings(text: str) -> None:
    assert classify_block(text) == BlockType.HEADING


@pytest.mark.parametrize("text", ["(a) the supplier's personnel", "- monthly report", "1. five business days"])
def test_list_items_stay_list_items(text: str) -> None:
    assert classify_block(text) == BlockType.LIST


def test_inline_clause_heading_is_separated_from_its_text() -> None:
    assert HierarchicalChunker._heading_parts("3. Termination. Either party may leave.") == ("3.", "Termination")
    assert HierarchicalChunker._heading_parts("3. Renewal. The term\nrenews.") == ("3.", "Renewal")
    assert HierarchicalChunker._heading_parts("7.1 Notice period") == ("7.1", "Notice period")
