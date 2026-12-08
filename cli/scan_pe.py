import pefile
import sys
import os

def scan_pe_for_qres(file_path):
    print(f"--- Comprehensive Scan: {file_path} ---")
    if not os.path.exists(file_path):
        print(f"File not found: {file_path}")
        return

    try:
        pe = pefile.PE(file_path)
    except Exception as e:
        print(f"Failed to parse PE: {e}")
        return

    print(f"Machine: {hex(pe.FILE_HEADER.Machine)}")
    print(f"Sections count: {len(pe.sections)}")
    for section in pe.sections:
        sname = section.Name.decode('latin-1', errors='ignore').rstrip('\x00')
        print(f"Section: {sname}, RawSize: {hex(section.SizeOfRawData)}, VirtSize: {hex(section.Misc_VirtualSize)}")

    with open(file_path, 'rb') as f:
        data = f.read()

    # Search for magic patterns
    # 1. qres signature: 0x6e726573
    qres_matches = []
    pos = 0
    while True:
        pos = data.find(b'qres', pos)
        if pos == -1:
            break
        qres_matches.append(pos)
        pos += 4

    print(f"Found 'qres' literal at {len(qres_matches)} locations: {[hex(x) for x in qres_matches]}")

    # 2. qRegisterResourceData symbol search in imports/exports
    symbols = []
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll_name = entry.dll.decode('latin-1', errors='ignore')
            for imp in entry.imports:
                if imp.name and b'qRegisterResourceData' in imp.name:
                    symbols.append((dll_name, imp.name.decode('latin-1', errors='ignore')))

    print(f"qRegisterResourceData imports found: {symbols}")

if __name__ == "__main__":
    if len(sys.argv) > 1:
        scan_pe_for_qres(sys.argv[1])
    else:
        scan_pe_for_qres("D:/BlueStacks_msi5/HD-Player.exe")
