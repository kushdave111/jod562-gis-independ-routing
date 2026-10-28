import os

local_xml = r"c:\Users\Jay\Documents\GitHub\jod562-gis-backend\docker\routing\data\network.osm.xml"
remote_osm = r"\\gisserver\d\projects\easy-repo\maps-backend\geo-service\valhalla\valhalla_input.osm"


def count_ways_with_name(filepath, name):
    count = 0
    with open(filepath, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if name in line:
                count += 1
    return count


print("Checking local network.osm.xml:")
if os.path.exists(local_xml):
    print(
        "  'Vadodara - Ahmedabad Expressway':",
        count_ways_with_name(local_xml, "Vadodara - Ahmedabad Expressway"),
    )
    print("  'Dumad':", count_ways_with_name(local_xml, "Dumad"))
    print("  'NE 1':", count_ways_with_name(local_xml, "NE 1"))
else:
    print("  Local file not found!")

print("\nChecking maps-backend valhalla_input.osm:")
if os.path.exists(remote_osm):
    print(
        "  'Vadodara - Ahmedabad Expressway':",
        count_ways_with_name(remote_osm, "Vadodara - Ahmedabad Expressway"),
    )
    print("  'Dumad':", count_ways_with_name(remote_osm, "Dumad"))
    print("  'NE 1':", count_ways_with_name(remote_osm, "NE 1"))
else:
    print("  Remote file not found!")
