import json
import urllib.request

payload = {
    "locations": [
        {"lat": 22.362885, "lon": 73.194603},
        {"lat": 23.03667, "lon": 72.61026},
    ],
    "costing": "auto",
}

req = urllib.request.Request(
    "http://192.168.0.127:8002/route",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    res = json.loads(resp.read().decode())
    shape = res["trip"]["legs"][0]["shape"]


def decode_polyline6(encoded):
    coords = []
    index = lat = lng = 0
    while index < len(encoded):
        for ptr in [0, 1]:
            result = shift = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if ptr == 0:
                lat += delta
            else:
                lng += delta
        coords.append((lat / 1e6, lng / 1e6))
    return coords


pts = decode_polyline6(shape)
print("Total points on 8002 expressway route:", len(pts))
for idx in [5, 20, 50, 100, 200, 300]:
    if idx < len(pts):
        print(f"Point {idx}: lat={pts[idx][0]}, lon={pts[idx][1]}")
