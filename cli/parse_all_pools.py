import pefile
import struct
import sys

def parse_all_pools(file_path):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    print(f"=== Registered Resource Pools in {file_path} ===")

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

    # Find IAT slot
    target_iat_rva = None
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll_name = entry.dll.decode('latin-1', errors='ignore').lower()
            if 'qt6core' in dll_name or 'qt5core' in dll_name:
                for imp in entry.imports:
                    if imp.name and b'qRegisterResourceData' in imp.name:
                        target_iat_rva = imp.address - pe.OPTIONAL_HEADER.ImageBase

    # Find thunk jumps (FF 25)
    thunks = []
    for sec in sections:
        if sec['chars'] & 0x20000000:
            sec_data = data[sec['raw']:sec['raw'] + sec['raw_size']]
            for i in range(len(sec_data) - 6):
                if sec_data[i] == 0xFF and sec_data[i+1] == 0x25:
                    disp = struct.unpack("<i", sec_data[i+2:i+6])[0]
                    rva = sec['va'] + i
                    if rva + 6 + disp == target_iat_rva:
                        thunks.append(rva)

    # Find all E8 calls to thunks
    calls = []
    for sec in sections:
        if sec['chars'] & 0x20000000:
            sec_data = data[sec['raw']:sec['raw'] + sec['raw_size']]
            for i in range(len(sec_data) - 5):
                if sec_data[i] == 0xE8:
                    disp = struct.unpack("<i", sec_data[i+1:i+5])[0]
                    call_rva = sec['va'] + i
                    if call_rva + 5 + disp in thunks:
                        calls.append(call_rva)

    print(f"Found {len(calls)} calls to qRegisterResourceData via thunks")

    pools = []
    for call_rva in calls:
        call_raw = rva_to_raw(call_rva)
        if call_raw < 0:
            continue

        start_raw = max(0, call_raw - 60)
        chunk = data[start_raw:call_raw]
        base_rva = call_rva - (call_raw - start_raw)

        version = None
        tree_rva = None
        names_rva = None
        data_rva = None

        p = 0
        while p < len(chunk):
            curr_rva = base_rva + p
            if chunk[p] == 0xB9 and p + 5 <= len(chunk):
                version = struct.unpack("<I", chunk[p+1:p+5])[0]
                p += 5
                continue

            if p + 7 <= len(chunk):
                prefix = chunk[p:p+3]
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                dest_rva = curr_rva + 7 + disp

                if prefix == b'\x48\x8D\x15':  # rdx -> tree
                    tree_rva = dest_rva
                    p += 7
                    continue
                elif prefix == b'\x4C\x8D\x05':  # r8 -> names
                    names_rva = dest_rva
                    p += 7
                    continue
                elif prefix == b'\x4C\x8D\x0D':  # r9 -> data
                    data_rva = dest_rva
                    p += 7
                    continue
            p += 1

        print(f"\nPool at call {hex(call_rva)}:")
        print(f"  version: {version}")
        print(f"  tree RVA: {hex(tree_rva) if tree_rva else 'N/A'}, raw: {hex(rva_to_raw(tree_rva)) if tree_rva else 'N/A'}")
        print(f"  names RVA: {hex(names_rva) if names_rva else 'N/A'}, raw: {hex(rva_to_raw(names_rva)) if names_rva else 'N/A'}")
        print(f"  data RVA: {hex(data_rva) if data_rva else 'N/A'}, raw: {hex(rva_to_raw(data_rva)) if data_rva else 'N/A'}")

        if version and tree_rva and names_rva and data_rva:
            tree_raw = rva_to_raw(tree_rva)
            names_raw = rva_to_raw(names_rva)
            data_raw = rva_to_raw(data_rva)
            if tree_raw >= 0 and names_raw >= 0 and data_raw >= 0:
                pools.append({
                    'version': version,
                    'tree_raw': tree_raw,
                    'names_raw': names_raw,
                    'data_rva': data_rva,
                    'data_raw': data_raw
                })

    return pools

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    parse_all_pools(path)
