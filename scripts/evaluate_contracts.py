"""Score contract search on the golden questions, through the app's own indexing and search.

    python scripts/evaluate_contracts.py --data path/to/data [--rerank] [--original-key] [--out result.json]

Needs a migrated database (DATABASE_URL). Everything it writes is removed again.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path
from statistics import mean

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings
from app.models.chunk import Chunk
from app.models.document import Document, DocumentStatus, DocumentVersion
from app.services.evaluation.golden_metrics import recall_at_k, reciprocal_rank
from app.services.indexing.embeddings import shared_embedding_provider
from app.services.indexing.service import IndexingService
from app.services.ingestion.parser import PDFProcessor
from app.services.ingestion.processing_models import ProcessedDocument, ProcessingMetadata
from app.services.reranking.service import LocalCrossEncoderReranker
from app.services.retrieval.models import RetrievalMode, RetrievalQuery, RetrievalScope
from app.services.retrieval.service import RetrievalService

CONTRACTS = {
    "Standard agreement": ("standard_agreement_v2", "icat-version1/PDFs/PDFs/Standard-agreement.pdf"),
    "PBK tender": ("pbk_ifmc_v1", "pbk_ifmc/1_PBK_IFMC_Tender_Document-1.pdf"),
    "MeitY cloud agreement": ("meity_cloud_msa_v1", "meity_cloud_msa/Guidelines for Master Service Agreement.pdf"),
}
CORRECTIONS = ROOT / "corpora/contract-evaluation/corrections.json"


async def main(args: argparse.Namespace) -> None:
    settings = get_settings()
    provider = shared_embedding_provider(settings)
    reranker = LocalCrossEncoderReranker(settings) if args.rerank else None
    service = RetrievalService(provider, reranker=reranker)
    corrections = {} if args.original_key else json.loads(CORRECTIONS.read_text(encoding="utf-8"))
    engine = create_async_engine(settings.database_url)
    tenant = uuid.uuid4()
    rows: list[dict[str, object]] = []
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        try:
            for contract, (questions, pdf) in CONTRACTS.items():
                version_id = await _index(session, settings, tenant, contract, args.data / "raw/contracts" / pdf)
                chunks = await session.scalar(select(func.count(Chunk.id)).where(Chunk.document_version_id == version_id))
                print(f"indexed {contract}: {chunks} clauses", flush=True)
                golden = json.loads((args.data / f"evaluation/golden/{questions}.json").read_text(encoding="utf-8"))
                for case in golden["cases"]:
                    if case.get("retrieval_applicable", True):
                        expected = corrections.get(case["id"], case["expected_evidence"])
                        rows.append(await _score(session, service, tenant, version_id, contract, case, expected, args.rerank))
        finally:
            await session.rollback()
            await session.execute(delete(Document).where(Document.tenant_id == tenant))
            await session.commit()
    await engine.dispose()
    for name in [*CONTRACTS, "All"]:
        group = [row for row in rows if name in ("All", row["contract"])]
        print(f"{name:22} questions={len(group):3} "
              + " ".join(f"{key}={mean(float(str(row[key])) for row in group):.3f}" for key in ("R@1", "R@3", "R@5", "R@10", "MRR"))
              + f" ms={mean(float(str(row['ms'])) for row in group):.0f}")
    if args.out:
        args.out.write_text(json.dumps(rows, indent=1), encoding="utf-8")


async def _index(session, settings, tenant: uuid.UUID, title: str, path: Path) -> uuid.UUID:  # type: ignore[no-untyped-def]
    document_id, version_id, data = uuid.uuid4(), uuid.uuid4(), path.read_bytes()
    session.add(Document(id=document_id, tenant_id=tenant, title=title, document_type="contract"))
    await session.flush()
    session.add(DocumentVersion(id=version_id, document_id=document_id, version_number=1, original_filename=path.name,
                                storage_key=f"evaluation/{version_id}", mime_type="application/pdf", file_size=len(data),
                                sha256_checksum=version_id.hex, status=DocumentStatus.PROCESSING))
    await session.commit()
    pages = PDFProcessor(settings).process(data)
    metadata = ProcessingMetadata(processing_version="v1", parser_version="evaluation", page_count=len(pages),
                                  extraction_methods=[], ocr_used=False)
    await IndexingService(settings).index_processed(session, tenant, ProcessedDocument(
        document_id=document_id, version_id=version_id, source_filename=path.name, mime_type="application/pdf",
        metadata=metadata, pages=pages))
    return version_id


async def _score(session, service, tenant, version_id, contract, case, expected, rerank) -> dict[str, object]:  # type: ignore[no-untyped-def]
    started = time.perf_counter()
    response = await service.search(session, RetrievalQuery(
        query=case["question"], scope=RetrievalScope(tenant_id=tenant, document_version_id=version_id),
        top_k=10, mode=RetrievalMode.HYBRID, rerank=rerank))
    elapsed = (time.perf_counter() - started) * 1000
    found = [{"text": item.metadata.text, "page_start": item.metadata.physical_page_start,
              "page_end": item.metadata.physical_page_end} for item in response.results]
    return {"contract": contract, "id": case["id"], "question": case["question"], "ms": round(elapsed, 1),
            "MRR": reciprocal_rank(found, expected),
            **{f"R@{k}": recall_at_k(found, expected, k) for k in (1, 3, 5, 10)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--rerank", action="store_true")
    parser.add_argument("--original-key", action="store_true")
    parser.add_argument("--out", type=Path)
    asyncio.run(main(parser.parse_args()), loop_factory=asyncio.SelectorEventLoop)
