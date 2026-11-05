"""Fix POI name spelling, correct wrong categories, and preserve types.

Revision ID: k1l2m3n4o5p6
Revises: j0k1l2m3n4o5
Create Date: 2026-11-03 18:05:00.000000

GIS team feedback issues addressed:
  #9  - Name spelling fixes (Bombay Shopping Centre, Karur Vysya Bank, etc.)
  #7  - Wrong category corrections (spas mapped to salon, CA/investment to finance)
  #8  - Unknown categories set to neutral 'other', never park or school
  Note: type column is preserved without updates as per design requirements.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "k1l2m3n4o5p6"
down_revision: str | Sequence[str] | None = "j0k1l2m3n4o5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # ------------------------------------------------------------------ #
    # 1. Name spelling corrections (issue #9)                             #
    # ------------------------------------------------------------------ #
    op.execute("""
        UPDATE points_of_interest
        SET name = 'Bombay Shopping Centre'
        WHERE name ILIKE '%Bombey Shopping%';
    """)

    op.execute("""
        UPDATE points_of_interest
        SET name = 'Karur Vysya Bank, Alkapuri'
        WHERE name ILIKE '%Karur Vysya%Vadodara%'
           OR name ILIKE '%Karur Vysya Bank - Vadodara%'
           OR name ILIKE '%Karur Vysya%Baroda%';
    """)

    op.execute("""
        UPDATE points_of_interest
        SET name = 'Maa Sharda Vidyalaya'
        WHERE name ILIKE '%Maa Sharda Vidhyalay%';
    """)

    # ------------------------------------------------------------------ #
    # 2. Specific Category / Subcategory corrections (issue #7)          #
    # Note: 'type' is not updated as per schema design requirements.     #
    # ------------------------------------------------------------------ #

    # Spas and beauty parlours incorrectly mapped to leisure/park → salon
    op.execute("""
        UPDATE points_of_interest
        SET category = 'Professional & B2B Services', subcategories = 'Spa'
        WHERE (name ILIKE '%spa%' OR name ILIKE '% thai %' OR name ILIKE '%thai spa%'
               OR name ILIKE '% massage%' OR name ILIKE '%wellness%')
          AND category NOT IN ('Healthcare & Medicine', 'Professional & B2B Services');
    """)

    # Investment advisors and CA offices shown as banks → finance
    op.execute("""
        UPDATE points_of_interest
        SET category = 'Professional & B2B Services', subcategories = 'Financial advisor'
        WHERE (name ILIKE '%investment%' OR name ILIKE '%asset management%'
               OR name ILIKE '%sharekhan%' OR name ILIKE '%return first%'
               OR name ILIKE '%finserv%gold%' OR name ILIKE '%gold loan%'
               OR name ILIKE '%& co%' OR name ILIKE '%& co.%'
               OR subcategories ILIKE '%chartered accountant%' OR subcategories ILIKE '%investment advisor%'
               OR subcategories ILIKE '%stock broker%')
          AND subcategories ILIKE '%bank%';
    """)

    # Any category that is NULL or empty → set to 'other' (issue #8)
    op.execute("""
        UPDATE points_of_interest
        SET category = 'other'
        WHERE category IS NULL OR TRIM(category) = '';
    """)


def downgrade() -> None:
    # Data changes are not reversible without a backup snapshot.
    pass
