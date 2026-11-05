import math
import urllib.request


def deg2num(lat_deg, lon_deg, zoom):
    lat_rad = math.radians(lat_deg)
    n = 2.0**zoom
    xtile = int((lon_deg + 180.0) / 360.0 * n)
    ytile = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return (xtile, ytile)


for z in [6, 7, 8]:
    x, y = deg2num(22.3129, 73.1862, z)
    url = f"http://127.0.0.1:8000/v1/tiles/{z}/{x}/{y}.pbf"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req) as resp:
        data = resp.read()
    print(f"Zoom {z} ({x},{y}): size {len(data)} bytes")
    for city in ["Vadodara", "Ahmedabad", "Surat", "Anand", "Bharuch"]:
        print(f"  Contains {city}: {city.encode() in data}")

    # Check waterbody names
    for wb in ["Watrak", "Meshwa", "Ukai", "Pariag", "Wadhwana"]:
        print(f"  Contains waterbody {wb}: {wb.encode() in data}")
