import pefile
import struct
import sys

def find_calls(file_path):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    # Find qRegisterResourceData in imports
    target_iat_rva = None
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll_name = entry.dll.decode('latin-1', errors='ignore').lower()
            for imp in entry.imports:
                if imp.name and b'qRegisterResourceData' in imp.name:
                    target_iat_rva = imp.address - pe.OPTIONAL_HEADER.ImageBase
                    print(f"Found: {entry.dll.decode()} -> {imp.name.decode()} at IAT RVA {hex(target_iat_rva)}")
                    print(f"  IAT address: {hex(imp.address)}")

    if not target_iat_rva:
        return

    # Search for any reference to this IAT entry
    print(f"\nSearching all data for references to IAT RVA {hex(target_iat_rva)}")
    refs = []
    for pos in range(len(data) - 8):
        # Look for 8-byte absolute address (PE32+)
        val = struct.unpack("<Q", data[pos:pos+8])[0]
        if val == target_iat_rva + pe.OPTIONAL_HEADER.ImageBase:
            refs.append((pos, 'absolute'))
        # Look for 4-byte RVA
        val4 = struct.unpack("<I", data[pos:pos+4])[0]
        if val4 == target_iat_rva:
            refs.append((pos, 'rva'))

    print(f"Found {len(refs)} references to IAT entry")
    for pos, typ in refs[:20]:
        # Find which section
        sec_name = "?"
        for s in pe.sections:
            if s.PointerToRawData <= pos < s.PointerToRawData + s.SizeOfRawData:
                sec_name = s.Name.decode('latin-1', errors='ignore').rstrip('\x00')
                break
        print(f"  {hex(pos)} in {sec_name} ({typ})")

    # Also search for the CALL instruction patterns
    print("\n--- Searching for CALL patterns ---")
    call_patterns = [
        (b'\xFF\x15', 'FF 15 [disp32]'),
        (b'\xE8', 'E8 [rel32]'),
        (b'\xFF\xD0', 'FF D0 (call rax)'),
        (b'\x48\xFF\x15', '48 FF 15'),
    ]

    for pattern, desc in call_patterns:
        pos = 0
        while True:
            pos = data.find(pattern, pos)
            if pos == -1:
                break
            # Check if this is in a code section
            for s in pe.sections:
                if s.PointerToRawData <= pos < s.PointerToRawData + s.SizeOfRawData:
                    if s.Characteristics & 0x20000000:  # executable
                        print(f"  {desc} at {hex(pos)} in {s.Name.decode().rstrip(chr(0))}")
                    break
            pos += 1

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    find_calls(path)
