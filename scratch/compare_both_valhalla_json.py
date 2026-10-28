import json

jod_path = r"C:\Users\Jay\Documents\GitHub\valhalla\jod562\custom_files\valhalla.json"
maps_path = (
    r"C:\Users\Jay\Documents\GitHub\valhalla\maps-backend\custom_files\valhalla.json"
)

with open(jod_path, encoding="utf-8") as f:
    jod = json.load(f)

with open(maps_path, encoding="utf-8") as f:
    maps = json.load(f)

print("=" * 60)
print("1. TOP-LEVEL KEYS COMPARISON")
print("=" * 60)
jod_keys = set(jod.keys())
maps_keys = set(maps.keys())
print("Keys only in jod562:", jod_keys - maps_keys)
print("Keys only in maps-backend:", maps_keys - jod_keys)
print("Shared keys:", sorted(jod_keys & maps_keys))

print("\n" + "=" * 60)
print("2. COSTING_OPTIONS COMPARISON")
print("=" * 60)
jod_costing = jod.get("costing_options", {})
maps_costing = maps.get("costing_options", {})
print("jod562 costing profiles:", list(jod_costing.keys()))
print("maps-backend costing profiles:", list(maps_costing.keys()))

for profile in ["auto", "motorcycle", "bicycle", "pedestrian"]:
    print(f"\n--- Profile: {profile} ---")
    j_prof = {
        k: v for k, v in jod_costing.get(profile, {}).items() if not k.startswith("_")
    }
    m_prof = {
        k: v for k, v in maps_costing.get(profile, {}).items() if not k.startswith("_")
    }

    all_p_keys = sorted(set(list(j_prof.keys()) + list(m_prof.keys())))
    if not all_p_keys:
        print("  (Empty in both or not configured)")
    for k in all_p_keys:
        jv = j_prof.get(k)
        mv = m_prof.get(k)
        if jv != mv:
            print(f"  {k:25s}: jod562={jv!r:20s} | maps-backend={mv!r}")

print("\n" + "=" * 60)
print("3. MJOLNIR (DATA & GRAPH PROCESSING) COMPARISON")
print("=" * 60)
j_mj = jod.get("mjolnir", {})
m_mj = maps.get("mjolnir", {})
for k in sorted(set(list(j_mj.keys()) + list(m_mj.keys()))):
    jv = j_mj.get(k)
    mv = m_mj.get(k)
    if jv != mv:
        print(f"  {k:25s}: jod562={jv!r} | maps-backend={mv!r}")

print("\n" + "=" * 60)
print("4. LOKI & THOR COMPARISON")
print("=" * 60)
for sec in ["loki", "thor", "service_limits"]:
    print(f"\n--- Section: {sec} ---")
    j_sec = jod.get(sec, {})
    m_sec = maps.get(sec, {})
    for k in sorted(set(list(j_sec.keys()) + list(m_sec.keys()))):
        jv = j_sec.get(k)
        mv = m_sec.get(k)
        if jv != mv:
            print(f"  {k:25s}: jod562={jv!r} | maps-backend={mv!r}")
