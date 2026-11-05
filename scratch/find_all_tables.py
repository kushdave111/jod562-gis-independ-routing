import asyncio
import sys

sys.path.insert(0, "src")
from sqlalchemy import text

from jod562_gis_backend.db.session import AsyncSessionLocal


async def check():
    async with AsyncSessionLocal() as session:
        # Find all tables with text columns in public schema
        res = await session.execute(
            text("""
            SELECT table_name, column_name
            FROM information_schema.columns
            WHERE table_schema = 'public'
              AND data_type IN ('text', 'character varying')
        """)
        )
        cols_by_table = {}
        for t, c in res.fetchall():
            cols_by_table.setdefault(t, []).append(c)

        print(f"Searching across {len(cols_by_table)} tables in public schema...")
        for tbl, cols in cols_by_table.items():
            if tbl.startswith("pg_"):
                continue
            where_clauses = [f'"{c}" ILIKE :n' for c in cols]
            q = f'SELECT count(*) FROM "{tbl}" WHERE ' + " OR ".join(where_clauses)
            try:
                r = await session.execute(text(q), {"n": "%Krishna Court Flat%"})
                cnt = r.scalar()
                if cnt > 0:
                    print(f"FOUND in table '{tbl}': {cnt} rows")
            except Exception:
                pass


asyncio.run(check())
