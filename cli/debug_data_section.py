import pefile
import struct

def debug_data_section():
    pe = pefile.PE("D:/BlueStacks_msi5/HD-Player.exe")
    with open("D:/BlueStacks_msi5/HD-Player.exe", "rb") as f:
        data = f.read()

    sections = []
    for s in pe.sections:
        sections.append({
            'name': s.Name.decode('latin-1', errors='ignore').rstrip('\x00'),
            'va': s.VirtualAddress,
            'raw': s.PointerToRawData,
            'virt_size': s.Misc_VirtualSize
        })

    def rva_to_raw(rva):
        for sec in sections:
            if sec['va'] <= rva < sec['va'] + sec['virt_size']:
                return sec['raw'] + (rva - sec['va'])
        return -1

    # Pool 1: UiColumnLayout.qml at node.value 0x17e
    data_base_rva = 0xe47460
    value_offset = 0x17e
    
    data_rva = data_base_rva + value_offset
    data_raw = rva_to_raw(data_rva)
    
    print(f"UiColumnLayout.qml")
    print(f"  node.value = 0x{value_offset:04x}")
    print(f"  data_raw offset = 0x{data_raw:08x} (data_base_raw 0x{rva_to_raw(data_base_rva):08x} + 0x{value_offset:04x})")
    
    # Try reading various offsets
    for off in [0, 4, 8, 12, 16, 20, 24, 28, 32]:
        if data_raw + off + 4 <= len(data):
            be = struct.unpack(">I", data[data_raw+off:data_raw+off+4])[0]
            le = struct.unpack("<I", data[data_raw+off:data_raw+off+4])[0]
            print(f"  offset 0x{off:02x}: be={be} (0x{be:08x}), le={le} (0x{le:08x})")

    print()

if __name__ == "__main__":
    debug_data_section()
