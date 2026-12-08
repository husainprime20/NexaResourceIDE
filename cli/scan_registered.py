import pefile
import struct
import sys

def scan_registered_pools(file_path):
    """Scan for registered resource pools like QtResourceRegistration.cpp does"""
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    print(f"=== Scanning for registered resource pools in {file_path} ===")

    # Get sections for RVA translation
    sections = []
    for s in pe.sections:
        sections.append({
            'name': s.Name.decode('latin-1', errors='ignore').rstrip('\x00'),
            'va': s.VirtualAddress,
            'raw': s.PointerToRawData,
            'raw_size': s.SizeOfRawData,
            'virt_size': s.Misc_VirtualSize,
        })

    def rva_to_raw(rva):
        for sec in sections:
            if sec['va'] <= rva < sec['va'] + sec['virt_size']:
                return sec['raw'] + (rva - sec['va'])
        return -1

    # 1. Search for "qres" literal in binary (binary rcc)
    print("\n--- Binary RCC search (qres literal) ---")
    for pos in range(len(data) - 4):
        if data[pos:pos+4] == b'qres':
            version = struct.unpack(">I", data[pos+4:pos+8])[0]
            if version in (1, 2, 3) and pos + 20 <= len(data):
                base_rva = -1
                for sec in sections:
                    if sec['raw'] <= pos < sec['raw'] + sec['raw_size']:
                        base_rva = sec['va'] + (pos - sec['raw'])
                        break
                if base_rva >= 0:
                    tree_off = struct.unpack(">I", data[pos+8:pos+12])[0]
                    data_off = struct.unpack(">I", data[pos+12:pos+16])[0]
                    name_off = struct.unpack(">I", data[pos+16:pos+20])[0]
                    print(f"  Candidate at file {hex(pos)} (RVA {hex(base_rva)}): v={version}")
                    print(f"    tree_rva={hex(base_rva + tree_off)}, data_rva={hex(base_rva + data_off)}, names_rva={hex(base_rva + name_off)}")

    # 2. Search for qRegisterResourceData in imports and find calls
    print("\n--- Finding qRegisterResourceData calls ---")
    target_iat_rva = None
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll_name = entry.dll.decode('latin-1', errors='ignore').lower()
            if 'qt6core' in dll_name or 'qt5core' in dll_name:
                for imp in entry.imports:
                    if imp.name and b'qRegisterResourceData' in imp.name:
                        target_iat_rva = imp.address - pe.OPTIONAL_HEADER.ImageBase
                        print(f"  Found in {entry.dll.decode()}: IAT RVA = {hex(target_iat_rva)}")

    if not target_iat_rva:
        print("  Not found in imports")
        return

    # Find calls: FF 15 rel32
    calls = []
    for pos in range(len(data) - 6):
        if data[pos] == 0xFF and data[pos+1] == 0x15:
            disp = struct.unpack("<i", data[pos+2:pos+6])[0]
            call_rva = -1
            for sec in sections:
                if sec['raw'] <= pos < sec['raw'] + sec['raw_size']:
                    call_rva = sec['va'] + (pos - sec['raw'])
                    break
            if call_rva < 0:
                continue
            target = call_rva + 6 + disp
            if target == target_iat_rva:
                calls.append(call_rva)

    print(f"  Found {len(calls)} calls")

    # For each call, analyze the instructions before it
    for call_rva in calls:
        # Find the section containing this call
        call_raw = -1
        call_section = None
        for sec in sections:
            if sec['va'] <= call_rva < sec['va'] + sec['virt_size']:
                call_raw = sec['raw'] + (call_rva - sec['va'])
                call_section = sec
                break

        if call_raw < 0 or not call_section:
            continue

        print(f"\n  Call at RVA {hex(call_rva)} (raw {hex(call_raw)}) in {call_section['name']}")

        # Look backwards up to 80 bytes
        start_raw = max(call_section['raw'], call_raw - 80)
        chunk = data[start_raw:call_raw]
        base_rva = call_section['va'] + (start_raw - call_section['raw'])

        # Parse instructions
        version = None
        tree_rva = None
        names_rva = None
        data_rva = None

        p = 0
        while p < len(chunk):
            curr_raw = start_raw + p
            curr_rva = base_rva + p

            # mov ecx/rcx, imm32
            if chunk[p] == 0xB9 and p + 5 <= len(chunk):
                version = struct.unpack("<I", chunk[p+1:p+5])[0]
                p += 5
                continue

            # lea rdx, [rip+disp32] -> 48 8D 15 XX XX XX XX
            if p + 7 <= len(chunk) and chunk[p:p+3] == b'\x48\x8D\x15':
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                tree_rva = curr_rva + 7 + disp
                p += 7
                continue

            # lea r8, [rip+disp32] -> 4C 8D 05 XX XX XX XX
            if p + 7 <= len(chunk) and chunk[p:p+3] == b'\x4C\x8D\x05':
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                names_rva = curr_rva + 7 + disp
                p += 7
                continue

            # lea r9, [rip+disp32] -> 4C 8D 0D XX XX XX XX
            if p + 7 <= len(chunk) and chunk[p:p+3] == b'\x4C\x8D\x0D':
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                data_rva = curr_rva + 7 + disp
                p += 7
                continue

            p += 1

        if version and tree_rva and names_rva and data_rva:
            print(f"    version={version}, tree={hex(tree_rva)}, names={hex(names_rva)}, data={hex(data_rva)}")

            # Convert RVAs to raw offsets and examine
            tree_raw = rva_to_raw(tree_rva)
            names_raw = rva_to_raw(names_rva)
            data_raw = rva_to_raw(data_rva)

            if tree_raw >= 0 and names_raw >= 0 and data_raw >= 0:
                print(f"    tree_raw={hex(tree_raw)}, names_raw={hex(names_raw)}, data_raw={hex(data_raw)}")

                # Check tree structure
                if tree_raw + 14 < len(data):
                    flags = struct.unpack(">H", data[tree_raw+4:tree_raw+6])[0]
                    count = struct.unpack(">I", data[tree_raw+6:tree_raw+10])[0]
                    first = struct.unpack(">I", data[tree_raw+10:tree_raw+14])[0]
                    print(f"    root: flags={flags}, count={count}, first={first}")

                # Check names
                if names_raw + 6 < len(data):
                    name_len = struct.unpack(">H", data[names_raw:names_raw+2])[0]
                    if name_len > 0 and name_len < 256 and names_raw + 6 + name_len * 2 <= len(data):
                        name_bytes = data[names_raw+6:names_raw+6+name_len*2]
                        try:
                            name = name_bytes.decode('utf-16be')
                            print(f"    root name: {name}")
                        except:
                            pass

                # Check data
                if data_raw + 4 < len(data):
                    payload_size = struct.unpack(">I", data[data_raw:data_raw+4])[0]
                    print(f"    first resource size: {payload_size}")

    # 3. Also check .data section for any qres-like structures
    print("\n--- Checking .data section for pool structures ---")
    for sec in sections:
        if sec['name'] == '.data' or sec['name'] == '.bsirc' or sec['name'] == '.voidui':
            sdata = data[sec['raw']:sec['raw'] + sec['raw_size']]
            print(f"  Section {sec['name']} size: {hex(len(sdata))}")
            # Look for potential tree roots (flags == 2)
            for pos in range(0, len(sdata) - 14, 2):
                flags = struct.unpack(">H", sdata[pos+4:pos+6])[0]
                if flags == 2:
                    count = struct.unpack(">I", sdata[pos+6:pos+10])[0]
                    first = struct.unpack(">I", sdata[pos+10:pos+14])[0]
                    if count > 0 and count < 10000 and first < 10000:
                        print(f"    Potential root at {hex(sec['raw'] + pos)}: count={count}, first={first}")
                        # Check if children make sense
                        if pos + 22 + (first + count) * 22 < len(sdata):
                            child_off = pos + first * 22
                            if child_off + 14 < len(sdata):
                                c_flags = struct.unpack(">H", sdata[child_off+4:child_off+6])[0]
                                if c_flags in (0, 1):
                                    print(f"      -> Child flags={c_flags}, looks valid!")

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    scan_registered_pools(path)
