"""functional lower() indexes on concepts

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-03 20:45:51.600334

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Case-insensitive lookups (resolver / search). Hand-written: SQLite cannot reflect expression
# indexes, so autogenerate does not emit them.
INDEXES = [
    ("ix_concepts_lower_source_term", "source_term"),
    ("ix_concepts_lower_code", "code"),
    ("ix_concepts_lower_tm2_code", "tm2_code"),
    ("ix_concepts_lower_display", "display"),
]


def upgrade() -> None:
    """Upgrade schema."""
    for name, col in INDEXES:
        op.create_index(name, "concepts", [sa.text(f"lower({col})")])


def downgrade() -> None:
    """Downgrade schema."""
    for name, _col in INDEXES:
        op.drop_index(name, table_name="concepts")
