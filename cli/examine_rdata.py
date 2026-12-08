import pefile
import struct
import sys

def examine_rdata(file_path):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    # Find .rdata section
    rdata_section = None
    for s in pe.sections:
        if s.Name.decode('latin-1', errors='ignore').startswith('.rdata'):
            rdata_section = s
            break

    if not rdata_section:
        print(".rdata not found")
        return

    rdata_data = rdata_section.get_data()
    rdata_raw = rdata_section.PointerToRawData

    print(f".rdata section: raw={hex(rdata_raw)}, VA={hex(rdata_section.VirtualAddress)}, size={hex(len(rdata_data))}")

    # Look at the "RCC" locations
    rcc_offsets = [0x3d97ac, 0x50d7c9]
    for off in rcc_offsets:
        if off < len(rdata_data):
            print(f"\n--- RCC at {hex(off)} (raw file: {hex(rdata_raw + off)}) ---")
            chunk = rdata_data[off:off+200]
            print(f"  Hex: {chunk[:64].hex()}")
            print(f"  ASCII: {chunk[:64]}")

    # Also look for "qres" in .rdata
    print("\n--- Searching for 'qres' in .rdata ---")
    pos = 0
    while True:
        pos = rdata_data.find(b'qres', pos)
        if pos == -1:
            break
        print(f"  Found at offset {hex(pos)} (file {hex(rdata_raw + pos)})")
        if pos + 20 < len(rdata_data):
            version = struct.unpack(">I", rdata_data[pos+4:pos+8])[0]
            print(f"    Version: {version}")
            if version in (1, 2, 3):
                tree = struct.unpack(">I", rdata_data[pos+8:pos+12])[0]
                data_off = struct.unpack(">I", rdata_data[pos+12:pos+16])[0]
                name = struct.unpack(">I", rdata_data[pos+16:pos+20])[0]
                print(f"    Tree: {hex(tree)}, Data: {hex(data_off)}, Name: {hex(name)}")
                # Check if these offsets make sense
                if tree < len(rdata_data) and data_off < len(rdata_data) and name < len(rdata_data):
                    print(f"    -> Offsets within section bounds!")
        pos += 1

    # Search for qres with 'sern' (reverse qres) - might be little endian
    print("\n--- Searching for 'sern' (little-endian qres) ---")
    pos = 0
    while True:
        pos = rdata_data.find(b'sern', pos)
        if pos == -1:
            break
        print(f"  Found at offset {hex(pos)}")
        pos += 1

    # Search all possible qres-like patterns (4 bytes = magic + version)
    print("\n--- Searching for possible qres headers (magic + version 1/2/3) ---")
    for pos in range(len(rdata_data) - 8):
        if rdata_data[pos:pos+4] == b'qres':
            version = struct.unpack(">I", rdata_data[pos+4:pos+8])[0]
            if version in (1, 2, 3):
                tree = struct.unpack(">I", rdata_data[pos+8:pos+12])[0]
                data_off = struct.unpack(">I", rdata_data[pos+12:pos+16])[0]
                name = struct.unpack(">I", rdata_data[pos+16:pos+20])[0]
                if tree < 1000000 and data_off < 1000000 and name < 1000000:
                    print(f"  Candidate at {hex(pos)}: v={version}, tree={hex(tree)}, data={hex(data_off)}, name={hex(name)}")
                    # Check if tree points to valid structure
                    if tree + 14 < len(rdata_data):
                        flags = struct.unpack(">H", rdata_data[pos+tree+4:pos+tree+6])[0]
                        if flags in (0, 1, 2, 4):
                            print(f"    -> Tree looks valid (flags={flags})")

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    examine_rdata(path)
