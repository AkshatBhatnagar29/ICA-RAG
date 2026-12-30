"""Private, short-lived workspaces for public demo deployments."""
from __future__ import annotations

import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models.auth import Role, Tenant, TenantMembership, User
from app.models.document import Document, DocumentVersion
from app.schemas.documents import DocumentUploadMetadata
from app.security.auth import hash_password
from app.services.contracts.service import ContractAnalysisService
from app.services.indexing.service import IndexingService
from app.services.ingestion.documents import upload_document
from app.services.ingestion.pipeline import DocumentProcessingPipeline
from app.services.ingestion.storage import ObjectStorage
from app.services.ingestion.validation import processed_storage_key

logger = logging.getLogger(__name__)

DEMO_PREFIX = "demo-"
SAMPLES_DIR = Path(__file__).resolve().parents[3] / "samples"
SAMPLES = (
    ("Hosted analytics agreement (sample)", "hosted-analytics-msa.pdf"),
    ("Acme and Beta services agreement, draft (sample)", "acme-beta-msa-2025-draft.pdf"),
    ("Acme and Beta services agreement, revised (sample)", "acme-beta-msa-2025-revised.pdf"),
)


class DemoLimitError(RuntimeError):
    """Raised when too many demo workspaces were opened recently."""


async def purge_expired_workspaces(session: AsyncSession, storage: ObjectStorage, settings: Settings) -> int:
    """Delete demo tenants past their lifetime, with their documents and files."""
    cutoff = datetime.now(UTC) - timedelta(hours=settings.demo_workspace_hours)
    tenant_ids = list((await session.execute(select(Tenant.id).where(
        Tenant.identifier.startswith(DEMO_PREFIX), Tenant.created_at < cutoff))).scalars())
    if not tenant_ids:
        return 0
    versions = (await session.execute(select(DocumentVersion.document_id, DocumentVersion.id,
        DocumentVersion.storage_key).join(Document, Document.id == DocumentVersion.document_id).where(
            Document.tenant_id.in_(tenant_ids)))).all()
    user_ids = list((await session.execute(select(TenantMembership.user_id).where(
        TenantMembership.tenant_id.in_(tenant_ids)))).scalars())
    # Versions, chunks, analyses and comparisons follow through ON DELETE CASCADE.
    await session.execute(delete(Document).where(Document.tenant_id.in_(tenant_ids)))
    await session.execute(delete(Tenant).where(Tenant.id.in_(tenant_ids)))
    await session.execute(delete(User).where(User.id.in_(user_ids), User.email.startswith(DEMO_PREFIX)))
    await session.commit()
    for document_id, version_id, key in versions:
        await storage.delete(key)
        await storage.delete(processed_storage_key(document_id, version_id))
    logger.info("demo_workspaces_purged count=%s", len(tenant_ids))
    return len(tenant_ids)


async def create_demo_workspace(session: AsyncSession, storage: ObjectStorage, settings: Settings,
                                analysis: ContractAnalysisService) -> tuple[uuid.UUID, uuid.UUID]:
    """Create an isolated tenant holding analyzed sample contracts.

    The guest is a REVIEWER: it can upload, analyze and ask, but it cannot reach
    administration or write to the legal corpora, which all tenants share.
    """
    await purge_expired_workspaces(session, storage, settings)
    recent = await session.scalar(select(func.count()).select_from(Tenant).where(
        Tenant.identifier.startswith(DEMO_PREFIX),
        Tenant.created_at > datetime.now(UTC) - timedelta(hours=1)))
    if (recent or 0) >= settings.demo_workspaces_per_hour:
        raise DemoLimitError("Too many demo workspaces were opened in the last hour. Try again later.")
    label = secrets.token_hex(4)
    tenant = Tenant(identifier=f"{DEMO_PREFIX}{label}", name="Demo workspace")
    # The password is random and never shown; the session cookie is the only way in.
    user = User(email=f"{DEMO_PREFIX}{label}@demo.invalid", password_hash=hash_password(secrets.token_urlsafe(32)))
    session.add_all([tenant, user])
    await session.flush()
    session.add(TenantMembership(tenant_id=tenant.id, user_id=user.id, role=Role.REVIEWER))
    await session.commit()
    tenant_id, user_id = tenant.id, user.id
    for title, filename in SAMPLES:
        try:
            uploaded = await upload_document(session, storage,
                DocumentUploadMetadata(title=title, document_type="contract", description=None), filename,
                "application/pdf", (SAMPLES_DIR / filename).read_bytes(), settings, tenant_id=tenant_id)
            processed = await DocumentProcessingPipeline(storage, settings).process(session, uploaded.version_id)
            await IndexingService(settings).index_processed(session, tenant_id, processed)
            await analysis.analyze(session, tenant_id, uploaded.version_id)
        except Exception:
            # A workspace without one sample is still usable for uploads.
            await session.rollback()
            logger.exception("demo_sample_failed filename=%s", filename)
    return tenant_id, user_id
