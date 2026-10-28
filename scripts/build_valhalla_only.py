import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from scripts.build_routing_graphs import build_valhalla_tiles, ROUTING_DATA_DIR

pbf_path = ROUTING_DATA_DIR / "network.osm.pbf"
xml_path = ROUTING_DATA_DIR / "network.osm.xml"

print(f"Building Valhalla tiles from {pbf_path} (size: {pbf_path.stat().st_size} bytes)...")
build_valhalla_tiles(xml_path, osm_pbf_path=pbf_path, clean_stale=False)
print("Valhalla tiles compilation completed successfully!")

