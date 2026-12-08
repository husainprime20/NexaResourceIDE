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
                        break

    if not target_iat_rva:
        print("Could not find qRegisterResourceData in imports!")
        return

    # Find calls to this IAT entry in .text section
    text_section = None
    for s in pe.sections:
        if s.Name.decode('latin-1').startswith('.text'):
            text_section = s
            break

    if not text_section:
        print(".text section not found!")
        return

    text_data = text_section.get_data()
    text_va = text_section.VirtualAddress
    text_raw = text_section.PointerToRawData

    print(f"Searching .text section (RVA: {hex(text_va)}, Raw: {hex(text_raw)}, Size: {hex(len(text_data))})")

    # Look for calls: FF 15 [rel32 to target_iat_rva]
    calls = []
    for i in range(len(text_data) - 6):
        if text_data[i] == 0xFF and text_data[i+1] == 0x15:
            disp = struct.unpack("<i", text_data[i+2:i+6])[0]
            call_rva = text_va + i
            target = call_rva + 6 + disp
            if target == target_iat_rva:
                calls.append((call_rva, text_raw + i))

    print(f"Found {len(calls)} calls to qRegisterResourceData")

    pools = []
    for call_rva, call_raw in calls:
        start_raw = max(text_raw, call_raw - 40)
        chunk = data[start_raw:call_raw]

        version = None
        tree_rva = None
        names_rva = None
        data_rva = None

        p = 0
        while p < len(chunk):
            curr_raw = start_raw + p
            curr_rva = text_va + (curr_raw - text_raw)

            if chunk[p] == 0xB9 and p + 5 <= len(chunk):
                version = struct.unpack("<I", chunk[p+1:p+5])[0]
                p += 5
                continue

            if p + 7 <= len(chunk):
                prefix = chunk[p:p+3]
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                instr_len = 7
                dest_rva = curr_rva + instr_len + disp

                if prefix == b"\x48\x8D\x15": # rdx
                    tree_rva = dest_rva
                    p += instr_len
                    continue
                elif prefix == b"\x4C\x8D\x05": # r8
                    names_rva = dest_rva
                    p += instr_len
                    continue
                elif prefix == b"\x4C\x8D\x0D": # r9
                    data_rva = dest_rva
                    p += instr_len
                    continue
            p += 1

        print(f"Call at {hex(call_rva)}: version={version}, tree={hex(tree_rva) if tree_rva else None}, names={hex(names_rva) if names_rva else None}, data={hex(data_rva) if data_rva else None}")
        if version and tree_rva and names_rva and data_rva:
            pools.append({
                "call_rva": call_rva,
                "version": version,
                "tree_rva": tree_rva,
                "names_rva": names_rva,
                "data_rva": data_rva
            })

    return pools

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    parse_pools(path)
