import httpx


def parse_mvt_strings_and_keys(data):
    # Search for string literals in the binary protobuf to see keys and values
    import re

    # Extract printable strings >= 3 chars
    strings = re.findall(b"[\x20-\x7e]{3,}", data)
    return [s.decode("latin1") for s in strings]


r = httpx.get("http://127.0.0.1:8000/v1/tiles/15/23041/14299.pbf", timeout=5.0)
print(f"Downloaded tile, size: {len(r.content)} bytes")

# Also check Martin directly
r_martin = httpx.get(
    "http://192.168.0.127:3001/points_of_interest/15/23041/14299", timeout=5.0
)
print(f"Downloaded Martin points_of_interest tile, size: {len(r_martin.content)} bytes")

r_bld = httpx.get(
    "http://192.168.0.127:3001/pois_buildings/15/23041/14299", timeout=5.0
)
print(f"Downloaded Martin pois_buildings tile, size: {len(r_bld.content)} bytes")

# Let's inspect which tile server the frontend is actually requesting!
# Look at the screenshot!
# The screenshot is: "JOD562 GIS Studio"
# Let's check what URL style.json is pointing to:
r_style = httpx.get(
    "http://127.0.0.1:8000/v1/tiles/style.json?style=light", timeout=5.0
)
style_data = r_style.json()
print("Style source jod562 tiles URL:", style_data["sources"]["jod562"]["tiles"])
