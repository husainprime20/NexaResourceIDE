import pefile
import struct

def debug_tree(file_path):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    sections = []
    for s in pe.sections:
        sections.append({
            'name': s.Name.decode('latin-1', errors='ignore').rstrip('\x00'),
            'va': s.VirtualAddress,
            'raw': s.PointerToRawData,
            'raw_size': s.SizeOfRawData,
            'virt_size': s.Misc_VirtualSize,
            'chars': s.Characteristics
        })

    def rva_to_raw(rva):
        for sec in sections:
            if sec['va'] <= rva < sec['va'] + sec['virt_size']:
                return sec['raw'] + (rva - sec['va'])
        return -1

    # Pool 1
    tree_raw = 0xf2d990
    names_raw = 0xf2bee0
    data_raw = 0xe46060
    data_rva = 0xe47460
    version = 3
    stride = 22

    print(f"=== Pool 1 Debug ===")
    print(f"Tree at raw {hex(tree_raw)}")
    print(f"Names at raw {hex(names_raw)}")
    print(f"Data at raw {hex(data_raw)} (RVA {hex(data_rva)})")
    print(f"Stride: {stride}")

    # Check root node
    if tree_raw + stride <= len(data):
        flags = struct.unpack(">H", data[tree_raw+4:tree_raw+6])[0]
        count = struct.unpack(">I", data[tree_raw+6:tree_raw+10])[0]
        first = struct.unpack(">I", data[tree_raw+10:tree_raw+14])[0]
        print(f"Root: flags={flags}, count={count}, first={first}")

        # Check child nodes
        for i in range(min(count, 20)):
            child_off = tree_raw + (first + i) * stride
            if child_off + stride <= len(data):
                name_off = struct.unpack(">I", data[child_off:child_off+4])[0]
                c_flags = struct.unpack(">H", data[child_off+4:child_off+6])[0]
                c_count = struct.unpack(">I", data[child_off+6:child_off+10])[0]
                c_first = struct.unpack(">I", data[child_off+10:child_off+14])[0]
                c_value = struct.unpack(">I", data[child_off+14:child_off+18])[0]

                # Read name
                name = ""
                name_abs = names_raw + name_off
                if name_abs + 6 < len(data):
                    name_len = struct.unpack(">H", data[name_abs:name_abs+2])[0]
                    if name_len > 0 and name_len < 256 and name_abs + 6 + name_len * 2 <= len(data):
                        try:
                            name = data[name_abs+6:name_abs+6+name_len*2].decode('utf-16be')
                        except:
                            name = f"<decode_error>"

                print(f"  Child {i}: name_off={hex(name_off)} flags={c_flags} count={c_count} first={c_first} value={hex(c_value)} name='{name}'")

                # Check data
                if c_flags in (0, 1):
                    data_rva_calc = data_rva + c_value
                    data_raw_calc = rva_to_raw(data_rva_calc)
                    if data_raw_calc >= 0 and data_raw_calc + 4 < len(data):
                        size = struct.unpack(">I", data[data_raw_calc:data_raw_calc+4])[0]
                        print(f"    -> Data at raw {hex(data_raw_calc)} (RVA {hex(data_rva_calc)}), size={size}")

    # Pool 2
    tree_raw = 0x107c900
    names_raw = 0x107c6e0
    data_raw = 0xf2e6f0
    data_rva = 0xf2faf0

    print(f"\n=== Pool 2 Debug ===")
    print(f"Tree at raw {hex(tree_raw)}")
    print(f"Names at raw {hex(names_raw)}")
    print(f"Data at raw {hex(data_raw)} (RVA {hex(data_rva)})")

    if tree_raw + stride <= len(data):
        flags = struct.unpack(">H", data[tree_raw+4:tree_raw+6])[0]
        count = struct.unpack(">I", data[tree_raw+6:tree_raw+10])[0]
        first = struct.unpack(">I", data[tree_raw+10:tree_raw+14])[0]
        print(f"Root: flags={flags}, count={count}, first={first}")

        for i in range(min(count, 20)):
            child_off = tree_raw + (first + i) * stride
            if child_off + stride <= len(data):
                name_off = struct.unpack(">I", data[child_off:child_off+4])[0]
                c_flags = struct.unpack(">H", data[child_off+4:child_off+6])[0]
                c_count = struct.unpack(">I", data[child_off+6:child_off+10])[0]
                c_first = struct.unpack(">I", data[child_off+10:child_off+14])[0]
                c_value = struct.unpack(">I", data[child_off+14:child_off+18])[0]

                name = ""
                name_abs = names_raw + name_off
                if name_abs + 6 < len(data):
                    name_len = struct.unpack(">H", data[name_abs:name_abs+2])[0]
                    if name_len > 0 and name_len < 256 and name_abs + 6 + name_len * 2 <= len(data):
                        try:
                            name = data[name_abs+6:name_abs+6+name_len*2].decode('utf-16be')
                        except:
                            name = f"<decode_error>"

                print(f"  Child {i}: name_off={hex(name_off)} flags={c_flags} count={c_count} first={c_first} value={hex(c_value)} name='{name}'")

                if c_flags in (0, 1):
                    data_rva_calc = data_rva + c_value
                    data_raw_calc = rva_to_raw(data_rva_calc)
                    if data_raw_calc >= 0 and data_raw_calc + 4 < len(data):
                        size = struct.unpack(">I", data[data_raw_calc:data_raw_calc+4])[0]
                        print(f"    -> Data at raw {hex(data_raw_calc)} (RVA {hex(data_rva_calc)}), size={size}")

    # Pool 3
    tree_raw = 0x120a370
    names_raw = 0x1204040
    data_raw = 0x107ca90
    data_rva = 0x107de90

    print(f"\n=== Pool 3 Debug ===")
    print(f"Tree at raw {hex(tree_raw)}")
    print(f"Names at raw {hex(names_raw)}")
    print(f"Data at raw {hex(data_raw)} (RVA {hex(data_rva)})")

    if tree_raw + stride <= len(data):
        flags = struct.unpack(">H", data[tree_raw+4:tree_raw+6])[0]
        count = struct.unpack(">I", data[tree_raw+6:tree_raw+10])[0]
        first = struct.unpack(">I", data[tree_raw+10:tree_raw+14])[0]
        print(f"Root: flags={flags}, count={count}, first={first}")

        for i in range(min(count, 20)):
            child_off = tree_raw + (first + i) * stride
            if child_off + stride <= len(data):
                name_off = struct.unpack(">I", data[child_off:child_off+4])[0]
                c_flags = struct.unpack(">H", data[child_off+4:child_off+6])[0]
                c_count = struct.unpack(">I", data[child_off+6:child_off+10])[0]
                c_first = struct.unpack(">I", data[child_off+10:child_off+14])[0]
                c_value = struct.unpack(">I", data[child_off+14:child_off+18])[0]

                name = ""
                name_abs = names_raw + name_off
                if name_abs + 6 < len(data):
                    name_len = struct.unpack(">H", data[name_abs:name_abs+2])[0]
                    if name_len > 0 and name_len < 256 and name_abs + 6 + name_len * 2 <= len(data):
                        try:
                            name = data[name_abs+6:name_abs+6+name_len*2].decode('utf-16be')
                        except:
                            name = f"<decode_error>"

                print(f"  Child {i}: name_off={hex(name_off)} flags={c_flags} count={c_count} first={c_first} value={hex(c_value)} name='{name}'")

                if c_flags in (0, 1):
                    data_rva_calc = data_rva + c_value
                    data_raw_calc = rva_to_raw(data_rva_calc)
                    if data_raw_calc >= 0 and data_raw_calc + 4 < len(data):
                        size = struct.unpack(">I", data[data_raw_calc:data_raw_calc+4])[0]
                        print(f"    -> Data at raw {hex(data_raw_calc)} (RVA {hex(data_rva_calc)}), size={size}")

if __name__ == "__main__":
    debug_tree("D:/BlueStacks_msi5/HD-Player.exe")