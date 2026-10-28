with open("docker/routing/data/network.osm.xml", "rb") as f:
    for idx, line in enumerate(f, 1):
        if 13920818 <= idx <= 13920822:
            print(f"{idx}: {repr(line)}")
        if idx > 13920825:
            break
