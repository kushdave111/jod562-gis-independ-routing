from pathlib import Path

p = Path("src/jod562_gis_backend/services/map_tiles.py")
content = p.read_text(encoding="utf-8")

old = """        # 2. Fall back to PostgreSQL
        if raw is None:
            repo = MapStyleRepository(self.db)
            record = await repo.get_by_id(normalized_style_id)
            if record is None:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Map style '{normalized_style_id}' not found. "
                        "Available styles: light, dark, satellite-hybrid, satellite, topo"
                    ),
                )
            raw = record.style_json"""

new = """        # 2. Fall back to PostgreSQL, then default files on disk
        if raw is None:
            repo = MapStyleRepository(self.db)
            record = await repo.get_by_id(normalized_style_id)
            if record is not None:
                raw = record.style_json
            else:
                disk_file = _DEFAULT_STYLES_DIR / f"{normalized_style_id}.json"
                if disk_file.is_file():
                    try:
                        raw = json.loads(disk_file.read_text(encoding="utf-8"))
                    except Exception:
                        raw = None
            if raw is None:
                raise HTTPException(
                    status_code=404,
                    detail=(
                        f"Map style '{normalized_style_id}' not found. "
                        "Available styles: light, dark, satellite-hybrid, satellite, topo"
                    ),
                )"""

assert old in content, "old snippet not found in map_tiles.py!"
content = content.replace(old, new, 1)
p.write_text(content, encoding="utf-8")
print("Successfully patched map_tiles.py!")
