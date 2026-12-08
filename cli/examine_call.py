import pefile
import struct
import sys

def examine_call(file_path, call_rva):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    # Find section
    section = None
    for s in pe.sections:
        if s.VirtualAddress <= call_rva < s.VirtualAddress + s.Misc_VirtualSize:
            section = s
            break

    if not section:
        print(f"Call RVA {hex(call_rva)} not in any section!")
        return

    raw = section.PointerToRawData + (call_rva - section.VirtualAddress)
    print(f"Call at RVA {hex(call_rva)} -> raw {hex(raw)} in {section.Name.decode().rstrip(chr(0))}")

    # Read 80 bytes before and after
    start = max(section.PointerToRawData, raw - 80)
    chunk = data[start:raw + 20]
    base_rva = section.VirtualAddress + (start - section.PointerToRawData)

    print(f"  Bytes: {chunk.hex()}")
    print(f"  ASCII: {chunk}")

    # Parse instructions backwards
    p = len(chunk) - 1
    while p >= 0:
        if chunk[p] == 0xB9 and p + 5 <= len(chunk):
            version = struct.unpack("<I", chunk[p+1:p+5])[0]
            print(f"  mov ecx, {version} (version) at offset {hex(p)} (RVA {hex(base_rva + p)})")
            p -= 5
            continue
        if p + 7 <= len(chunk):
            if chunk[p:p+3] == b'\x48\x8D\x15':
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                rva = base_rva + p
                target = rva + 7 + disp
                print(f"  lea rdx, [{hex(target)}] (tree) at offset {hex(p)}")
                p -= 7
                continue
            if chunk[p:p+3] == b'\x4C\x8D\x05':
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                rva = base_rva + p
                target = rva + 7 + disp
                print(f"  lea r8, [{hex(target)}] (names) at offset {hex(p)}")
                p -= 7
                continue
            if chunk[p:p+3] == b'\x4C\x8D\x0D':
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                rva = base_rva + p
                target = rva + 7 + disp
                print(f"  lea r9, [{hex(target)}] (data) at offset {hex(p)}")
                p -= 7
                continue
        p -= 1

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    call_rva = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x53be
    examine_call(path, call_rva)
