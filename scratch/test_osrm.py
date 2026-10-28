import json
import urllib.request

origin = (72.5714, 23.0225)  # lon, lat for OSRM
dest = (73.168173, 22.317076)

url = f"http://192.168.0.127:5005/route/v1/driving/{origin[0]},{origin[1]};{dest[0]},{dest[1]}?overview=full&alternatives=true&steps=true"
try:
    with urllib.request.urlopen(url) as resp:
        res = json.loads(resp.read().decode())
        r = res["routes"][0]
        print(
            "OSRM route length:",
            r["distance"] / 1000,
            "km, duration:",
            r["duration"] / 60,
            "min",
        )
except Exception as e:
    print("OSRM error:", e)
