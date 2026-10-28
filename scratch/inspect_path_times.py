import json
import urllib.request

origin = {"lat": 22.3255, "lon": 73.1706}
turn_new_sama = {"lat": 22.3395, "lon": 73.1856}
sama_savli_mcdonalds = {"lat": 22.3486, "lon": 73.1985}
dumad = {"lat": 22.37431, "lon": 73.18932}

# Test 1: From Fatehgunj to Dumad via Sama-Savli
payload_sama = {
    "locations": [{"lat": 22.3290, "lon": 73.1840}, sama_savli_mcdonalds, dumad],
    "costing": "auto",
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload_sama).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    data = json.loads(resp.read().decode())
    trip = data["trip"]
    print("=== SAMA-SAVLI PATH ===")
    print(f"Total: {trip['summary']['length']:.3f} km, {trip['summary']['time']} sec")
    for m in trip["legs"][0]["maneuvers"] + trip["legs"][1]["maneuvers"]:
        print(
            f"  {m['instruction']} | {m['length']:.2f} km | {m['time']}s | {m.get('street_names', [])}"
        )

# Test 2: From Fatehgunj to Dumad via Chhani
payload_chhani = {
    "locations": [{"lat": 22.3290, "lon": 73.1840}, dumad],
    "costing": "auto",
}
req = urllib.request.Request(
    "http://192.168.0.127:8012/route",
    data=json.dumps(payload_chhani).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(req) as resp:
    data = json.loads(resp.read().decode())
    trip = data["trip"]
    print("\n=== CHHANI PATH ===")
    print(f"Total: {trip['summary']['length']:.3f} km, {trip['summary']['time']} sec")
    for m in trip["legs"][0]["maneuvers"]:
        print(
            f"  {m['instruction']} | {m['length']:.2f} km | {m['time']}s | {m.get('street_names', [])}"
        )
