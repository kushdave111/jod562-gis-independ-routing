import xml.parsers.expat

p = xml.parsers.expat.ParserCreate()

with open("docker/routing/data/network.osm.xml", "rb") as f:
    chunk_size = 1024 * 1024
    line_count = 0
    while True:
        chunk = f.read(chunk_size)
        if not chunk:
            break
        try:
            p.Parse(chunk, False)
        except Exception as e:
            print("Parser error:", e)
            print("Line:", p.ErrorLineNumber, "Column:", p.ErrorColumnNumber)
            break
print("Finished expat test.")
