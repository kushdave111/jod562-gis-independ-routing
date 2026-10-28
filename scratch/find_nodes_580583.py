with open(
    "docker/routing/data/network.osm.xml", encoding="utf-8", errors="ignore"
) as f:
    for line in f:
        if '<node id="5150620"' in line or '<node id="5150530"' in line:
            print(line, end="")
