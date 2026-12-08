import pefile
import struct
import sys

def find_qregister_thunk(file_path):
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    # Find the IAT slot for qRegisterResourceData
    target_iat_rva = None
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll_name = entry.dll.decode('latin-1', errors='ignore').lower()
            if 'qt6core' in dll_name or 'qt5core' in dll_name:
                for imp in entry.imports:
                    if imp.name and b'qRegisterResourceData' in imp.name:
                        target_iat_rva = imp.address - pe.OPTIONAL_HEADER.ImageBase
                        print(f"IAT Slot RVA for qRegisterResourceData: {hex(target_iat_rva)}")

    if not target_iat_rva:
        print("Not found in imports!")
        return

    # Check for direct calls or thunks (E8 xx xx xx xx -> FF 25 disp32)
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

    print("\n--- Searching for indirect calls or thunk jumps ---")
    # Search for FF 25 [disp32] where [disp32 + next_instr_rva] == target_iat_rva
    thunks = []
    for sec in sections:
        if sec['chars'] & 0x20000000:  # Code section
            sec_data = data[sec['raw']:sec['raw'] + sec['raw_size']]
            for i in range(len(sec_data) - 6):
                if sec_data[i] == 0xFF and sec_data[i+1] == 0x25:
                    disp = struct.unpack("<i", sec_data[i+2:i+6])[0]
                    rva = sec['va'] + i
                    target_rva = rva + 6 + disp
                    if target_rva == target_iat_rva:
                        thunks.append(rva)
                        print(f"Found thunk jump (FF 25) at RVA {hex(rva)} -> IAT RVA {hex(target_iat_rva)}")

    # Search for calls (E8 rel32) to any of these thunks
    if thunks:
        print("\n--- Searching for calls (E8) to thunks ---")
        for sec in sections:
            if sec['chars'] & 0x20000000:
                sec_data = data[sec['raw']:sec['raw'] + sec['raw_size']]
                for i in range(len(sec_data) - 5):
                    if sec_data[i] == 0xE8:
                        disp = struct.unpack("<i", sec_data[i+1:i+5])[0]
                        call_rva = sec['va'] + i
                        target_rva = call_rva + 5 + disp
                        if target_rva in thunks:
                            print(f"Found E8 call at RVA {hex(call_rva)} -> thunk {hex(target_rva)}")

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"
    find_qregister_thunk(path)
