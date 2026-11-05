import urllib.request

url = "http://127.0.0.1:8000/v1/tiles/13/5761/3574.pbf"
req = urllib.request.Request(url)
with urllib.request.urlopen(req) as resp:
    data = resp.read()

print("Tile size at z=13:", len(data), "bytes")
for cat in [
    "Food & Dining",
    "Restaurant",
    "Retail & Shopping",
    "Healthcare & Medicine",
    "Accommodation & Travel",
]:
    print(f"Contains {cat}: {cat.encode() in data}")
