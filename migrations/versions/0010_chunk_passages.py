"""store passage vectors for contract search

Revision ID: 0010_chunk_passages
Revises: 0009_legal_text_search
"""
import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import UUID

revision = "0010_chunk_passages"
down_revision = "0009_legal_text_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Clauses indexed before this release have no passages; search falls back to
    # their clause vector until the document is indexed again.
    op.create_table(
        "chunk_passages",
        sa.Column("chunk_id", UUID(as_uuid=True), sa.ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("passage_index", sa.Integer(), primary_key=True),
        sa.Column("embedding", Vector(384), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("chunk_passages")
