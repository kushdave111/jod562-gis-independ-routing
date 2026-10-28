with open(
    "docker/routing/data/network.osm.xml", encoding="utf-8", errors="replace"
) as f:
    for idx, line in enumerate(f, 1):
        if 13920810 <= idx <= 13920830:
            print(f"{idx}: {line.rstrip()}")
        if idx > 13920835:
            break
