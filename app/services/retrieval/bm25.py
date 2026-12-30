from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

from app.services.indexing.passages import heading_text
from app.services.retrieval.models import ChunkMetadata, SparseResult

# Keep legal identifiers and numeric phrases as tokens. Punctuation that carries
# identifier meaning is retained in the same token (for example 12.3(a)).
_TOKEN_RE = re.compile(r"(?:\d+(?:\.\d+)+(?:\([a-zA-Z0-9]+\))?|[a-zA-Z]+(?:[-'][a-zA-Z]+)*|\d+|[\u0900-\u097f]+)", re.UNICODE)


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).casefold()
    return _TOKEN_RE.findall(text)


# Words that appear in nearly every question and clause and only add noise.
_STOP_WORDS = frozenset(
    "a an the of to in on for and or is are was were be been by with as at from that this these those it its what "
    "which who whom when where how does do did must may can could should shall will would any if than then there "
    "under into not no has have had about between after before during each their his her them they he she you your "
    "we our i".split()
)
_SUFFIXES = (("ies", "y"), ("sses", "ss"), ("ations", "ate"), ("ation", "ate"), ("ments", "ment"),
             ("ing", ""), ("ed", ""), ("es", "e"), ("s", ""))


def _stem(word: str) -> str:
    for suffix, replacement in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not (suffix == "s" and word.endswith("ss")):
            word = word[:-len(suffix)] + replacement
            break
    return word[:-1] if word.endswith("e") and len(word) > 4 else word


def search_terms(text: str) -> list[str]:
    """Tokens for matching: no stop words, and one form for "terminates" and "terminated"."""
    words = tokenize(text.replace("’", "'"))
    words = [word[:-2] if word.endswith("'s") else word for word in words]
    return [_stem(word) for word in words if word not in _STOP_WORDS]


class LocalBM25:
    """Deterministic BM25 over the authorized chunk set.

    This intentionally does not build a persistent inverted index in Phase 5.
    At larger corpus sizes, measured latency and memory should drive a future
    PostgreSQL FTS or dedicated sparse-index decision.
    """

    def __init__(self, k1: float = 1.2, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b

    def search(self, query: str, chunks: Sequence[ChunkMetadata], top_k: int) -> list[SparseResult]:
        query_terms = search_terms(query)
        if not query_terms or not chunks:
            return []
        documents = [search_terms(f"{heading_text(chunk.section_title)} {chunk.text}") for chunk in chunks]
        avgdl = sum(len(doc) for doc in documents) / len(documents)
        document_frequency: Counter[str] = Counter()
        for doc in documents:
            document_frequency.update(set(doc))
        scored: list[tuple[float, ChunkMetadata]] = []
        for chunk, doc in zip(chunks, documents, strict=True):
            frequencies = Counter(doc)
            score = 0.0
            for term in query_terms:
                if not frequencies[term]:
                    continue
                df = document_frequency[term]
                idf = math.log(1.0 + (len(documents) - df + 0.5) / (df + 0.5))
                denominator = frequencies[term] + self.k1 * (1.0 - self.b + self.b * len(doc) / avgdl)
                score += idf * frequencies[term] * (self.k1 + 1.0) / denominator
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: (-item[0], str(item[1].chunk_id)))
        return [SparseResult(metadata=chunk, score=score, rank=rank)
                for rank, (score, chunk) in enumerate(scored[:top_k], start=1)]
