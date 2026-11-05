import httpx

# Let's write a minimal protobuf wire parser to inspect Martin's MVT tile
# An MVT tile is a protobuf message:
# Message Tile {
#    repeated Layer layers = 3;
# }
# Message Layer {
#    required uint32 version = 15;
#    required string name = 1;
#    repeated Feature features = 2;
#    repeated string keys = 3;
#    repeated Value values = 4;
#    optional uint32 extent = 5;
# }


def decode_varint(data, pos):
    res = 0
    shift = 0
    while True:
        b = data[pos]
        pos += 1
        res |= (b & 0x7F) << shift
        if not (b & 0x80):
            break
        shift += 7
    return res, pos


def parse_layer(data, pos, end_pos):
    layer_name = ""
    keys = []
    values = []
    features_count = 0
    sample_tags = []

    while pos < end_pos:
        tag_wire, pos = decode_varint(data, pos)
        field_num = tag_wire >> 3
        wire_type = tag_wire & 0x7
        if wire_type == 0:
            val, pos = decode_varint(data, pos)
        elif wire_type == 2:
            length, pos = decode_varint(data, pos)
            field_data = data[pos : pos + length]
            pos += length
            if field_num == 1:
                layer_name = field_data.decode("utf-8", errors="replace")
            elif field_num == 3:
                keys.append(field_data.decode("utf-8", errors="replace"))
            elif field_num == 4:
                # Value message (string_value = 1, float_value = 2, double_value = 3, int_value = 4, etc.)
                # field 1: string_value
                v_pos = 0
                while v_pos < len(field_data):
                    v_tw, v_pos = decode_varint(field_data, v_pos)
                    v_fn = v_tw >> 3
                    v_wt = v_tw & 0x7
                    if v_fn == 1 and v_wt == 2:
                        v_len, v_pos = decode_varint(field_data, v_pos)
                        values.append(
                            field_data[v_pos : v_pos + v_len].decode(
                                "utf-8", errors="replace"
                            )
                        )
                        break
                    elif v_wt == 0:
                        v_val, v_pos = decode_varint(field_data, v_pos)
                        values.append(v_val)
                        break
                    elif v_wt == 1:
                        v_pos += 8
                        values.append("double")
                        break
                    elif v_wt == 5:
                        v_pos += 4
                        values.append("float")
                        break
                    else:
                        break
            elif field_num == 2:
                features_count += 1
                if features_count <= 5:
                    # extract tags
                    f_pos = 0
                    while f_pos < len(field_data):
                        f_tw, f_pos = decode_varint(field_data, f_pos)
                        f_fn = f_tw >> 3
                        f_wt = f_tw & 0x7
                        if f_fn == 2 and f_wt == 2:  # tags is packed uint32
                            f_len, f_pos = decode_varint(field_data, f_pos)
                            tag_data = field_data[f_pos : f_pos + f_len]
                            f_pos += f_len
                            # read tag pairs
                            t_p = 0
                            tags = []
                            while t_p < len(tag_data):
                                k_idx, t_p = decode_varint(tag_data, t_p)
                                v_idx, t_p = decode_varint(tag_data, t_p)
                                tags.append((k_idx, v_idx))
                            sample_tags.append(tags)
                        elif f_wt == 0:
                            _, f_pos = decode_varint(field_data, f_pos)
                        elif f_wt == 2:
                            flen, f_pos = decode_varint(field_data, f_pos)
                            f_pos += flen
                        else:
                            break
        else:
            break

    print(f"\nLayer Name: '{layer_name}'")
    print(f"  Features Count: {features_count}")
    print(f"  Keys ({len(keys)}): {keys}")
    print(f"  Sample Values ({len(values)}): {values[:15]}")
    if sample_tags:
        print("  Sample Feature 1 props:")
        for k_idx, v_idx in sample_tags[0]:
            k = keys[k_idx] if k_idx < len(keys) else f"key_{k_idx}"
            v = values[v_idx] if v_idx < len(values) else f"val_{v_idx}"
            print(f"    {k}: {v}")


def inspect_mvt(tile_bytes):
    pos = 0
    while pos < len(tile_bytes):
        tag_wire, pos = decode_varint(tile_bytes, pos)
        field_num = tag_wire >> 3
        wire_type = tag_wire & 0x7
        if field_num == 3 and wire_type == 2:
            length, pos = decode_varint(tile_bytes, pos)
            parse_layer(tile_bytes, pos, pos + length)
            pos += length
        else:
            break


# Inspect Martin points_of_interest tile
r_m = httpx.get("http://192.168.0.127:3001/points_of_interest/15/23041/14299")
print("=== MARTIN points_of_interest TILE ===")
inspect_mvt(r_m.content)

# Inspect composite tile from localhost:8000
r_c = httpx.get("http://127.0.0.1:8000/v1/tiles/15/23041/14299.pbf")
print("\n=== COMPOSITE TILE /v1/tiles/15/23041/14299.pbf ===")
inspect_mvt(r_c.content)
