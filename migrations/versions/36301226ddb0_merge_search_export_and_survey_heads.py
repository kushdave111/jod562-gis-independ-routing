"""merge search export and survey heads

Revision ID: 36301226ddb0
Revises: 7c1e5a9b3d20, l2m3n4o5p6q7
Create Date: 2026-11-18 11:49:48.913557

"""

from collections.abc import Sequence

# revision identifiers, used by Alembic.
revision: str = "36301226ddb0"
down_revision: str | Sequence[str] | None = ("7c1e5a9b3d20", "l2m3n4o5p6q7")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
