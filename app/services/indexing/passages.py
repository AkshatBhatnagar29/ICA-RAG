"""Split a clause into short overlapping passages for embedding.

One vector for a whole page of text blurs its individual sentences, and the
embedding model ignores everything after 512 tokens. Searching short passages
finds the right clause; the full clause is still what the reader and the
language model receive.
"""

from __future__ import annotations

PASSAGE_WORDS = 120
PASSAGE_STRIDE = 90
MAX_EMBEDDED_TITLE = 120
MAX_KEYWORD_TITLE = 160


def heading_text(section_title: str | None) -> str:
    return " ".join((section_title or "").split())[:MAX_KEYWORD_TITLE]


def passage_texts(section_title: str | None, text: str) -> list[str]:
    """Return the passages of one clause, each carrying the clause heading."""
    words = text.split()
    if not words:
        return []
    starts = range(0, max(1, len(words) - PASSAGE_WORDS + PASSAGE_STRIDE), PASSAGE_STRIDE)
    passages = [" ".join(words[start:start + PASSAGE_WORDS]) for start in starts]
    title = heading_text(section_title)
    # A long "title" is really the clause itself, so repeating it adds nothing.
    if not title or len(title) >= MAX_EMBEDDED_TITLE:
        return passages
    return [passage if passage.startswith(title[:30]) else f"{title}. {passage}" for passage in passages]
