"""Load the legal sources that ship with the application.

The passages and their vectors are built ahead of time by
scripts/build_aila_corpus.py and scripts/build_contract_law_corpus.py, so a small host only has to insert rows.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.legal import LegalChunk, LegalCorpusVersion, LegalDocument, LegalDocumentVersion
from app.services.datasets.legal import content_checksum, stable_uuid
from app.services.indexing.embeddings import EmbeddingProvider

logger = logging.getLogger(__name__)

AILA_FOLDER = Path(__file__).resolve().parents[3] / "corpora/aila-2019"
AILA_NAME = "AILA: Supreme Court judgments and statutes"
AILA_RELEASE = "2019"
AILA_URI = "https://doi.org/10.5281/zenodo.4063986"
AILA_NOTE = ("AILA is a 2019 research dataset of 82 statute sections and 186 Supreme Court of India judgments, mostly on "
             "criminal, constitutional and service law. It does not contain the Indian Contract Act, does not name the "
             "Act or section number of a statute, and includes laws that have since been replaced, such as the "
             "Indian Penal Code (replaced on 1 July 2024).")
CONTRACT_LAW_FOLDER = AILA_FOLDER.parent / "contract-law"
CONTRACT_LAW_NAME = "Indian Contract Act and related Acts"
CONTRACT_LAW_RELEASE = "India Code 2024"
CONTRACT_LAW_NOTE = ("This source holds the Indian Contract Act 1872, the Specific Relief Act 1963 and the Sale of Goods Act "
                     "1930, as published on India Code. It does not include court judgments or later amendments.")
NAMESPACE = uuid.UUID("5a7c5d0e-5d86-4d0f-9d53-0d6b1c1f2a19")
_LOCK = 7201909
_BATCH = 200


@dataclass(frozen=True)
class BundledCorpus:
    folder: Path
    name: str
    release: str
    uri: str
    note: str
    license: str
    dataset: str
    prefix: str = ""      # keeps ids apart between corpora; AILA's ids predate it
    search: dict[str, Any] = field(default_factory=dict)      # search settings kept with the corpus


AILA = BundledCorpus(AILA_FOLDER, AILA_NAME, AILA_RELEASE, AILA_URI, AILA_NOTE, "CC-BY-4.0", "AILA 2019")
CONTRACT_LAW = BundledCorpus(CONTRACT_LAW_FOLDER, CONTRACT_LAW_NAME, CONTRACT_LAW_RELEASE, "https://www.indiacode.nic.in",
                             CONTRACT_LAW_NOTE, "Government of India legislation", "India Code", "contract-law:",
                             {"min_best_similarity": 0.82,
                              "glossary": json.loads((CONTRACT_LAW_FOLDER / "glossary.json").read_text(encoding="utf-8"))})
# The newest corpus is offered first, so contract law is loaded last.
BUNDLED = (AILA, CONTRACT_LAW)


def read_documents(folder: Path = AILA_FOLDER) -> Iterator[dict[str, Any]]:
    with gzip.open(folder / "documents.jsonl.gz", "rt", encoding="utf-8") as source:
        for line in source:
            yield json.loads(line)


def _decision_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%d %B %Y").date()
    except ValueError:
        return None


async def load_corpus(session: AsyncSession, provider: EmbeddingProvider, corpus: BundledCorpus) -> int:
    """Insert one bundled corpus once. Returns the number of passages added."""
    import numpy as np

    folder = corpus.folder
    if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": _LOCK}):
        return 0
    if await session.scalar(select(LegalCorpusVersion.id).where(
            LegalCorpusVersion.corpus_name == corpus.name, LegalCorpusVersion.release_identifier == corpus.release)):
        return 0
    vectors = np.load(folder / "vectors.npy", mmap_mode="r", allow_pickle=False)
    if vectors.shape[1] != provider.dimension:
        raise RuntimeError("The bundled legal vectors do not match the embedding model")
    corpus_id = stable_uuid(NAMESPACE, f"corpus:{corpus.prefix}{corpus.release}")
    await session.execute(insert(LegalCorpusVersion).values(
        id=corpus_id, corpus_name=corpus.name, release_identifier=corpus.release, source_uri=corpus.uri,
        source_checksum=hashlib.sha256((folder / "documents.jsonl.gz").read_bytes()).hexdigest(),
        legal_metadata={"license": corpus.license, "note": corpus.note, **corpus.search}))
    position = 0
    chunks: list[dict[str, Any]] = []
    for item in read_documents(folder):
        # AILA numbers statutes and judgments separately, so ids repeat.
        key = f"{corpus.prefix}{item['type']}:{item['id']}"
        document_id = stable_uuid(NAMESPACE, f"document:{key}")
        version_id = stable_uuid(NAMESPACE, f"version:{key}")
        await session.execute(insert(LegalDocument).values(
            id=document_id, corpus_version_id=corpus_id, title=item["title"], source_type=item["type"],
            citation=item["citation"], publisher=item["publisher"], source_uri=corpus.uri, jurisdiction="India",
            legal_metadata={"source_id": item["id"]}))
        await session.execute(insert(LegalDocumentVersion).values(
            id=version_id, legal_document_id=document_id, version_label=corpus.release, source_identifier=item["id"],
            effective_date=_decision_date(item["date"]), content_checksum=content_checksum("\n".join(item["passages"]))))
        for index, passage in enumerate(item["passages"]):
            chunks.append({"id": stable_uuid(NAMESPACE, f"chunk:{key}:{index}"),
                "legal_document_version_id": version_id, "chunk_index": index,
                "section_identifier": item.get("section"), "text": passage,
                "content_hash": content_checksum(passage),
                "source_provenance": [{"dataset": corpus.dataset, "document": item["id"], "passage": index + 1}],
                "embedding": vectors[position].astype("float32").tolist(), "embedding_provider": provider.provider,
                "embedding_model": provider.model, "embedding_dimension": provider.dimension})
            position += 1
            if len(chunks) == _BATCH:
                await session.execute(insert(LegalChunk), chunks)
                chunks = []
    if chunks:
        await session.execute(insert(LegalChunk), chunks)
    if position != len(vectors):
        raise RuntimeError("The bundled legal passages and vectors do not match")
    await session.commit()
    logger.info("Loaded %s passages of %s", position, corpus.name)
    return position


async def load_aila(session: AsyncSession, provider: EmbeddingProvider) -> int:
    return await load_corpus(session, provider, AILA)


async def load_bundled(session: AsyncSession, provider: EmbeddingProvider) -> int:
    return sum([await load_corpus(session, provider, corpus) for corpus in BUNDLED])
