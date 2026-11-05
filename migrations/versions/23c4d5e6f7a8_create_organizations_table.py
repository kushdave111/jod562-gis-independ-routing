"""create organizations table and link api_keys to organizations

Revision ID: 23c4d5e6f7a8
Revises: 12b3c4d5e6f7
Create Date: 2026-10-28 13:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "23c4d5e6f7a8"
down_revision: str | Sequence[str] | None = "12b3c4d5e6f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create organizations table
    op.create_table(
        "organizations",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("enterprise_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="active"
        ),
        sa.Column("schema_name", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["enterprise_id"], ["enterprises.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        op.f("ix_organizations_enterprise_id"),
        "organizations",
        ["enterprise_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_organizations_status"),
        "organizations",
        ["status"],
        unique=False,
    )

    # 2. Backfill organizations from existing api_keys
    op.execute("""
        INSERT INTO organizations (id, enterprise_id, name, status, schema_name, created_at, updated_at)
        SELECT DISTINCT org_id, enterprise_id, org_name, 'active', 'org_' || lower(org_id), now(), now()
        FROM api_keys
        ON CONFLICT (id) DO NOTHING;
    """)

    # 3. Add foreign key from api_keys.org_id to organizations.id
    op.create_foreign_key(
        "fk_api_keys_org_id_organizations",
        "api_keys",
        "organizations",
        ["org_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_api_keys_org_id_organizations", "api_keys", type_="foreignkey"
    )
    op.drop_index(op.f("ix_organizations_status"), table_name="organizations")
    op.drop_index(op.f("ix_organizations_enterprise_id"), table_name="organizations")
    op.drop_table("organizations")
