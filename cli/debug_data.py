import pefile
import struct

def debug_data(file_path):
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
    data_rva = 0xe47460
    data_raw = 0xe46060

    print(f"=== Pool 1 Data Section ===")
    print(f"Data base RVA: {hex(data_rva)}")
    print(f"Data base raw: {hex(data_raw)}")

    # Check the data area around the first few entries
    for val in [0x17e, 0x19e, 0x1a6]:
        target_rva = data_rva + val
        target_raw = rva_to_raw(target_rva)
        print(f"\nValue {hex(val)} -> RVA {hex(target_rva)} -> raw {hex(target_raw)}")
        if target_raw >= 0 and target_raw + 8 <= len(data):
            print(f"  Bytes: {data[target_raw:target_raw+32].hex()}")
            print(f"  As bytes: {data[target_raw:target_raw+32]}")
            # Try reading as LE and BE size
            size_be = struct.unpack(">I", data[target_raw:target_raw+4])[0]
            size_le = struct.unpack("<I", data[target_raw:target_raw+4])[0]
            print(f"  Size BE: {size_be} ({hex(size_be)})")
            print(f"  Size LE: {size_le} ({hex(size_le)})")

    # Pool 2
    data_rva = 0xf2faf0
    data_raw = 0xf2e6f0

    print(f"\n=== Pool 2 Data Section ===")
    print(f"Data base RVA: {hex(data_rva)}")
    print(f"Data base raw: {hex(data_raw)}")

    for val in [0x19e]:
        target_rva = data_rva + val
        target_raw = rva_to_raw(target_rva)
        print(f"\nValue {hex(val)} -> RVA {hex(target_rva)} -> raw {hex(target_raw)}")
        if target_raw >= 0 and target_raw + 8 <= len(data):
            print(f"  Bytes: {data[target_raw:target_raw+32].hex()}")
            size_be = struct.unpack(">I", data[target_raw:target_raw+4])[0]
            size_le = struct.unpack("<I", data[target_raw:target_raw+4])[0]
            print(f"  Size BE: {size_be} ({hex(size_be)})")
            print(f"  Size LE: {size_le} ({hex(size_le)})")

    # Pool 3
    data_rva = 0x107de90
    data_raw = 0x107ca90

    print(f"\n=== Pool 3 Data Section ===")
    print(f"Data base RVA: {hex(data_rva)}")
    print(f"Data base raw: {hex(data_raw)}")

    for val in [0x19e]:
        target_rva = data_rva + val
        target_raw = rva_to_raw(target_rva)
        print(f"\nValue {hex(val)} -> RVA {hex(target_rva)} -> raw {hex(target_raw)}")
        if target_raw >= 0 and target_raw + 8 <= len(data):
            print(f"  Bytes: {data[target_raw:target_raw+32].hex()}")
            size_be = struct.unpack(">I", data[target_raw:target_raw+4])[0]
            size_le = struct.unpack("<I", data[target_raw:target_raw+4])[0]
            print(f"  Size BE: {size_be} ({hex(size_be)})")
            print(f"  Size LE: {size_le} ({hex(size_le)})")

    # Also check the actual data_raw area directly
    print(f"\n=== Raw data at Pool 1 data_raw ===")
    for i in range(0, 200, 4):
        if data_raw + i + 4 <= len(data):
            val = struct.unpack(">I", data[data_raw+i:data_raw+i+4])[0]
            if val != 0:
                print(f"  Offset {hex(i)}: {hex(val)} ({val})")

if __name__ == "__main__":
    debug_data("D:/BlueStacks_msi5/HD-Player.exe")