import pefile
import struct

def scan_for_qres(file_path):
    """Scan a PE file for Qt resource magic signature."""
    pe = pefile.PE(file_path)
    magic = b"\x6E\x72\x65\x73"  # qres magic in big-endian

    found = False
    for section in pe.sections:
        try:
            name = section.Name.decode('utf-8', errors='ignore').rstrip('\x00')
            data = section.get_data()
            offset = data.find(magic)
            if offset != -1:
                print(f"FOUND qres magic in section: {name}")
                print(f"  Section raw offset: {hex(section.PointerToRawData)}")
                print(f"  Offset within section: {hex(offset)}")
                print(f"  Absolute file offset: {hex(section.PointerToRawData + offset)}")

                # Show surrounding bytes
                start = max(0, offset - 16)
                end = min(len(data), offset + 32)
                print(f"  Surrounding bytes: {data[start:end].hex()}")
                found = True
        except Exception as e:
            print(f"Error reading section: {e}")
            continue

    if not found:
        print("No qres magic found in any PE section.")

    pe.close()

if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/App/.venv/Scripts/pyside6-designer.exe"
    scan_for_qres(path)
