import pefile
import struct
import os

def debug_pool3():
    pe = pefile.PE("D:/BlueStacks_msi5/HD-Player.exe")
    with open("D:/BlueStacks_msi5/HD-Player.exe", "rb") as f:
        data = f.read()

    sections = []
    for s in pe.sections:
        sections.append({
            'name': s.Name.decode('latin-1', errors='ignore').rstrip('\x00'),
            'va': s.VirtualAddress,
            'raw': s.PointerToRawData,
            'raw_size': s.SizeOfRawData,
            'virt_size': s.Misc_VirtualSize
        })

    # Pool 3 details
    tree_raw = 0x120a370
    names_raw = 0x1204040
    data_base_rva = 0x107de90
    data_raw_base = 0x107ca90
    stride = 22

    print(f"=== Pool 3 Debug ===")
    print(f"Tree: raw 0x{tree_raw:08x}")
    print(f"Names: raw 0x{names_raw:08x}")
    print(f"Data base: RVA 0x{data_base_rva:08x} -> raw 0x{data_raw_base:08x}")

    # Read UiThemeObject.qml node (index 0)
    node_idx = 0
    node_off = tree_raw + node_idx * stride
    print(f"\nNode 0 (UiThemeObject.qml): off 0x{node_off:08x}")

    if node_off + stride <= len(data):
        name_off = struct.unpack(">I", data[node_off:node_off+4])[0]
        flags = struct.unpack(">H", data[node_off+4:node_off+6])[0]
        children_count = struct.unpack(">I", data[node_off+6:node_off+10])[0]
        first_child_or_value = struct.unpack(">I", data[node_off+10:node_off+14])[0]
        mtime = struct.unpack(">Q", data[node_off+14:node_off+22])[0]

        print(f"  name_off: 0x{name_off:04x}")
        print(f"  flags: {flags}")
        print(f"  children_count: {children_count}")
        print(f"  first_child_or_value: 0x{first_child_or_value:08x}")
        print(f"  mtime: 0x{mtime:016x}")

        # Read name
        name_off_abs = names_raw + name_off
        print(f"  name_abs: 0x{name_off_abs:08x}")
        
        if name_off_abs + 6 <= len(data):
            name_len = struct.unpack(">H", data[name_off_abs:name_off_abs+2])[0]
            print(f"  name_len: {name_len}")
            
            if name_len > 0:
                name_bytes = data[name_off_abs+6:name_off_abs+6+name_len*2]
                try:
                    name = name_bytes.decode('utf-16be')
                    print(f"  name: {name}")
                except:
                    print(f"  name: <decode_error>")

        # Calculate data position
        data_offset = data_base_rva + first_child_or_value
        data_raw = 0
        for sec in sections:
            if sec['va'] <= data_offset < sec['va'] + sec['virt_size']:
                data_raw = sec['raw'] + (data_offset - sec['va'])
                print(f"  Data RVA 0x{data_offset:08x} -> raw 0x{data_raw:08x}")

                # Try reading at different alignments
                for align in [0, 4, 8, 16]:
                    if data_raw + align + 4 <= len(data):
                        size = struct.unpack(">I", data[data_raw+align:data_raw+align+4])[0]
                        print(f"    offset 0x{align:02x}: size={size} ({hex(size)})")
                        if size < 100000:  # < 100KB
                            print(f"      Possible! Size seems reasonable")

if __name__ == "__main__":
    debug_pool3()
