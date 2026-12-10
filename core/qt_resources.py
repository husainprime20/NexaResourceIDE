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
import mmap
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
    """Decompress a raw codec stream used by the standalone qres parser."""
    if compression_type == COMP_NONE:
        return data
    elif compression_type == COMP_ZLIB:
        return zlib.decompress(data)
    elif compression_type == COMP_ZSTD:
        if not HAS_ZSTD:
            raise ImportError("zstandard required for qres zstd decompression")
        dctx = zstd.ZstdDecompressor()
        return dctx.decompress(data)
    else:
        raise ValueError(f"Unknown compression type: {compression_type}")


def qcompress_payload(data, level=9):
    """Return Qt's qCompress wire format: BE32 raw size + a zlib-wrapped stream.

    A Qt resource record stores this payload behind its own BE32 payload-size
    field. qUncompress() receives the complete payload, including this size
    prefix; writing only the zlib stream can look valid to a custom reader but
    is rejected by Qt's resource loader.
    """
    raw = bytes(data)
    if len(raw) > 0xffffffff:
        raise ValueError("Qt qCompress payload exceeds the 32-bit size field")
    return struct.pack(">I", len(raw)) + zlib.compress(raw, int(level))


def quncompress_payload(payload, limit=None):
    """Strict Python equivalent of Qt's qUncompress(QByteArray) for qCompress data."""
    payload = bytes(payload)
    if len(payload) < 6:
        return None
    expected = struct.unpack_from(">I", payload, 0)[0]
    if limit is not None and (limit <= 0 or expected > limit):
        return None
    try:
        result = zlib.decompress(payload[4:])
    except zlib.error:
        return None
    return result if len(result) == expected else None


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

    # The first word is the byte size of the complete Qt payload. For a
    # compressed resource that payload is qCompress() output: [BE32 raw size]
    # [zlib stream]. This is the format Qt's qUncompress() consumes.
    stored_size = read_be32(data, entry_offset)

    if flags == FLAG_FILE:
        if not in_range(data, entry_offset + 4, stored_size):
            return None
        if limit is not None and stored_size > limit:
            return None
        return data[entry_offset + 4:entry_offset + 4 + stored_size]

    if flags != FLAG_FILE_COMP or stored_size < 6 \
            or not in_range(data, entry_offset + 4, stored_size):
        return None

    payload = data[entry_offset + 4:entry_offset + 4 + stored_size]
    uncompressed_size = read_be32(payload, 0)
    if limit is not None and uncompressed_size > limit:
        return None

    # Standard Qt resource format. Keep the strict size check: a truncated or
    # custom-codec stream must never be reported as a successful patch.
    decompressed = quncompress_payload(payload, limit)
    if decompressed is not None:
        return decompressed

    # Compatibility-only reader for files written by older NexaResource IDE
    # builds. Those builds stored a raw zlib/zstd stream after the same length
    # word and counted its bytes without the four-byte qCompress size prefix.
    # Qt itself cannot load that legacy layout; new writes never use it.
    legacy_start = entry_offset + 8
    if not in_range(data, legacy_start, stored_size):
        return None
    legacy = data[legacy_start:legacy_start + stored_size]
    if HAS_ZSTD:
        try:
            result = zstd.ZstdDecompressor().decompress(legacy)
            if len(result) == uncompressed_size:
                return result
        except Exception:
            pass
    try:
        result = zlib.decompress(legacy)
        return result if len(result) == uncompressed_size else None
    except zlib.error:
        return None


def find_section_for_raw(sections, raw_offset):
    """Find PE section containing a raw file offset"""
    for sec in sections:
        if sec['raw_ptr'] <= raw_offset < sec['raw_ptr'] + sec['raw_size']:
            return sec
    return None


def rva_to_raw(sections, rva):
    """Convert an RVA only when its bytes are backed by raw PE section data."""
    for sec in sections:
        relative = rva - sec['va']
        if 0 <= relative < sec['raw_size']:
            return sec['raw_ptr'] + relative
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
    """Find Qt resource pools from QRC headers and real Qt registration calls.

    Mirrors the supplied QtResourceRegistration.cpp: Qt 5/6 PE32 x86 and
    PE32+ x64 are supported, and argument locations are validated before a
    pool is exposed to the editor.
    """
    pe = pefile.PE(file_path, fast_load=True)
    try:
        with open(file_path, "rb") as fh:
            data = fh.read()

        sections = get_pe_sections(pe)
        if not sections:
            return []
        image_base = int(pe.OPTIONAL_HEADER.ImageBase)
        plus = pe.OPTIONAL_HEADER.Magic == 0x20B and pe.FILE_HEADER.Machine == 0x8664
        x86 = pe.OPTIONAL_HEADER.Magic == 0x10B and pe.FILE_HEADER.Machine == 0x14C
        if not plus and not x86:
            # A QRC data header can still be parsed without code analysis.
            pass

        def raw_from_rva(rva, length=1):
            if rva < 0 or rva > 0xffffffff:
                return -1
            for section in sections:
                relative = rva - section['va']
                if (relative >= 0 and relative + length <= section['raw_size']
                        and in_range(data, section['raw_ptr'] + relative, length)):
                    return section['raw_ptr'] + relative
            return -1

        def rva_from_raw(offset):
            for section in sections:
                relative = offset - section['raw_ptr']
                if 0 <= relative < section['raw_size']:
                    return section['va'] + relative
            return -1

        pools = []
        seen = {}

        def add_pool(tree_rva, names_rva, data_rva, version, registered):
            stride = STRIDE_V1 if version == 1 else STRIDE_V2_V3
            tree_raw = raw_from_rva(tree_rva, stride)
            names_raw = raw_from_rva(names_rva, 6)
            data_raw = raw_from_rva(data_rva, 4)
            if (version not in (1, 2, 3) or tree_raw < 0 or names_raw < 0
                    or data_raw < 0 or read_be16(data, tree_raw + 4) != FLAG_DIR):
                return
            key = (tree_raw, names_raw, data_rva, version)
            if key in seen:
                pools[seen[key]]['registered'] |= bool(registered)
                return
            seen[key] = len(pools)
            pools.append({
                'version': int(version), 'tree_raw': tree_raw,
                'names_raw': names_raw, 'data_rva': int(data_rva),
                'data_raw': data_raw, 'registered': bool(registered),
            })

        # Binary rcc headers carry explicit relative offsets and are useful
        # even when qRegisterResourceData is statically linked or x86-specific.
        at = data.find(QRES_MAGIC)
        while at >= 0:
            if in_range(data, at, 20):
                version = read_be32(data, at + 4)
                base = rva_from_raw(at)
                if version in (1, 2, 3) and base >= 0:
                    add_pool(base + read_be32(data, at + 8),
                             base + read_be32(data, at + 16),
                             base + read_be32(data, at + 12), version, False)
            at = data.find(QRES_MAGIC, at + len(QRES_MAGIC))

        # Resolve qRegisterResourceData from the raw PE import directory. This
        # mirrors the native customizer and handles PE32 builds whose thunk
        # entries are stored as VAs as well as standard RVA-based imports.
        register_iat = set()
        nt_off = pe.NT_HEADERS.get_file_offset()
        opt_off = nt_off + 24
        dir_start = 112 if plus else 96
        count_off = 108 if plus else 92
        if (pe.FILE_HEADER.SizeOfOptionalHeader >= dir_start + 16
                and in_range(data, opt_off + count_off, 4)):
            directory_count = min(read_le32(data, opt_off + count_off), 16)
            if directory_count > 1:
                import_rva = read_le32(data, opt_off + dir_start + 8)
                import_size = read_le32(data, opt_off + dir_start + 12)
                import_raw = raw_from_rva(import_rva, 20) if import_rva else -1
                thunk_size = 8 if plus else 4
                if import_raw >= 0:
                    for desc_index in range(min(import_size // 20, 4096)):
                        desc = import_raw + desc_index * 20
                        if not in_range(data, desc, 20):
                            break
                        lookup_rva = read_le32(data, desc)
                        iat_rva = read_le32(data, desc + 16)
                        if not lookup_rva and not iat_rva and not read_le32(data, desc + 12):
                            break
                        if not lookup_rva:
                            lookup_rva = iat_rva
                        if not lookup_rva or not iat_rva:
                            continue
                        for index in range(65536):
                            thunk_raw = raw_from_rva(lookup_rva + index * thunk_size, thunk_size)
                            if thunk_raw < 0:
                                break
                            value = (read_le64(data, thunk_raw) if plus
                                     else read_le32(data, thunk_raw))
                            if value == 0:
                                break
                            ordinal_bit = (1 << 63) if plus else 0x80000000
                            if value & ordinal_bit:
                                continue
                            if x86 and value >= image_base:
                                name_rva = value - image_base
                            else:
                                name_rva = value
                            name_raw = raw_from_rva(name_rva + 2, 1)
                            if name_raw < 0 and x86 and value < image_base:
                                # A normal PE32 import table stores an RVA;
                                # some BlueStacks/custom builds store a VA.
                                name_raw = raw_from_rva(value + 2, 1)
                            if name_raw < 0:
                                continue
                            name_end = data.find(b'\0', name_raw, min(len(data), name_raw + 513))
                            if name_end < 0:
                                continue
                            symbol = data[name_raw:name_end]
                            if b'qRegisterResourceData' in symbol:
                                register_iat.add(iat_rva + index * thunk_size)

        # Fall back to pefile's decoded import table when available.
        for descriptor in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', []):
            for imported in descriptor.imports:
                name = imported.name or b''
                if b'qRegisterResourceData' not in name:
                    continue
                address = int(imported.address)
                iat_rva = address - image_base if address >= image_base else address
                if 0 <= iat_rva <= 0xffffffff:
                    register_iat.add(iat_rva)

        if register_iat and (plus or x86):
            for section in sections:
                if not (section['chars'] & 0x20000000):
                    continue
                begin = section['raw_ptr']
                end = min(len(data), begin + section['raw_size'])
                for call in range(begin + (26 if plus else 6), max(begin, end - 5)):
                    call_rva = section['va'] + call - begin
                    iat_rva = -1
                    op = data[call:call + 2]
                    if op == b'\xff\x15':
                        iat_rva = (call_rva + 6 + struct.unpack_from('<i', data, call + 2)[0]
                                   if plus else struct.unpack_from('<I', data, call + 2)[0] - image_base)
                    elif plus and op == b'\xff\x25':
                        iat_rva = call_rva + 6 + struct.unpack_from('<i', data, call + 2)[0]
                    elif plus and data[call] in (0xE8, 0xE9):
                        thunk_rva = call_rva + 5 + struct.unpack_from('<i', data, call + 1)[0]
                        thunk = raw_from_rva(thunk_rva, 6)
                        if thunk >= 0 and data[thunk:thunk + 2] == b'\xff\x25':
                            iat_rva = thunk_rva + 6 + struct.unpack_from('<i', data, thunk + 2)[0]
                    if iat_rva not in register_iat:
                        continue

                    if x86:
                        # MSVC pushes args right-to-left. Walking backward
                        # from the call yields version, tree, names, data.
                        earliest = max(call - 20, begin)
                        cursor = call
                        args = []
                        while len(args) < 4:
                            if cursor - 5 >= earliest and data[cursor - 5] == 0x68:
                                args.append(struct.unpack_from('<I', data, cursor - 4)[0])
                                cursor -= 5
                            elif cursor - 2 >= earliest and data[cursor - 2] == 0x6A:
                                value = data[cursor - 1]
                                args.append(value - 256 if value >= 128 else value)
                                cursor -= 2
                            else:
                                break
                        if len(args) != 4:
                            continue
                        version = int(args[0])
                        if version not in (1, 2, 3):
                            continue
                        values = []
                        for address in args[1:]:
                            if address < image_base:
                                values = []
                                break
                            values.append(address - image_base)
                        if len(values) == 3:
                            add_pool(values[0], values[1], values[2], version, True)
                        continue

                    # Four contiguous x64 argument setup instructions before the
                    # import call: ECX=version, RDX=tree, R8=names, R9=data.
                    cursor = call - 26
                    version = 0
                    tree_rva = names_rva = data_rva = -1
                    count = 0
                    while cursor < call:
                        if cursor + 5 <= call and data[cursor] == 0xB9 and not version:
                            version = struct.unpack_from('<I', data, cursor + 1)[0]
                            cursor += 5
                        elif cursor + 7 <= call and data[cursor + 1] == 0x8D:
                            pointer = (section['va'] + cursor + 7 - begin
                                       + struct.unpack_from('<i', data, cursor + 3)[0])
                            instruction = data[cursor:cursor + 3]
                            if instruction == b'\x48\x8d\x15' and tree_rva < 0:
                                tree_rva = pointer
                            elif instruction == b'\x4c\x8d\x05' and names_rva < 0:
                                names_rva = pointer
                            elif instruction == b'\x4c\x8d\x0d' and data_rva < 0:
                                data_rva = pointer
                            else:
                                break
                            cursor += 7
                        else:
                            break
                        count += 1
                    if cursor == call and count == 4 and version in (1, 2, 3):
                        add_pool(tree_rva, names_rva, data_rva, version, True)

        return pools
    finally:
        pe.close()

def extract_pool_resources(file_path, pool_info, output_dir):
    """
    Extract all resources from a pool and save to output_dir.
    """
    with open(file_path, "rb") as f:
        data = f.read()

    # Parse the already-loaded bytes instead of memory-mapping the executable.
    # A file-backed pefile.PE keeps its mmap alive until close(); leaving that
    # handle open prevents Windows from removing or replacing the target image.
    pe = pefile.PE(data=data, fast_load=True)
    try:
        sections = get_pe_sections(pe)
    finally:
        pe.close()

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


def qml_runtime_identifiers(source_names):
    """Distinctive IDs used by BlueStacks Qt 5 units with an empty source index."""
    identifiers = []
    by_leaf = {str(name).replace('\\', '/').rsplit('/', 1)[-1].lower()
               for name in (source_names or [])}
    table = {
        'uisettingswindow.qml': ('iSettingsWindowShadowContainer', 'fChangeSelectedSetting'),
        'plrsidebar.qml': ('fGetMacroBtnEnabled', 'fHandleInstallApkBtnClicked'),
        'plrtopbar.qml': ('fOpenHamburgerPopup', 'fReloadTopbarElements'),
        'plrnotificationbarwindow.qml': ('iNotificationBarLayout', 'iNotificationAnimation'),
        'uibutton.qml': ('defaultComp', 'gradientBorderComp'),
        'plraboutsetting.qml': ('aboutSettings', 'Important links',
                                'About and other info', 'iSupportEmailText'),
    }
    for leaf in by_leaf:
        if leaf in table:
            identifiers.extend(table[leaf])
        else:
            stem = leaf.rsplit('.', 1)[0]
            if len(stem) >= 6:
                identifiers.append(stem)
    return list(dict.fromkeys(identifiers))


def _pool_context(data, file_info):
    """Resolve the validated tree/sections for one scanned resource record."""
    required = ('tree_offset', 'name_base', 'pool_data_rva')
    if not all(key in file_info and file_info[key] is not None for key in required):
        return None, [], []
    try:
        pe = pefile.PE(data=bytes(data), fast_load=True)
        sections = get_pe_sections(pe)
        pe.close()
    except Exception:
        return None, [], []
    link = {
        'found': True, 'explicit_bases': True,
        'tree_offset': int(file_info['tree_offset']),
        'name_base': int(file_info['name_base']),
        'data_base_rva': int(file_info['pool_data_rva']),
        'node_size': int(file_info.get('node_size', STRIDE_V2_V3)),
        'version': int(file_info.get('version', 3)),
    }
    files = files_in_pool(data, sections, link)
    return link, sections, files


def pool_alias_node_offsets(data, file_info):
    """Return all tree nodes that address the selected resource record."""
    link, sections, files = _pool_context(data, file_info)
    target_entry = int(file_info.get('entry_offset', -1))
    offsets = {int(f['node_offset']) for f in files
               if int(f.get('entry_offset', -2)) == target_entry
               and f.get('node_offset') is not None}
    if link:
        try:
            nodes = read_tree(data, link['tree_offset'], link['node_size'], True,
                              link['version'])
        except Exception:
            nodes = []
        for node in nodes:
            if node['flags'] == FLAG_DIR:
                continue
            rva = link['data_base_rva'] + node['value']
            raw = rva_to_raw(sections, rva)
            if raw == target_entry:
                offsets.add(int(node['offset']))
    if not offsets and file_info.get('node_offset') is not None:
        offsets.add(int(file_info['node_offset']))
    return sorted(offsets)


def prepare_resource_runtime(data, file_info):
    """Make a patched QML/JS source win in the actual Qt runtime.

    Qt can prefer its embedded ``.qmlc``/``.jsc`` unit, an on-disk QML cache,
    or an older resource timestamp over the edited source. The reference
    customizer handles all three. Mirror that here before committing any PE:
    refresh every alias node timestamp, invalidate a sibling compiled resource,
    and disable any matching raw QV4 units. A failure aborts the write.

    Returns a report with ``ok``, ``error``, source identities, and changed
    embedded cache paths. Non-QML/JS resources are a successful no-op.
    """
    if not isinstance(data, bytearray):
        return {'ok': False, 'error': 'runtime cache update requires a writable image'}
    source_path = (file_info.get('path') or file_info.get('name') or '').replace('\\', '/')
    leaf = source_path.rsplit('/', 1)[-1]
    if not leaf.lower().endswith(('.qml', '.js', '.mjs')):
        return {'ok': True, 'source_names': [], 'identifiers': [],
                'changed_resources': [], 'timestamps': 0, 'embedded_units': 0, 'raw_units': 0}

    link, sections, pool_files = _pool_context(data, file_info)
    target_entry = int(file_info.get('entry_offset', -1))
    source_files = [f for f in pool_files if int(f.get('entry_offset', -2)) == target_entry]
    if not source_files:
        source_files = [f for f in pool_files
                        if (f.get('path') or '').replace('\\', '/').lower() == source_path.lower()]
    if not source_files and file_info.get('node_offset') is not None:
        source_files = [{'name': leaf, 'path': source_path,
                         'entry_offset': target_entry,
                         'node_offset': int(file_info['node_offset'])}]

    source_names = list(dict.fromkeys(
        (f.get('name') or (f.get('path') or '').rsplit('/', 1)[-1])
        for f in source_files if f.get('name') or f.get('path')
    )) or [leaf]
    source_paths = list(dict.fromkeys((f.get('path') or f.get('name') or source_path)
                                      for f in source_files)) or [source_path]
    identifiers = qml_runtime_identifiers(source_names)
    changed_resources = []
    timestamp_count = 0
    embedded_count = 0
    raw_count = 0

    # A qres v2/v3 tree's BE64 mtime participates in Qt's source/cache
    # identity. Bump every alias node that points at this exact resource.
    if link and link['node_size'] == STRIDE_V2_V3:
        node_offsets = pool_alias_node_offsets(data, file_info)
        for node_off in node_offsets:
            if not in_range(data, node_off + 14, 8):
                return {'ok': False, 'error': 'QML resource timestamp field is outside the image'}
            old_time = read_be64(data, node_off + 14)
            if old_time == 0xffffffffffffffff:
                return {'ok': False, 'error': 'QML resource timestamp cannot be advanced safely'}
            write_be64(data, node_off + 14, old_time + 1)
            timestamp_count += 1

    # Find only compiled siblings corresponding to the target source, not every
    # resource whose leaf happens to end in "c".
    expected_cache_paths = {path.lower() + 'c' for path in source_paths}
    cache_files = [f for f in pool_files
                   if (f.get('path') or f.get('name') or '').replace('\\', '/').lower()
                   in expected_cache_paths]
    if not cache_files and pool_files:
        expected_leaves = {name.lower() + 'c' for name in source_names}
        leaf_matches = [f for f in pool_files
                        if (f.get('name') or '').lower() in expected_leaves]
        if len(leaf_matches) == 1:
            cache_files = leaf_matches

    for cache in cache_files:
        flags = int(cache.get('flags', FLAG_FILE))
        if flags not in (FLAG_FILE, FLAG_FILE_COMP):
            return {'ok': False, 'error': f"Unsupported compression flags on embedded cache {cache.get('path') or cache.get('name')}"}
        unit = read_file(data, cache)
        if unit is None:
            return {'ok': False, 'error': f"Cannot decode embedded QML cache {cache.get('path') or cache.get('name')} as a Qt resource"}
        if len(unit) < 28 or not unit.startswith(QV4_MAGIC):
            continue
        unit_size = read_le32(unit, 24)
        if unit_size < 28 or unit_size > len(unit):
            continue
        if read_le32(unit, 8) == 0:
            continue
        changed_unit = bytearray(unit)
        write_le32(changed_unit, 8, 0)
        if flags == FLAG_FILE_COMP:
            replacement = qcompress_payload(changed_unit, 9)
        else:
            replacement = bytes(changed_unit)
        entry = int(cache.get('entry_offset', -1))
        if not in_range(data, entry, 4):
            return {'ok': False, 'error': 'Embedded QML cache record is outside the image'}
        old_stored = read_be32(data, entry)
        if not in_range(data, entry + 4, old_stored):
            return {'ok': False, 'error': 'Embedded QML cache payload is truncated'}
        if len(replacement) > old_stored:
            return {'ok': False, 'error': f"Invalidated cache {cache.get('path') or cache.get('name')} needs {len(replacement):,} bytes but its mapped record holds {old_stored:,}; no file was written"}
        write_be32(data, entry, len(replacement))
        data[entry + 4:entry + 4 + len(replacement)] = replacement
        tail = old_stored - len(replacement)
        if tail:
            data[entry + 4 + len(replacement):entry + 4 + old_stored] = b'\0' * tail
        changed_resources.append(cache.get('path') or cache.get('name') or '')
        embedded_count += 1

    # QV4 units sometimes appear as raw image data instead of an rcc sibling.
    # Invalidate only units identified by source file or distinctive unit IDs.
    before_versions = []
    raw_matches = find_qv4_units(data, source_names, identifiers)
    for pos in raw_matches:
        if in_range(data, pos + 8, 4) and read_le32(data, pos + 8) != 0:
            before_versions.append(pos)
            write_le32(data, pos + 8, 0)
            raw_count += 1
    for pos in find_qv4_units(data, source_names, identifiers):
        if read_le32(data, pos + 8) != 0:
            return {'ok': False, 'error': 'A matching embedded QV4 unit remains active; source patch was not committed'}

    return {'ok': True, 'source_names': source_names, 'identifiers': identifiers,
            'changed_resources': list(dict.fromkeys(changed_resources)),
            'timestamps': timestamp_count, 'embedded_units': embedded_count,
            'raw_units': raw_count}


def _qmlcache_roots(exe_path):
    """Find bounded, player-owned qmlcache directories without following links."""
    exe_dir = os.path.abspath(os.path.dirname(exe_path))
    roots = [
        os.path.join(exe_dir, 'cache', 'qmlcache'),
        os.path.join(exe_dir, 'qmlcache'),
        os.path.join(exe_dir, 'cache', 'qml'),
        os.path.normpath(os.path.join(exe_dir, '..', 'cache', 'qmlcache')),
    ]
    try:
        is_temp_fixture = os.path.commonpath([exe_dir, os.path.abspath(__import__('tempfile').gettempdir())]).lower() == os.path.abspath(__import__('tempfile').gettempdir()).lower()
    except (ValueError, OSError):
        is_temp_fixture = False
    if is_temp_fixture:
        return list(dict.fromkeys(roots))

    bases = [os.environ.get(name, '') for name in
             ('LOCALAPPDATA', 'APPDATA', 'ProgramData', 'XDG_CACHE_HOME', 'XDG_DATA_HOME')]
    owners = ('bluestacks', 'msi', 'hd-player', 'hdplayer', 'now.gg')
    visited = 0
    for base in filter(None, bases):
        if not os.path.isdir(base):
            continue
        try:
            children = os.listdir(base)
        except OSError:
            continue
        for child in children:
            folder = os.path.join(base, child)
            lower = child.lower()
            if not os.path.isdir(folder) or not any(token in lower for token in owners):
                continue
            for current, dirs, _files in os.walk(folder, topdown=True, followlinks=False):
                depth = os.path.relpath(current, folder).count(os.sep) + (0 if current == folder else 1)
                dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(current, d))
                           and d.lower() not in ('engine', 'logs', 'sharedfolder', 'bstsharedfolder')]
                visited += 1
                if visited > 512:
                    return list(dict.fromkeys(roots))
                if depth > 3:
                    dirs[:] = []
                    continue
                for d in list(dirs):
                    if d.lower() == 'qmlcache':
                        roots.append(os.path.join(current, d))
                        dirs.remove(d)
    return list(dict.fromkeys(roots))


def _safe_cache_path(path):
    current = os.path.abspath(path)
    while True:
        if os.path.islink(current):
            return False
        parent = os.path.dirname(current)
        if parent == current:
            return True
        current = parent


def clear_source_qml_cache(exe_path, source_names, identifiers=None):
    """Delete only identified QV4 units in qmlcache folders for these sources."""
    source_names = list(source_names or [])
    if not exe_path or not source_names:
        return 0
    identifiers = list(identifiers or qml_runtime_identifiers(source_names))
    removed = 0
    budget = 4096
    extensions = {'.qmlc', '.jsc', '.mjsc'}
    for root in _qmlcache_roots(exe_path):
        if budget <= 0 or not os.path.isdir(root) or not _safe_cache_path(root):
            continue
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
            depth = os.path.relpath(current, root).count(os.sep)
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(current, d))]
            if depth >= 8:
                dirs[:] = []
            for filename in files:
                if budget <= 0:
                    break
                budget -= 1
                path = os.path.join(current, filename)
                if os.path.splitext(filename)[1].lower() not in extensions or os.path.islink(path):
                    continue
                try:
                    size = os.path.getsize(path)
                    if size < 248:
                        continue
                    # mmap scans even very large cache units without a hard
                    # byte ceiling or duplicating the whole file in memory.
                    matched = False
                    with open(path, 'rb') as fh:
                        with mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as unit:
                            matched = (unit[:len(QV4_MAGIC)] == QV4_MAGIC
                                       and bool(find_qv4_units(unit, source_names, identifiers)))
                    if not matched:
                        continue
                    os.remove(path)
                    removed += 1
                except (OSError, ValueError, OverflowError):
                    continue
            if budget <= 0:
                break
    return removed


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
    with open(file_path, "rb") as f:
        data = f.read()

    # The resource bytes are already in memory; do not leave pefile's mmap of
    # the executable open on Windows, where it can block a later atomic patch.
    pe = pefile.PE(data=data, fast_load=True)
    try:
        sections = get_pe_sections(pe)
    finally:
        pe.close()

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