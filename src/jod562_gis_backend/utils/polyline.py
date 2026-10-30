"""High-precision Polyline6 encoder and decoder for GeoJSON coordinates."""


def decode_polyline6(encoded: str) -> list[list[float]]:
    """Decode an encoded Polyline6 string into a list of [longitude, latitude] pairs.

    Standard Polyline6 uses a factor of 1e6 (0.000001 precision).
    Coordinates are returned in GeoJSON order: [lon, lat].
    """
    coords: list[list[float]] = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)

    while index < length:
        # Decode latitude
        shift = 0
        result = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        delta_lat = ~(result >> 1) if (result & 1) else (result >> 1)
        lat += delta_lat

        # Decode longitude
        shift = 0
        result = 0
        while True:
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                break
        delta_lng = ~(result >> 1) if (result & 1) else (result >> 1)
        lng += delta_lng

        coords.append([round(lng * 1e-6, 6), round(lat * 1e-6, 6)])

    return coords


def encode_polyline6(coordinates: list[list[float]]) -> str:
    """Encode a list of [longitude, latitude] coordinates into a Polyline6 string."""
    encoded_parts: list[str] = []
    prev_lat = 0
    prev_lng = 0

    for coord in coordinates:
        lon, lat = coord[0], coord[1]
        lat_int = round(lat * 1e6)
        lng_int = round(lon * 1e6)

        delta_lat = lat_int - prev_lat
        delta_lng = lng_int - prev_lng

        prev_lat = lat_int
        prev_lng = lng_int

        for delta in (delta_lat, delta_lng):
            num = ~(delta << 1) if delta < 0 else (delta << 1)
            while num >= 0x20:
                encoded_parts.append(chr((0x20 | (num & 0x1F)) + 63))
                num >>= 5
            encoded_parts.append(chr(num + 63))

    return "".join(encoded_parts)


__all__ = ["decode_polyline6", "encode_polyline6"]

