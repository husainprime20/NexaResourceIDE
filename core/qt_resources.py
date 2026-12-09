"""
Python implementation of Qt resource parsing based on the C++ reference:
- QtResources.cpp: Tree parsing, file extraction, QV4 unit detection
- QtResourceRegistration.cpp: Pool detection via qRegisterResourceData calls
- QtResourcePatching.cpp: Resource replacement, free space finding, PE section growth
"""

import struct
import zlib
import pefile
import io
import os

try:
    import zstandard as zstd
    HAS_ZSTD = True
except ImportError:
    HAS_ZSTD = False

# Constants
QRES_MAGIC = b"qres"
QRES_MAGIC_BE = 0x6E726573  # 'qres' in big-endian
QV4_MAGIC = b"qv4cdata"

# Compression types
COMP_NONE = 0
COMP_ZLIB = 1
COMP_ZSTD = 2

# Tree node flags
FLAG_FILE = 0       # Uncompressed file
FLAG_FILE_COMP = 1  # Compressed file
FLAG_DIR = 2        # Directory
FLAG_THEME_CACHE = 4  # Theme cache (special)

# Qt version constants
QT_VERSION_5 = 1
QT_VERSION_6_V2 = 2
QT_VERSION_6_V3 = 3

# Node stride sizes
STRIDE_V1 = 14  # Qt5
STRIDE_V2_V3 = 22  # Qt6 v2/v3

MAX_NODES = 65536


def read_be16(data, offset):
    """Read big-endian uint16"""
    return struct.unpack(">H", data[offset:offset+2])[0]


def read_be32(data, offset):
    """Read big-endian uint32"""
    return struct.unpack(">I", data[offset:offset+4])[0]


def read_be64(data, offset):
    """Read big-endian uint64"""
    return struct.unpack(">Q", data[offset:offset+8])[0]


def read_le16(data, offset):
    """Read little-endian uint16"""
    return struct.unpack("<H", data[offset:offset+2])[0]


def read_le32(data, offset):
    """Read little-endian uint32"""
    return struct.unpack("<I", data[offset:offset+4])[0]


def read_le64(data, offset):
    """Read little-endian uint64"""
    return struct.unpack("<Q", data[offset:offset+8])[0]


def write_be32(data, offset, value):
    """Write big-endian uint32"""
    data[offset:offset+4] = struct.pack(">I", value)


def write_be64(data, offset, value):
    """Write big-endian uint64"""
    data[offset:offset+8] = struct.pack(">Q", value)


def write_le32(data, offset, value):
    """Write little-endian uint32"""
    data[offset:offset+4] = struct.pack("<I", value)


def in_range(data, offset, length):
    """Check if range is within data bounds"""
    return 0 <= offset and offset + length <= len(data)


def decompress_data(data, compression_type):
    """Decompress resource data based on compression type"""
    if compression_type == COMP_NONE:
        return data
    elif compression_type == COMP_ZLIB:
        return zlib.decompress(data)
    elif compression_type == COMP_ZSTD:
        if not HAS_ZSTD:
            raise ImportError("zstandard required for zstd decompression")
        dctx = zstd.ZstdDecompressor()
        return dctx.decompress(data)
    else:
        raise ValueError(f"Unknown compression type: {compression_type}")


def read_name(data, offset):
    """
    Read a UTF-16BE encoded name with hash verification.
    Format: [length: 2 bytes] [hash: 4 bytes] [name: length * 2 bytes UTF-16BE]
    """
    if not in_range(data, offset, 6):
        return None

    length = read_be16(data, offset)
    name_hash = read_be32(data, offset + 2)

    if length == 0 or length > 1024:
        return None

    if not in_range(data, offset + 6, length * 2):
        return None

    # Check for null-byte names (corrupted entries)
    name_bytes = data[offset + 6:offset + 6 + length * 2]
    if all(b == 0 for b in name_bytes):
        return None

    # Decode UTF-16BE
    try:
        name = name_bytes.decode('utf-16be')
    except:
        return None

    # Verify hash (Qt's hash algorithm)
    computed_hash = 0
    for ch in name:
        if ch == '/' or ch == '\\' or ord(ch) < 32:
            return None
        computed_hash = (computed_hash << 4) + ord(ch)
        computed_hash ^= (computed_hash & 0xf0000000) >> 23
        computed_hash &= 0x0fffffff

    if computed_hash != name_hash:
        return None

    return name


def read_tree(data, root_offset, stride, explicit_bases, version=3):
    """
    Parse a connected tree from its root node.
    Returns list of nodes with their offsets, names, flags, and values.
    Handles Qt5 v1 (stride=14), Qt6 v2 (stride=22, no mtime), Qt6 v3 (stride=22, with mtime).
    """
    nodes = []
    seen = set()
    pending = [0]
    last_index = 0

    while pending:
        index = pending.pop()

        if index >= MAX_NODES or index in seen:
            return []

        seen.add(index)
        last_index = max(last_index, index)

        node_offset = root_offset + index * stride

        if not in_range(data, node_offset, stride):
            return []

        flags = read_be16(data, node_offset + 4)
        if flags not in (FLAG_FILE, FLAG_FILE_COMP, FLAG_DIR, FLAG_THEME_CACHE):
            return []

        name_offset = read_be32(data, node_offset)

        if stride == STRIDE_V1:
            # Qt5 v1: 14 bytes
            # name_offset(4), flags(2), children_count(4), first_child_or_value(4)
            children_count = read_be32(data, node_offset + 6)
            first_child_or_value = read_be32(data, node_offset + 10)

            if flags == FLAG_DIR:
                first_child = first_child_or_value
                value = 0
            else:
                children_count = 0
                first_child = 0
                value = first_child_or_value
        else:
            # Qt6 v2/v3: 22 bytes
            # name_offset(4), flags(2), children_count(4), first_child_or_value(4), mtime(8)
            # For files: children_count is 0/ignored, value is at offset 10 (first_child_or_value)
            # For dirs: children_count at offset 6, first_child at offset 10
            children_count = read_be32(data, node_offset + 6)
            first_child_or_value = read_be32(data, node_offset + 10)

            if flags == FLAG_DIR:
                first_child = first_child_or_value
                value = 0
            else:
                # File node: value is at offset 10 (or offset 6 if offset 10 is 0)
                children_count = 0
                first_child = 0
                value = first_child_or_value if first_child_or_value != 0 else children_count

        nodes.append({
            'index': index,
            'offset': node_offset,
            'name_offset': name_offset,
            'flags': flags,
            'value': value,
            'children_count': children_count,
            'first_child': first_child
        })

        if flags == FLAG_DIR:
            if children_count > MAX_NODES or (children_count and
                (first_child >= MAX_NODES or first_child + children_count > MAX_NODES or
                 (not explicit_bases and first_child <= index))):
                return []

            if children_count and not in_range(data, root_offset, (first_child + children_count) * stride):
                return []

            for i in range(children_count):
                pending.append(first_child + i)

    if not explicit_bases and len(seen) != last_index + 1:
        return []

    return nodes


def files_in_pool(data, sections, pool_info):
    """
    Extract all files from a resource pool by walking the tree.
    pool_info should contain: tree_offset, name_base, data_base_rva, node_size, version
    """
    if not pool_info.get('found', False) or pool_info.get('ambiguous', False):
        return []

    node_size = pool_info.get('node_size', STRIDE_V2_V3)
    version = pool_info.get('version', 3)
    if node_size not in (STRIDE_V1, STRIDE_V2_V3):
        return []

    tree_offset = pool_info.get('tree_offset', 0)
    name_base = pool_info.get('name_base', 0)
    data_base_rva = pool_info.get('data_base_rva', 0)

    if tree_offset < 0 or name_base < 0 or data_base_rva < 0:
        return []

    # Parse the tree
    tree_nodes = read_tree(data, tree_offset, node_size, True, version)
    if not tree_nodes:
        return []

    # Check tree is within its section
    tree_section = find_section_for_raw(sections, tree_offset)
    if not tree_section:
        return []

    # Calculate span based on the max index found in the tree nodes
    max_index = 0
    for n in tree_nodes:
        if n['index'] > max_index:
            max_index = n['index']

    span = (max_index + 1) * node_size
    if tree_offset + span > tree_section['raw_ptr'] + tree_section['raw_size']:
        return []

    # Build node lookup by offset
    by_offset = {n['offset']: n for n in tree_nodes}

    files = []
    seen_files = set()

    def walk(node_offset, prefix=""):
        node = by_offset.get(node_offset)
        if not node:
            return False

        if node['flags'] == FLAG_DIR:
            # Directory node
            child_prefix = prefix
            if node_offset != tree_offset:
                # Root node's name is unused
                dir_name = read_name(data, name_base + node['name_offset'])
                if not dir_name:
                    # If directory node has null/invalid name, skip it gracefully
                    return True
                child_prefix = prefix + dir_name + "/"

            for i in range(node['children_count']):
                child_idx = node['first_child'] + i
                child_offset = tree_offset + child_idx * node_size
                walk(child_offset, child_prefix)
            return True

        # File node (FLAG_FILE or FLAG_FILE_COMP)
        name = read_name(data, name_base + node['name_offset'])

        if not name:
            # If name is null/corrupted, skip this file gracefully
            return True

        # For file nodes: node.value (at offset 10) is an offset into the data section
        # Not direct raw offset, but relative offset from data_base_rva
        rva = data_base_rva + node['value']
        raw_offset = rva_to_raw(sections, rva)

        if raw_offset < 0 or not in_range(data, raw_offset, 4):
            return False

        size = read_be32(data, raw_offset)
        section = find_section_for_raw(sections, raw_offset)

        if not section or not in_range(data, raw_offset + 4, size) or \
           raw_offset + 4 + size > section['raw_ptr'] + section['raw_size']:
            return False

        file_key = f"{name}:{raw_offset}"
        if file_key not in seen_files:
            seen_files.add(file_key)
            files.append({
                'name': name,
                'path': prefix + name,
                'entry_offset': raw_offset,
                'flags': node['flags'],
                'size': size,
                'compressed': node['flags'] == FLAG_FILE_COMP,
                'node_offset': node['offset'],
                'node_index': node['index'],
            })

        return True

    if not walk(tree_offset):
        return []

    return files


def read_file(data, file_info, limit=None):
    """
    Read and decompress a resource file.

    limit=None (default) reads any size. Pass an explicit byte cap only if you
    want to refuse huge payloads (e.g. for UI previews).
    """
    entry_offset = file_info['entry_offset']
    flags = file_info['flags']

    if limit is not None and limit <= 0:
        return None
    if not in_range(data, entry_offset, 4):
        return None

    # First 4 bytes: compressed size (or uncompressed size for uncompressed files)
    compressed_size = read_be32(data, entry_offset)

    if flags == FLAG_FILE:
        # Uncompressed: compressed_size is actual size
        if not in_range(data, entry_offset + 4, compressed_size):
            return None
        if limit is not None and compressed_size > limit:
            return None
        return data[entry_offset + 4:entry_offset + 4 + compressed_size]

    # Compressed file (FLAG_FILE_COMP)
    # Format: [compressed_size: 4 bytes] [uncompressed_size: 4 bytes] [compressed data]
    if compressed_size < 8 or not in_range(data, entry_offset + 8, compressed_size):
        return None

    uncompressed_size = read_be32(data, entry_offset + 4)
    compressed_data = data[entry_offset + 8:entry_offset + 8 + compressed_size]

    if limit is not None and uncompressed_size > limit:
        return None

    # Try zstd first if available
    if HAS_ZSTD:
        try:
            dctx = zstd.ZstdDecompressor()
            decompressed = dctx.decompress(compressed_data)
            return decompressed if len(decompressed) == uncompressed_size else None
        except Exception:
            pass

    # Try zlib as fallback
    try:
        decompressed = zlib.decompress(compressed_data)
        return decompressed if len(decompressed) == uncompressed_size else None
    except Exception:
        return None


def find_section_for_raw(sections, raw_offset):
    """Find PE section containing a raw file offset"""
    for sec in sections:
        if sec['raw_ptr'] <= raw_offset < sec['raw_ptr'] + sec['raw_size']:
            return sec
    return None


def rva_to_raw(sections, rva):
    """Convert RVA to raw file offset"""
    for sec in sections:
        if sec['va'] <= rva < sec['va'] + sec['virt_size']:
            return sec['raw_ptr'] + (rva - sec['va'])
    return -1


def get_pe_sections(pe):
    """Extract section info from pefile object"""
    sections = []
    for s in pe.sections:
        sections.append({
            'name': s.Name.decode('latin-1', errors='ignore').rstrip('\x00'),
            'va': s.VirtualAddress,
            'raw_ptr': s.PointerToRawData,
            'raw_size': s.SizeOfRawData,
            'virt_size': s.Misc_VirtualSize,
            'chars': s.Characteristics
        })
    return sections


def find_registered_pools(file_path):
    """
    Find all registered resource pools by analyzing qRegisterResourceData calls.
    Mirrors QtResourceRegistration.cpp logic.
    """
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    sections = get_pe_sections(pe)

    def rva_to_raw_local(rva):
        return rva_to_raw(sections, rva)

    # Find IAT slot for qRegisterResourceData
    target_iat_rva = None
    if hasattr(pe, 'DIRECTORY_ENTRY_IMPORT'):
        for entry in pe.DIRECTORY_ENTRY_IMPORT:
            dll_name = entry.dll.decode('latin-1', errors='ignore').lower()
            if 'qt6core' in dll_name or 'qt5core' in dll_name:
                for imp in entry.imports:
                    if imp.name and b'qRegisterResourceData' in imp.name:
                        target_iat_rva = imp.address - pe.OPTIONAL_HEADER.ImageBase

    if not target_iat_rva:
        return []

    # Find thunk jumps (FF 25 disp32) pointing to IAT
    thunks = []
    for sec in sections:
        if sec['chars'] & 0x20000000:  # Executable
            sec_data = data[sec['raw_ptr']:sec['raw_ptr'] + sec['raw_size']]
            for i in range(len(sec_data) - 6):
                if sec_data[i] == 0xFF and sec_data[i+1] == 0x25:
                    disp = struct.unpack("<i", sec_data[i+2:i+6])[0]
                    rva = sec['va'] + i
                    if rva + 6 + disp == target_iat_rva:
                        thunks.append(rva)

    # Find E8 calls to thunks
    calls = []
    for sec in sections:
        if sec['chars'] & 0x20000000:
            sec_data = data[sec['raw_ptr']:sec['raw_ptr'] + sec['raw_size']]
            for i in range(len(sec_data) - 5):
                if sec_data[i] == 0xE8:
                    disp = struct.unpack("<i", sec_data[i+1:i+5])[0]
                    call_rva = sec['va'] + i
                    if call_rva + 5 + disp in thunks:
                        calls.append(call_rva)

    # Parse arguments from each call site
    pools = []
    seen = set()

    for call_rva in calls:
        call_raw = rva_to_raw_local(call_rva)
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

            # mov ecx, imm32 (version)
            if chunk[p] == 0xB9 and p + 5 <= len(chunk):
                version = struct.unpack("<I", chunk[p+1:p+5])[0]
                p += 5
                continue

            # LEA instructions for arguments
            if p + 7 <= len(chunk):
                prefix = chunk[p:p+3]
                disp = struct.unpack("<i", chunk[p+3:p+7])[0]
                dest_rva = curr_rva + 7 + disp

                if prefix == b'\x48\x8D\x15':  # lea rdx, [rip+disp] -> tree
                    tree_rva = dest_rva
                    p += 7
                    continue
                elif prefix == b'\x4C\x8D\x05':  # lea r8, [rip+disp] -> names
                    names_rva = dest_rva
                    p += 7
                    continue
                elif prefix == b'\x4C\x8D\x0D':  # lea r9, [rip+disp] -> data
                    data_rva = dest_rva
                    p += 7
                    continue
            p += 1

        if version and tree_rva and names_rva and data_rva:
            tree_raw = rva_to_raw_local(tree_rva)
            names_raw = rva_to_raw_local(names_rva)
            data_raw = rva_to_raw_local(data_rva)

            if tree_raw >= 0 and names_raw >= 0 and data_raw >= 0:
                key = (tree_raw, names_raw, data_raw)
                if key not in seen:
                    seen.add(key)
                    pools.append({
                        'version': version,
                        'tree_raw': tree_raw,
                        'names_raw': names_raw,
                        'data_rva': data_rva,
                        'data_raw': data_raw,
                        'call_rva': call_rva,
                        'registered': True
                    })

    return pools


def extract_pool_resources(file_path, pool_info, output_dir):
    """
    Extract all resources from a pool and save to output_dir.
    """
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    sections = get_pe_sections(pe)

    def parse_val(v):
        if isinstance(v, str) and v.startswith('0x'):
            return int(v, 16)
        return v

    version = pool_info['version']
    tree_raw = parse_val(pool_info['tree_raw'])
    names_raw = parse_val(pool_info['names_raw'])
    data_raw = parse_val(pool_info['data_raw'])
    data_rva = parse_val(pool_info['data_rva'])

    node_size = STRIDE_V1 if version == 1 else STRIDE_V2_V3

    pool_link = {
        'found': True,
        'tree_offset': tree_raw,
        'name_base': names_raw,
        'data_base_rva': data_rva,
        'node_size': node_size,
        'version': version,
        'explicit_bases': True
    }

    files = files_in_pool(data, sections, pool_link)

    os.makedirs(output_dir, exist_ok=True)

    results = []
    for file_info in files:
        content = read_file(data, file_info)
        if content is None:
            # Try reading raw if decompress fails
            if file_info['flags'] == FLAG_FILE_COMP:
                entry_offset = file_info['entry_offset']
                size = file_info['size']
                if in_range(data, entry_offset + 4, size):
                    content = data[entry_offset + 4:entry_offset + 4 + size]

        if content is not None:
            # Sanitize filename
            safe_name = file_info['path'].replace('/', '_').replace('\\', '_')
            out_path = os.path.join(output_dir, safe_name)

            # Create subdirectories if needed
            os.makedirs(os.path.dirname(out_path), exist_ok=True)

            with open(out_path, 'wb') as f:
                f.write(content)

            results.append({
                'name': file_info['name'],
                'path': file_info['path'],
                'size': len(content),
                'compressed': file_info['compressed'],
                'output': out_path
            })

    return results


def find_qv4_units(data, source_names=None, identifiers=None):
    """
    Find QV4 compiled units (qv4cdata) matching given source names/identifiers.
    Optimized: C-speed magic search with a per-candidate validator.
    """
    matches = []

    def unit_matches(pos):
        if not in_range(data, pos, 248):
            return False

        size = read_le32(data, pos + 24)
        qt_version = read_le32(data, pos + 12)

        if size < 248 or not in_range(data, pos, size):
            return False

        qt_major = qt_version >> 16
        if qt_major not in (5, 6):
            return False

        count = read_le32(data, pos + 112)
        table = read_le32(data, pos + 116)
        source_idx = read_le32(data, pos + 236)

        if table < 248 or table + count * 4 > size:
            return False

        if not source_names and not identifiers:
            return True  # structurally valid unit, no filter requested — take it

        header = 24 if qt_major == 5 else 4

        def read_u16_string(str_offset):
            if str_offset < header or str_offset + header >= size:
                return None
            name_off = pos + str_offset + ((4 if header == 24 else 0))
            if name_off + 4 > pos + size:
                return None
            name_len = read_le32(data, name_off)
            if name_len <= 0 or name_len >= 4096:
                return None
            raw = data[pos + str_offset + header:pos + str_offset + header + name_len * 2]
            try:
                return raw.decode('utf-16le')
            except Exception:
                return None

        match = False

        if source_names and source_idx < count:
            str_offset = read_le32(data, pos + table + source_idx * 4)
            path = read_u16_string(str_offset)
            if path:
                file_name = path.replace('\\', '/').split('/')[-1]
                for src in source_names:
                    if file_name.lower() == src.lower():
                        match = True
                        break

        if not match and identifiers and count < 4096:
            strings = set()
            for i in range(count):
                str_offset = read_le32(data, pos + table + i * 4)
                text = read_u16_string(str_offset)
                if text:
                    strings.add(text)
            match = all(id in strings for id in identifiers)

        return match

    pos = data.find(QV4_MAGIC)
    while pos != -1:
        if unit_matches(pos):
            matches.append(pos)
        pos = data.find(QV4_MAGIC, pos + 1)

    return matches


def invalidate_qv4_units(data, source_names=None, identifiers=None):
    """
    Invalidate QV4 units in place by zeroing their version field.

    `data` must be a writable bytearray (the whole PE image). Returns the
    number of units invalidated. Raises TypeError on immutable bytes so a
    no-op can never be mistaken for a successful strip.
    """
    if not isinstance(data, (bytearray, memoryview)):
        raise TypeError('invalidate_qv4_units requires a writable bytearray — pass the PE image as one')

    changed = 0
    matches = find_qv4_units(data, source_names, identifiers)

    for pos in matches:
        if read_le32(data, pos + 8) != 0:
            write_le32(data, pos + 8, 0)
            changed += 1

    return changed


def parse_pools(file_path):
    """
    Parse all registered resource pools from a Qt binary.
    Returns list of pool info dicts (without extracting files).
    """
    return find_registered_pools(file_path)


def scan_resources(file_path):
    """
    Full scan of a Qt binary for registered resource pools.
    Returns list of pools with their extracted files.
    """
    pools = find_registered_pools(file_path)
    pe = pefile.PE(file_path)
    with open(file_path, "rb") as f:
        data = f.read()

    sections = get_pe_sections(pe)

    results = []
    for pool in pools:
        version = pool['version']
        tree_raw = pool['tree_raw']
        names_raw = pool['names_raw']
        data_raw = pool['data_raw']
        data_rva = pool['data_rva']

        node_size = STRIDE_V1 if version == 1 else STRIDE_V2_V3

        pool_link = {
            'found': True,
            'tree_offset': tree_raw,
            'name_base': names_raw,
            'data_base_rva': data_rva,
            'node_size': node_size,
            'version': version,
            'explicit_bases': True
        }

        files = files_in_pool(data, sections, pool_link)
        for f in files:
            f['pool_data_rva'] = data_rva
            f['node_size'] = node_size
            f['tree_offset'] = tree_raw
            f['name_base'] = names_raw
            f['version'] = version

        pool_result = {
            'version': version,
            'tree_raw': tree_raw,
            'names_raw': names_raw,
            'data_raw': data_raw,
            'data_rva': data_rva,
            'files': files
        }
        results.append(pool_result)

    return results


if __name__ == "__main__":
    import sys

    file_path = sys.argv[1] if len(sys.argv) > 1 else "D:/BlueStacks_msi5/HD-Player.exe"

    print(f"Scanning {file_path}...")
    results = scan_resources(file_path)

    print(f"\nFound {len(results)} resource pools:")
    for i, pool in enumerate(results):
        print(f"\n=== Pool {i+1} (Qt6 v{pool['version']}) ===")
        print(f"  Tree: {pool['tree_raw']}")
        print(f"  Names: {pool['names_raw']}")
        print(f"  Data: {pool['data_raw']} (RVA {pool['data_rva']})")
        print(f"  Files: {len(pool['files'])}")

        for f in pool['files'][:10]:
            comp = " (compressed)" if f['compressed'] else ""
            print(f"    {f['path']} - {f['size']} bytes{comp}")

        if len(pool['files']) > 10:
            print(f"    ... and {len(pool['files']) - 10} more")