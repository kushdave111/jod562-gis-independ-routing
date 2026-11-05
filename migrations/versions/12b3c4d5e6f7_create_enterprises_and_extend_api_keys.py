"""create enterprises table and extend api_keys with sync replica fields

Revision ID: 12b3c4d5e6f7
Revises: 01a2b3c4d5e6
Create Date: 2026-10-28 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "12b3c4d5e6f7"
down_revision: str | Sequence[str] | None = "01a2b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Create enterprises table
    op.create_table(
        "enterprises",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="active"
        ),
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
    )
    op.create_index(
        op.f("ix_enterprises_status"), "enterprises", ["status"], unique=False
    )

    # 2. Add enterprise_id column to api_keys (temporarily nullable for backfill)
    op.add_column(
        "api_keys", sa.Column("enterprise_id", sa.String(length=64), nullable=True)
    )

    # 3. Backfill enterprises and api_keys.enterprise_id from existing records
    op.execute("""
        INSERT INTO enterprises (id, name, status, created_at, updated_at)
        SELECT DISTINCT org_id, org_name, 'active', now(), now()
        FROM api_keys
        ON CONFLICT (id) DO NOTHING;
    """)
    op.execute("""
        UPDATE api_keys
        SET enterprise_id = org_id
        WHERE enterprise_id IS NULL;
    """)

    # 4. Enforce NOT NULL and add foreign key constraint
    op.alter_column("api_keys", "enterprise_id", nullable=False)
    op.create_index(
        op.f("ix_api_keys_enterprise_id"), "api_keys", ["enterprise_id"], unique=False
    )
    op.create_foreign_key(
        "fk_api_keys_enterprise_id_enterprises",
        "api_keys",
        "enterprises",
        ["enterprise_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # 5. Add new replica metadata columns to api_keys
    op.add_column(
        "api_keys", sa.Column("app_key_id", sa.String(length=64), nullable=True)
    )
    op.add_column(
        "api_keys",
        sa.Column(
            "key_type",
            sa.String(length=32),
            nullable=False,
            server_default="publishable",
        ),
    )
    op.add_column(
        "api_keys",
        sa.Column(
            "environment", sa.String(length=32), nullable=False, server_default="live"
        ),
    )
    op.add_column(
        "api_keys",
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="active"
        ),
    )
    op.add_column(
        "api_keys",
        sa.Column("scopes", JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "api_keys",
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "api_keys",
        sa.Column("allowed_web_origins", JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "api_keys",
        sa.Column("allowed_android_apps", JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "api_keys",
        sa.Column(
            "allowed_ios_bundle_ids", JSONB(), nullable=False, server_default="[]"
        ),
    )

    op.create_index(
        op.f("ix_api_keys_app_key_id"), "api_keys", ["app_key_id"], unique=False
    )
    op.create_index(op.f("ix_api_keys_status"), "api_keys", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_api_keys_status"), table_name="api_keys")
    op.drop_index(op.f("ix_api_keys_app_key_id"), table_name="api_keys")
    op.drop_column("api_keys", "allowed_ios_bundle_ids")
    op.drop_column("api_keys", "allowed_android_apps")
    op.drop_column("api_keys", "allowed_web_origins")
    op.drop_column("api_keys", "expires_at")
    op.drop_column("api_keys", "scopes")
    op.drop_column("api_keys", "status")
    op.drop_column("api_keys", "environment")
    op.drop_column("api_keys", "key_type")
    op.drop_column("api_keys", "app_key_id")

    op.drop_constraint(
        "fk_api_keys_enterprise_id_enterprises", "api_keys", type_="foreignkey"
    )
    op.drop_index(op.f("ix_api_keys_enterprise_id"), table_name="api_keys")
    op.drop_column("api_keys", "enterprise_id")

    op.drop_index(op.f("ix_enterprises_status"), table_name="enterprises")
    op.drop_table("enterprises")
