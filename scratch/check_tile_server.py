import math

import httpx


# lng: 73.14124, lat: 22.31264, z: 15
def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)


z = 15
x, y = deg2num(22.31264, 73.14124, z)
print(f"Tile coordinates at z={z}: x={x}, y={y}")

# Let's test Martin and localhost backend
urls = [
    f"http://192.168.0.127:3001/points_of_interest/{z}/{x}/{y}",
    f"http://192.168.0.127:3001/pois_buildings/{z}/{x}/{y}",
    f"http://127.0.0.1:8000/v1/tiles/{z}/{x}/{y}.pbf",
]

for url in urls:
    try:
        r = httpx.get(url, timeout=5.0)
        print(f"URL: {url} -> Status: {r.status_code}, Length: {len(r.content)} bytes")
    except Exception as e:
        print(f"URL: {url} -> Error: {e}")
