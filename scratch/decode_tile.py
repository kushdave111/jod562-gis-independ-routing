import httpx

try:
    import mapbox_vector_tile
except ImportError:
    mapbox_vector_tile = None

print("mapbox_vector_tile available:", mapbox_vector_tile is not None)

url = "http://127.0.0.1:8000/v1/tiles/15/23041/14299.pbf"
r = httpx.get(url, timeout=5.0)
tile_bytes = r.content

if mapbox_vector_tile:
    decoded = mapbox_vector_tile.decode(tile_bytes)
    print("Layers in composite tile:", list(decoded.keys()))
    for layer_name in decoded:
        features = decoded[layer_name]["features"]
        print(f"Layer '{layer_name}': {len(features)} features")
        # print first 3 features properties
        for f in features[:3]:
            print(f"  props: {f['properties']}")
else:
    print(
        "Cannot decode without mapbox_vector_tile, checking via python package or raw parse"
    )
