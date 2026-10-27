osm_path = "docker/routing/data/network.osm.xml"

target_names = [
    "sama - savli road",
    "guru gobindsinhji marg",
    "ahmedabad - mumbai highway service road",
    "new chhani road",
    "new sama road",
]
found_ways = {}

with open(osm_path, encoding="utf-8") as f:
    current_way = []
    in_way = False
    for line in f:
        if "<way " in line:
            in_way = True
            current_way = [line]
        elif "</way>" in line and in_way:
            current_way.append(line)
            in_way = False
            # Check if matching
            full_text = "".join(current_way).lower()
            for name in target_names:
                if f'v="{name}"' in full_text and name not in found_ways:
                    found_ways[name] = current_way
                    print(f"\n================ Found: {name} ================")
                    for line_entry in current_way:
                        if "<tag " in line_entry:
                            print(" ", line_entry.strip())
            if len(found_ways) == len(target_names):
                break
        elif in_way:
            current_way.append(line)
