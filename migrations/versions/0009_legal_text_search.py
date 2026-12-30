"""index legal passages for keyword search

Revision ID: 0009_legal_text_search
Revises: 0008_auth_index_alignment
"""
from alembic import op

revision = "0009_legal_text_search"
down_revision = "0008_auth_index_alignment"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Stored, because ranking would otherwise parse every matching passage again.
    op.execute("ALTER TABLE legal_chunks ADD COLUMN search_vector tsvector "
               "GENERATED ALWAYS AS (to_tsvector('english', text)) STORED")
    op.create_index("ix_legal_chunks_search_vector", "legal_chunks", ["search_vector"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_legal_chunks_search_vector", table_name="legal_chunks")
    op.drop_column("legal_chunks", "search_vector")
