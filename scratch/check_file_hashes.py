import hashlib


def get_hash(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


print("Local hash:", get_hash(r"docker/routing/data/network.osm.xml"))
print(
    "Remote hash:",
    get_hash(
        r"\\gisserver\d\projects\easy-repo\jod562-gis-backend\docker\routing\data\network.osm.xml"
    ),
)
