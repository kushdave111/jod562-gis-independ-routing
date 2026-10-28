osm_path = "docker/routing/data/network.osm.xml"
print("Scanning OSM XML for way tags...")

target_ways = ["10641505", "10040358", "10049333", "10050863", "10050951", "10636026"]
found = {}

with open(osm_path, encoding="utf-8") as f:
    for line in f:
        if "<way id=" in line:
            for w in target_ways:
                if f'id="{w}"' in line:
                    found[w] = [line.strip()]
                    break
        elif "</way>" in line:
            for w in target_ways:
                if w in found and found[w][-1] != "</way>":
                    found[w].append(line.strip())
        else:
            for w in target_ways:
                if w in found and found[w][-1] != "</way>":
                    found[w].append(line.strip())

for w, lines in found.items():
    print(f"\n--- Way {w} ---")
    for line_entry in lines:
        print(" ", line_entry)
