import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        res = await session.execute(
            text("""
            SELECT nmsp_parent.nspname AS parent_schema,
                   parent.relname      AS parent,
                   nmsp_child.nspname  AS child_schema,
                   child.relname       AS child
            FROM pg_inherits
            JOIN pg_class parent            ON pg_inherits.inhparent = parent.oid
            JOIN pg_class child             ON pg_inherits.inhrelid   = child.oid
            JOIN pg_namespace nmsp_parent   ON nmsp_parent.oid  = parent.relnamespace
            JOIN pg_namespace nmsp_child    ON nmsp_child.oid   = child.relnamespace
            WHERE parent.relname = 'points_of_interest';
        """)
        )
        rows = res.fetchall()
        print("Partitions of points_of_interest:", rows)


asyncio.run(check())
