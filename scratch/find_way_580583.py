with open(
    "docker/routing/data/network.osm.xml", encoding="utf-8", errors="ignore"
) as f:
    in_way = False
    for line in f:
        if '<way id="580583"' in line:
            in_way = True
        if in_way:
            print(line, end="")
            if "</way>" in line:
                break
