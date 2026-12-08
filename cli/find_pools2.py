import pefile
import struct
import sys

def parse_pools(file_path):
    print(f"Parsing qRegisterResourceData calls for: {file_path}")
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    # Find the IAT entry for qRegisterResourceData
    target_iat_rva = None
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            if "qt6core" in entry.dll.decode('latin-1').lower():
                for imp in entry.imports:
                    if imp.name and b'qRegisterResourceData' in imp.name:
                        target_iat_rva = imp.address - pe.OPTIONAL_HEADER.ImageBase
                        print(f"Found qRegisterResourceData IAT RVA: {hex(target_iat_rva)}")
                        print(f"  IAT address (absolute): {hex(imp.address)}")
                        break

    if not target_iat_rva:
        print("Could not find qRegisterResourceData in imports!")
        return

    # Search entire file for FF 15 with target
    print(f"Searching entire file for calls to IAT {hex(target_iat_rva)}")
    calls = []
    for i in range(len(data) - 6):
        if data[i] == 0xFF and data[i+1] == 0x15:
            disp = struct.unpack("<i", data[i+2:i+6])[0]
            call_rva = pe.sections[0].VirtualAddress + i - pe.sections[0].PointerToRawData if i < pe.sections[0].PointerToRawData + pe.sections[0].SizeOfRawData else None
            # Actually, let's just compute RVA properly
            rva = None
            for s in pe.sections:
                if s.PointerToRawData <= i < s.PointerToRawData + s.SizeOfRawData:
                    rva = s.VirtualAddress + (i - s.PointerToRawData)
                    break
            if rva is None:
                continue
            target = rva + 6 + disp
            if target == target_iat_rva:
                calls.append((rva, i))

    print(f"Found {len(calls)} calls to qRegisterResourceData")

    # Search for qres in all sections
    print("\n--- Searching all sections for 'qres' literal ---")
    for section in pe.sections:
        try:
            sname = section.Name.decode('latin-1', errors='ignore').rstrip('\x00')
            sdata = section.get_data()
            for pos in range(len(sdata) - 4):
                if sdata[pos:pos+4] == b'qres':
                    print(f"Found 'qres' in {sname} at raw offset {hex(section.PointerToRawData + pos)}, RVA {hex(section.VirtualAddress + pos)}")
                    # Check if it looks like a qres header (version 1, 2, or 3)
                    if pos + 8 < len(sdata):
                        version = struct.unpack(">I", sdata[pos+4:pos+8])[0]
                        if version in (1, 2, 3):
                            print(f"  -> Possible qres header, version={version}")
                            if pos + 20 < len(sdata):
                                tree_off = struct.unpack(">I", sdata[pos+8:pos+12])[0]
                                data_off = struct.unpack(">I", sdata[pos+12:pos+16])[0]
                                name_off = struct.unpack(">I", sdata[pos+16:pos+20])[0]
                                print(f"     tree_off={hex(tree_off)}, data_off={hex(data_off)}, name_off={hex(name_off)}")
        except Exception as e:
            pass

    # Also search for "qv4cdata" (QML compiled units)
    print("\n--- Searching for QV4 units (qv4cdata) ---")
    for section in pe.sections:
        try:
            sname = section.Name.decode('latin-1', errors='ignore').rstrip('\x00')
            sdata = section.get_data()
            pos = 0
            while True:
                pos = sdata.find(b'qv4cdata', pos)
                if pos == -1:
                    break
                print(f"Found 'qv4cdata' in {sname} at raw {hex(section.PointerToRawData + pos)}")
                pos += 8
        except Exception as e:
            pass

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    parse_pools(path)
