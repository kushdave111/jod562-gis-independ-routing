import urllib.request
import json

data = json.dumps({
    'origin': {'lng': 73.16816, 'lat': 22.31718},
    'destination': {'lng': 72.57817, 'lat': 23.01695},
    'profile': 'car',
    'alternatives': True,
    'max_alternatives': 2
}).encode()

req = urllib.request.Request(
    'http://127.0.0.1:8000/v1/route/directions',
    data=data,
    headers={'Content-Type': 'application/json', 'X-API-Key': 'jod_test_key_1'}
)
res = urllib.request.urlopen(req)
obj = json.loads(res.read().decode())['data']
print("Primary Summary:", obj.get("summary"))
print("Total dist:", obj.get("total_distance_meters"), "m")

leg = obj['legs'][0]
for idx, s in enumerate(leg['steps']):
    if s['distance_meters'] > 500:
        print(f"  {idx+1}. {s['instruction']} ({round(s['distance_meters'])}m) [road: {s.get('name', '')}]")

print("\n--- Alternatives ---")
for i, a in enumerate(obj.get("alternatives", [])):
    print(f"Alt {i+1}: {a['summary']} ({round(a['total_distance_meters']/1000, 1)} km)")
