import re

from app.services.ingestion.processing_models import BlockType

_NUMBERED = re.compile(r"^(?:\d+(?:\.\d+)*|[IVXLC]+)[.)]?\s+\S+", re.IGNORECASE)
# "3. Termination. Either party ..." opens a clause. It must not be read as a list
# item, or the whole contract collapses into a single chunk.
_NUMBERED_CLAUSE = re.compile(r"^\d{1,3}(?:\.\d+)*[.)]\s+[A-Z\u0900-\u097f]")
_ALL_CAPS = re.compile(r"^[A-Z][A-Z0-9 &'’(),:/-]{2,}$")
_LIST = re.compile(r"^(?:[-*•]|\(?\d+[.)]|\(?[a-z][.)])\s+")


def classify_block(text: str, style: str | None = None) -> BlockType:
    if style and style.lower().startswith("heading"):
        return BlockType.HEADING
    if _NUMBERED_CLAUSE.match(text):
        return BlockType.HEADING
    if _LIST.match(text):
        return BlockType.LIST
    if _NUMBERED.match(text) or _ALL_CAPS.match(text):
        return BlockType.HEADING
    return BlockType.PARAGRAPH


def section_for(blocks: list[tuple[str, BlockType, str | None]]) -> list[str | None]:
    current: str | None = None
    result: list[str | None] = []
    for text, block_type, _ in blocks:
        if block_type == BlockType.HEADING:
            current = text
        result.append(current)
    return result

