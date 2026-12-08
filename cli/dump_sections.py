import pefile
import sys
import os

def dump_sections(file_path):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    for section in pe.sections:
        sname = section.Name.decode('latin-1', errors='ignore').rstrip('\x00')
        sdata = section.get_data()
        print(f"\n=== Section: {sname} ===")
        print(f"  VA: {hex(section.VirtualAddress)}, Size: {hex(section.Misc_VirtualSize)}")
        print(f"  Raw: {hex(section.PointerToRawData)}, Size: {hex(section.SizeOfRawData)}")
        print(f"  Characteristics: {hex(section.Characteristics)}")
        print(f"  Data length: {len(sdata)}")

        # Search for interesting patterns
        # qres
        pos = sdata.find(b'qres')
        if pos != -1:
            print(f"  -> Found 'qres' at offset {hex(pos)}")
            # Check header
            if pos + 20 < len(sdata):
                version = int.from_bytes(sdata[pos+4:pos+8], 'big')
                print(f"     Version: {version}")
                if version in (1, 2, 3):
                    tree = int.from_bytes(sdata[pos+8:pos+12], 'big')
                    data_off = int.from_bytes(sdata[pos+12:pos+16], 'big')
                    name = int.from_bytes(sdata[pos+16:pos+20], 'big')
                    print(f"     Tree: {hex(tree)}, Data: {hex(data_off)}, Name: {hex(name)}")

        # qv4cdata
        pos = sdata.find(b'qv4cdata')
        if pos != -1:
            print(f"  -> Found 'qv4cdata' at offset {hex(pos)}")

        # RCC (qrc) header
        pos = sdata.find(b'RCC')
        if pos != -1:
            print(f"  -> Found 'RCC' at offset {hex(pos)}")

        # Check for any Qt-related strings
        qt_strings = [b'QT', b'Qt', b'qt', b'resource', b'RESOURCE', b'rcc']
        for qt_str in qt_strings:
            pos = sdata.find(qt_str)
            if pos != -1:
                print(f"  -> Found '{qt_str.decode()}' at offset {hex(pos)}")

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    dump_sections(path)
