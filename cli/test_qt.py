import pefile
import sys

magic = b"\x6e\x72\x65\x73"  # qres signature

def scan_dll(path):
    try:
        pe = pefile.PE(path)
        for section in pe.sections:
            try:
                name = section.Name.decode("utf-8", errors="ignore").rstrip("\x00")
                data = section.get_data()
                offset = data.find(magic)
                if offset != -1:
                    print(f"FOUND qres in {path}")
                    print(f"  Section: {name}")
                    print(f"  Offset: {hex(section.PointerToRawData + offset)}")
                    return True
            except Exception:
                continue
    except Exception as e:
        print(f"Error scanning {path}: {e}")
    return False

if __name__ == "__main__":
    dlls = sys.argv[1:]
    if not dlls:
        print("Usage: python test_qt.py <dll1> [dll2] ...")
        sys.exit(1)
    for dll_path in dlls:
        scan_dll(dll_path)
