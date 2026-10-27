with open(
    "docker/routing/data/network.osm.xml", encoding="utf-8", errors="replace"
) as f:
    for idx, line in enumerate(f, 1):
        if 13920815 <= idx <= 13920825:
            print(f"Line {idx}: {repr(line)}")
        if idx > 13920830:
            break
print("Done checking.")
