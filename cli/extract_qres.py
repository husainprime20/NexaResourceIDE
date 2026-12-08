import sys
import os
import struct
import io
import zlib
try:
    import zstandard as zstd
    HAS_ZSTD = True
except ImportError:
    HAS_ZSTD = False

MAGIC = b"\x6e\x72\x65\x73"  # qres magic (big-endian)

def decompress_data(data, compression_type):
    if compression_type == 0:
        return data
    elif compression_type == 1:
        return zlib.decompress(data)
    elif compression_type == 2:
        if not HAS_ZSTD:
            raise ImportError("zstandard required for zstd decompression")
        dctx = zstd.ZstdDecompressor()
        return dctx.decompress(data)
    else:
        raise ValueError(f"Unknown compression type: {compression_type}")

def parse_qres_resource_data(data):
    """Parse qres data section - returns list of (name, compressed_data, compression_type)"""
    stream = io.BytesIO(data)

    # Read header
    magic = stream.read(4)
    if magic != MAGIC:
        raise ValueError(f"Invalid qres magic: {magic.hex()}")

    version = struct.unpack(">I", stream.read(4))[0]
    print(f"qres version: {version}")

    if version == 1:
        return parse_qres_v1(stream)
    elif version in (2, 3):
        return parse_qres_v2(stream, version)
    else:
        raise ValueError(f"Unsupported qres version: {version}")

def parse_qres_v1(stream):
    """Qt5 qres version 1"""
    # Tree offset, data offset, name offset, etc.
    tree_offset = struct.unpack(">I", stream.read(4))[0]
    data_offset = struct.unpack(">I", stream.read(4))[0]
    name_offset = struct.unpack(">I", stream.read(4))[0]

    print(f"Tree offset: {hex(tree_offset)}, Data offset: {hex(data_offset)}, Name offset: {hex(name_offset)}")

    # Save current position and go to tree
    tree_pos = stream.tell()
    stream.seek(tree_offset)

    # Tree node format (v1):
    # [flags: 1 byte] (bit 0 = has children, bit 1 = is file)
    # [name_offset: 4 bytes] offset into name table
    # [data_offset: 4 bytes] offset into data table
    # [children_count: 4 bytes] if has children

    resources = []

    def read_node():
        pos_before = stream.tell()
        flags_byte = stream.read(1)[0]
        name_off = struct.unpack(">I", stream.read(4))[0]
        data_off = struct.unpack(">I", stream.read(4))[0]
        children_count = struct.unpack(">I", stream.read(4))[0]

        # Read name
        name_pos = stream.tell()
        stream.seek(name_off)
        name_parts = []
        while True:
            ch = stream.read(2)
            if ch == b'\x00\x00':
                break
            name_parts.append(ch.decode('utf-16-be', errors='replace'))
        name = ''.join(name_parts)
        stream.seek(name_pos)

        print(f"  Node: {name}, flags={flags_byte:#x}, data_off={hex(data_off)}, children={children_count}")

        resources.append((name, data_off))

        if children_count > 0:
            for _ in range(children_count):
                read_node()

    read_node()
    return resources

def parse_qres_v2(stream, version):
    """Qt6 qres version 2/3"""
    # Qt6 tree format:
    # Header: tree_offset, data_offset
    tree_offset = struct.unpack(">I", stream.read(4))[0]
    data_offset = struct.unpack(">I", stream.read(4))[0]

    print(f"Tree offset: {hex(tree_offset)}, Data offset: {hex(data_offset)}")

    resources = []

    # Go to tree
    stream.seek(tree_offset)

    # Qt6 tree v2 format:
    # Tree nodes start with a count, then entries
    # Each entry: [type: 1 byte] [flags: 1 byte] [name_len: 2 bytes] [name: utf-16le] [data_offset: 4 bytes]

    try:
        node_count = struct.unpack(">I", stream.read(4))[0]
        print(f"Tree node count: {node_count}")
    except:
        node_count = 0

    return resources

def extract_from_dll(dll_path, output_dir="extracted_resources"):
    """Extract qres resources from a Qt DLL"""
    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    print(f"Scanning {dll_path}...")

    # Find qres signature
    pe = pefile.PE(dll_path)
    qres_offset = None
    qres_section = None

    for section in pe.sections:
        try:
            name = section.Name.decode("utf-8", errors="ignore").rstrip("\x00")
            data = section.get_data()
            offset = data.find(MAGIC)
            if offset != -1:
                qres_offset = section.PointerToRawData + offset
                qres_section = name
                break
        except:
            continue

    if qres_offset is None:
        print("No qres signature found!")
        return

    print(f"Found qres at offset {hex(qres_offset)} in section {qres_section}")

    # Read the qres blob (try reading up to 1MB)
    with open(dll_path, 'rb') as f:
        f.seek(qres_offset)
        # Read in chunks to find the full blob
        # For now, read a reasonable chunk
        blob_data = f.read(500 * 1024)  # 500KB

    print(f"Read {len(blob_data)} bytes of qres data")

    try:
        resources = parse_qres_resource_data(blob_data)
        print(f"Found {len(resources)} resource entries")
        for name, offset in resources[:20]:  # Show first 20
            print(f"  {name} at {hex(offset)}")
    except Exception as e:
        print(f"Error parsing qres: {e}")
        # Save raw blob for manual inspection
        with open(os.path.join(output_dir, "qres_raw.bin"), 'wb') as f:
            f.write(blob_data)
        print(f"Saved raw qres blob to {os.path.join(output_dir, 'qres_raw.bin')}")

if __name__ == "__main__":
    import pefile
    dll_path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/Qt6Qml.dll"
    output_dir = sys.argv[2] if len(sys.argv) > 2 else "extracted_resources"
    extract_from_dll(dll_path, output_dir)
