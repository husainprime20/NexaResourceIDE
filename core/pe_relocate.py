"""
NexaResource IDE — payload relocation for oversized resource edits.

A Qt resource slot has a hard ceiling: the qres reader locates a file's
payload via an RVA offset stored in a 22-byte (v2/v3) or 14-byte (v1) tree
node — `data_base_rva + node.value`. In-place patching can never exceed the
slot that Qt shipped. This module lifts that ceiling by *appending a new
PE storage and pointing every alias node at it. Two strategies are tried:

  1. Build a replacement record ([be32 size][payload], with a qCompress
     envelope for compressed resources).
  2. Prefer a new `.nres0` section when another header fits in verified zero
     header slack; append its raw bytes after the existing image so no existing
     raw offsets move.
  3. If headers have no room, grow the section containing the resource pool:
     insert the payload at that section's raw end and adjust later raw offsets,
     the security-directory file offset, and IMAGE_DEBUG_DIRECTORY pointers.
     Unknown non-zero overlays or virtual-section overlaps are refused.
  4. Rewrite all alias nodes' `value` fields to the relocated RVA.
  5. Re-parse EVERY file in the pool and verify the edit, matching aliases,
     cache invalidations, and byte-identity of unrelated resources.
  6. Keep the first `.bak` and atomically replace the target; verify the exact
     on-disk result. A locked target is left unchanged; no unvalidated
     reboot-time replacement is queued.

All PE structure edits are minimal, local, and guarded; if any invariant
fails we raise RelocationError and the caller leaves the file alone.
"""

import io
import os
import shutil
import struct

import pefile

from core.qt_resources import (
    FLAG_FILE, FLAG_FILE_COMP, files_in_pool, get_pe_sections, read_be32,
    read_le32, read_file,
)
from core import pe_writer, qt_resources

SECTION_NAME = b'.nres0'
CHARACTERISTICS = 0x40000040  # IMAGE_SCN_CNT_INITIALIZED_DATA | IMAGE_SCN_MEM_READ


class RelocationError(Exception):
    pass


def _align(value, alignment):
    if alignment <= 0:
        return value
    return (value + alignment - 1) & ~(alignment - 1)


def build_relocated_image(data, file_info, new_content):
    # returns (image, updated_file_info, description)
    """
    Pure function: (image_bytes, updated_file_info) for the patched image,
    or raises RelocationError. Exposed for testing.
    """
    STRATEGY = f"new section {SECTION_NAME.decode()}"
    if file_info.get('flags') not in (FLAG_FILE, FLAG_FILE_COMP):
        raise RelocationError(f"resource flags {file_info.get('flags')} cannot be relocated")

    image = bytes(data)
    pe = None
    try:
        pe = pefile.PE(data=io.BytesIO(image).getvalue())
        nt_off = pe.NT_HEADERS.get_file_offset()
        opt = pe.OPTIONAL_HEADER
        size_of_opt = pe.FILE_HEADER.SizeOfOptionalHeader
        nsections = pe.FILE_HEADER.NumberOfSections
        sec_table = nt_off + 4 + 20 + size_of_opt
        sec_table_end = sec_table + nsections * 40
        headers_end = opt.SizeOfHeaders
        sections = get_pe_sections(pe)
        sec_align = opt.SectionAlignment
        file_align = opt.FileAlignment
        if (file_align < 0x200 or file_align > 0x10000
                or file_align & (file_align - 1) or sec_align < file_align
                or sec_align & (sec_align - 1)):
            raise RelocationError('unsupported PE alignment; section relocation is unsafe')
        if nsections >= 96:
            raise RelocationError('PE section count is at the Windows loader limit')
    except RelocationError:
        if pe is not None:
            pe.close()
        raise
    except Exception as exc:
        if pe is not None:
            pe.close()
        raise RelocationError(f"cannot parse PE structure: {exc}")
    else:
        pe.close()

    # ── payload bytes (same slot format, best-fit compression) ──
    flags = file_info['flags']
    new_content = bytes(new_content)
    if len(new_content) > 0xffffffff:
        raise RelocationError('Qt resource uncompressed-size field is limited to 32 bits')
    if flags == FLAG_FILE_COMP:
        best_name, best = min(pe_writer._fit_candidates(new_content), key=lambda x: len(x[1]))
        if len(best) > 0xffffffff:
            raise RelocationError('Qt compressed payload exceeds its 32-bit stored-size field')
        # Outer size counts the complete Qt qCompress payload, including its
        # inner BE32 uncompressed-size prefix.
        payload = struct.pack(">I", len(best)) + best
        comp_desc = best_name
    else:
        payload = struct.pack(">I", len(new_content)) + new_content
        comp_desc = "stored"

    if len(payload) > 0xffffffff:
        raise RelocationError('Qt resource record exceeds its 32-bit stored-size field')

    end_va = max(s['va'] + max(s['virt_size'], s['raw_size']) for s in sections)
    end_raw = max(s['raw_ptr'] + s['raw_size'] for s in sections)

    new_va = _align(end_va, sec_align)
    new_raw = _align(max(end_raw, len(image)), file_align)
    payload_vsize = len(payload)
    payload_rawsize = _align(payload_vsize, file_align)
    if (new_va > 0xffffffff or new_raw > 0xffffffff
            or payload_rawsize > 0xffffffff
            or new_va + max(payload_vsize, payload_rawsize) > 0x100000000):
        raise RelocationError('new PE section exceeds 32-bit RVA/file-offset fields')

    # ── room for one more section header? ────────────────────────
    if sec_table_end + 40 > headers_end:
        # allow growth into the zero padding before the first raw section
        first_raw = min((s['raw_ptr'] for s in sections if s['raw_size']), default=len(image))
        if sec_table_end + 40 > first_raw:
            raise RelocationError("no room in PE headers for an additional section")
        gap = image[sec_table_end:first_raw]
        if gap.strip(b'\x00'):
            raise RelocationError("headers area is not zero-padded — refusing to extend the section table")

    # ── build new image ──────────────────────────────────────────
    grown = bytearray(image)
    if len(grown) < new_raw:
        grown += b'\x00' * (new_raw - len(grown))
    grown = grown[:new_raw] + payload + b'\x00' * (payload_rawsize - len(payload))

    # new section header
    sec_header = (
        SECTION_NAME.ljust(8, b'\x00') +
        struct.pack('<I', payload_vsize) +
        struct.pack('<I', new_va) +
        struct.pack('<I', payload_rawsize) +
        struct.pack('<I', new_raw) +
        b'\x00' * 12 +
        struct.pack('<I', CHARACTERISTICS)
    )
    grown[sec_table_end:sec_table_end + 40] = sec_header

    # COFF header: section count +1
    struct.pack_into('<H', grown, nt_off + 4 + 2, nsections + 1)
    # Optional header: add initialized-data bytes, cover the complete mapped
    # section in SizeOfImage, and clear the stale checksum.
    opt_off = nt_off + 4 + 20
    initialized = struct.unpack_from('<I', grown, opt_off + 8)[0]
    if initialized + payload_rawsize > 0xffffffff:
        raise RelocationError('SizeOfInitializedData overflows PE field')
    struct.pack_into('<I', grown, opt_off + 8, initialized + payload_rawsize)
    image_size = _align(new_va + max(payload_vsize, payload_rawsize), sec_align)
    if image_size > 0xffffffff:
        raise RelocationError('SizeOfImage overflows PE field')
    struct.pack_into('<I', grown, opt_off + 56, image_size)
    struct.pack_into('<I', grown, opt_off + 64, 0)

    # ── repoint the resource node at the new payload ─────────────
    node_off = file_info.get('node_offset')
    data_rva = file_info.get('pool_data_rva')
    if node_off is None or data_rva is None:
        raise RelocationError("resource node location not recorded — cannot relocate")
    value = new_va - data_rva
    if not (0 <= value < 0xFFFFFFFF):
        raise RelocationError("new section is too far from the resource data base")
    node_offsets = qt_resources.pool_alias_node_offsets(image, file_info) or [int(node_off)]
    for alias_node in node_offsets:
        if alias_node < 0 or alias_node + 14 > len(grown):
            raise RelocationError("resource alias node is outside the PE image")
        struct.pack_into('>I', grown, alias_node + 10, value)

    new_info = dict(file_info)
    new_info['entry_offset'] = new_raw
    new_info['node_offset'] = int(node_off)
    new_info['node_offsets'] = list(node_offsets)
    new_info['size'] = len(payload)
    new_info['relocated'] = True

    # ── verify the WHOLE pool against the new image ──────────────
    _verify_whole_pool(bytes(grown), image, new_info, data_rva, new_content,
                       original_file_info=file_info)

    return bytes(grown), new_info, STRATEGY, comp_desc


def _verify_whole_pool(image, original, file_info, data_rva, new_content,
                       changed_resources=(), original_file_info=None):
    """
    Re-parse the patched image with pefile (never trust our own section
    bookkeeping) and confirm: (a) the PE loads, (b) every untouched resource
    reads back byte-identical, (c) the patched resource reads back exactly
    as the edit. Raises RelocationError on any mismatch.
    """
    try:
        pe = pefile.PE(data=io.BytesIO(image).getvalue())
    except Exception as exc:
        raise RelocationError(f"patched image does not parse as PE: {exc}")
    sections2 = get_pe_sections(pe)
    max_end = max((s['va'] + max(s['virt_size'], s['raw_size'])
                   for s in sections2), default=0)
    if max_end > pe.OPTIONAL_HEADER.SizeOfImage:
        pe.close()
        raise RelocationError("SizeOfImage does not cover the patched sections — image discarded")
    pe.close()
    pool_link = {
        'found': True,
        'tree_offset': file_info.get('tree_offset', 0),
        'name_base': file_info.get('name_base', 0),
        'data_base_rva': data_rva,
        'node_size': file_info.get('node_size', 22),
        'version': file_info.get('version', 3),
        'explicit_bases': True,
    }
    files = files_in_pool(image, sections2, pool_link)
    if not files:
        raise RelocationError("re-scan of the patched pool failed — image discarded")

    old_info = original_file_info or file_info
    changed_resources = {str(p).replace('\\', '/').lower() for p in changed_resources}
    try:
        old_pe = pefile.PE(data=io.BytesIO(original).getvalue())
        old_sections = get_pe_sections(old_pe)
        old_pe.close()
    except Exception as exc:
        raise RelocationError(f"original PE cannot be re-parsed for pool verification: {exc}")
    old_link = {
        'found': True,
        'tree_offset': old_info.get('tree_offset', 0),
        'name_base': old_info.get('name_base', 0),
        'data_base_rva': old_info.get('pool_data_rva', data_rva),
        'node_size': old_info.get('node_size', 22),
        'version': old_info.get('version', 3),
        'explicit_bases': True,
    }
    old_files = files_in_pool(original, old_sections, old_link)
    old_by_path = {}
    changed_entries = set()
    for old_file in old_files:
        old_path = str(old_file.get('path') or old_file.get('name') or '')
        old_by_path.setdefault(old_path, old_file)
        if old_path.replace('\\', '/').lower() in changed_resources:
            changed_entries.add(int(old_file.get('entry_offset', -1)))
    changed_aliases = {
        str(old_file.get('path') or old_file.get('name') or '').replace('\\', '/').lower()
        for old_file in old_files
        if int(old_file.get('entry_offset', -2)) in changed_entries
    }

    target_path = file_info.get('path') or file_info.get('name')
    target_entry = int(old_info.get('entry_offset', -1))
    target_aliases = {str(target_path)}
    for old_file in old_files:
        if int(old_file.get('entry_offset', -2)) == target_entry:
            target_aliases.add(str(old_file.get('path') or old_file.get('name') or ''))
    target_seen = False
    for f in files:
        content = read_file(image, f)
        path = str(f.get('path') or f.get('name') or '')
        if path in target_aliases:
            target_seen |= path == target_path
            if content != new_content:
                raise RelocationError(f"patched resource alias {path} did not read back — image discarded")
        elif path.replace('\\', '/').lower() in changed_aliases:
            # The only permitted sibling changes are the matching compiled
            # QML units; they must now carry an invalid format version.
            if (content is None or len(content) < 28 or
                    not content.startswith(b'qv4cdata') or read_le32(content, 8) != 0):
                raise RelocationError(f"invalidated cache {path} failed round-trip verification")
        else:
            old_file = old_by_path.get(path)
            if old_file is None:
                raise RelocationError(f"resource {path} is missing from the original pool")
            original_content = read_file(original, old_file)
            if content != original_content:
                raise RelocationError(f"resource {path} changed unexpectedly — image discarded")
    if not target_seen:
        raise RelocationError("patched resource is missing from the re-scanned pool")



def grow_section_image(data, file_info, new_content):
    """
    Fallback for binaries whose headers have zero room for another section
    header: GROW the section that contains the pool's payload. The payload
    is inserted at the end of that section's raw data; SizeOfRawData grows by
    FileAlignment steps, VirtualSize grows by the exact payload length, and
    every later section's raw offset shifts by the same amount. The
    Authenticode certificate table (the only data directory that stores a
    file offset rather than an RVA) is shifted too when it lies beyond the
    insertion point. ImageBase-relative RVAs never move, so the pool's
    offset-from-data-base node values stay valid for every untouched file.
    Returns (image_bytes, updated_file_info, strategy, compression) or raises RelocationError.
    """
    STRATEGY = "grown section containing the payload"
    if file_info.get('flags') not in (FLAG_FILE, FLAG_FILE_COMP):
        raise RelocationError(f"resource flags {file_info.get('flags')} cannot be relocated")

    image = bytes(data)
    pe = None
    try:
        pe = pefile.PE(data=io.BytesIO(image).getvalue())
        nt_off = pe.NT_HEADERS.get_file_offset()
        opt = pe.OPTIONAL_HEADER
        is_pe32_plus = (opt.Magic == 0x20B)
        size_of_opt = pe.FILE_HEADER.SizeOfOptionalHeader
        sec_table = nt_off + 4 + 20 + size_of_opt
        sec_align = opt.SectionAlignment
        file_align = opt.FileAlignment
        nsections = pe.FILE_HEADER.NumberOfSections
        num_rva_sizes = getattr(opt, 'NumberOfRvaAndSizes', 16)
        # Security directory (index 4) is the only standard data directory
        # whose VirtualAddress field stores a file offset.
        security = None
        if num_rva_sizes > 4 and len(opt.DATA_DIRECTORY) > 4:
            sec_dir = opt.DATA_DIRECTORY[4]
            sec_off_val = getattr(sec_dir, 'VirtualAddress', 0)
            if sec_off_val:
                security = (sec_off_val, getattr(sec_dir, 'Size', 0))
        debug_dir = None
        if num_rva_sizes > 6 and len(opt.DATA_DIRECTORY) > 6:
            item = opt.DATA_DIRECTORY[6]
            if getattr(item, 'VirtualAddress', 0) and getattr(item, 'Size', 0):
                debug_dir = (item.VirtualAddress, item.Size)
        sections = get_pe_sections(pe)
        if (file_align < 0x200 or file_align > 0x10000
                or file_align & (file_align - 1) or sec_align < file_align
                or sec_align & (sec_align - 1)):
            raise RelocationError('unsupported PE alignment; section growth is unsafe')
    except Exception as exc:
        if pe is not None:
            pe.close()
        raise RelocationError(f"cannot parse PE structure: {exc}")
    else:
        pe.close()

    # payload (same slot byte-format, best-fit compression)
    flags = file_info['flags']
    new_content = bytes(new_content)
    if len(new_content) > 0xffffffff:
        raise RelocationError('Qt resource uncompressed-size field is limited to 32 bits')
    if flags == FLAG_FILE_COMP:
        best_name, best = min(pe_writer._fit_candidates(new_content), key=lambda x: len(x[1]))
        if len(best) > 0xffffffff:
            raise RelocationError('Qt compressed payload exceeds its 32-bit stored-size field')
        # Outer size counts the complete Qt qCompress payload, including its
        # inner BE32 uncompressed-size prefix.
        payload = struct.pack(">I", len(best)) + best
        comp_desc = best_name
    else:
        payload = struct.pack(">I", len(new_content)) + new_content
        comp_desc = "stored"

    if len(payload) > 0xffffffff:
        raise RelocationError('Qt resource record exceeds its 32-bit stored-size field')

    entry = file_info.get('entry_offset', 0)
    container_idx = next((i for i, section in enumerate(sections)
                          if section['raw_ptr'] <= entry < section['raw_ptr'] + section['raw_size']), -1)
    if container_idx < 0:
        raise RelocationError("cannot find the PE section holding this resource")
    container = sections[container_idx]
    insertion = container['raw_ptr'] + container['raw_size']
    if insertion > len(image):
        raise RelocationError('resource section raw end is outside the PE file')
    grown_n = _align(len(payload), file_align)
    delta = grown_n
    if grown_n > 0xffffffff:
        raise RelocationError('resource growth exceeds PE SizeOfRawData field width')

    # Unknown overlay data may contain its own file offsets. Move only an
    # Authenticode certificate table (the PE-defined file-offset directory),
    # or zero padding; refuse any opaque non-zero overlay before touching disk.
    raw_end = max((s['raw_ptr'] + s['raw_size'] for s in sections), default=0)
    if len(image) > raw_end:
        cert_start, cert_size = security or (0, 0)
        if security and (cert_start < raw_end or cert_size <= 0
                        or cert_start + cert_size > len(image)):
            raise RelocationError("certificate table is not a bounded overlay; refusing unsafe section growth")
        ranges = [(raw_end, len(image))]
        if security:
            ranges = [(raw_end, cert_start), (cert_start + cert_size, len(image))]
        if any(any(image[a:b]) for a, b in ranges if b > a):
            raise RelocationError("unknown non-zero PE overlay prevents safe section growth")

    # The new bytes are appended to this section's raw mapping. The section's
    # RVA start is stable, but growth must not overlap another section's RVA.
    new_va = container['va'] + container['raw_size']
    new_raw_size = container['raw_size'] + grown_n
    new_virt_size = max(container['virt_size'], container['raw_size'] + len(payload))
    new_rva_end = container['va'] + max(new_virt_size, new_raw_size)
    image_size = _align(new_rva_end, sec_align)
    if (new_va > 0xffffffff or new_raw_size > 0xffffffff
            or new_virt_size > 0xffffffff or image_size > 0xffffffff):
        raise RelocationError('grown resource section exceeds 32-bit PE header fields')
    for idx, other in enumerate(sections):
        if idx == container_idx:
            continue
        other_end = other['va'] + max(other['virt_size'], other['raw_size'])
        if other['va'] < new_rva_end and other_end > container['va']:
            raise RelocationError("grown resource section would overlap another section in virtual memory")

    # Preserve the original bytes and splice the new mapped record at the exact
    # raw end of the containing section. All file-offset metadata below is
    # adjusted before the candidate is accepted.
    grown = (bytearray(image[:insertion]) + payload
             + b'\x00' * (grown_n - len(payload)) + image[insertion:])
    sec_table = nt_off + 4 + 20 + size_of_opt
    hdr_off = sec_table + container_idx * 40
    struct.pack_into('<I', grown, hdr_off + 8, new_virt_size)   # VirtualSize
    struct.pack_into('<I', grown, hdr_off + 16, new_raw_size)   # SizeOfRawData

    # Shift raw offsets in every following section, plus the optional COFF
    # relocation/line-number pointers in each section header.
    for idx, section in enumerate(sections):
        header = sec_table + idx * 40
        for field in (20, 24, 28):  # PointerToRawData / Relocations / Linenumbers
            value_at = header + field
            value = struct.unpack_from('<I', grown, value_at)[0]
            if value and value >= insertion:
                if value + delta > 0xffffffff:
                    raise RelocationError('shifted section file-offset pointer overflows PE field')
                struct.pack_into('<I', grown, value_at, value + delta)

    # COFF symbol table uses a file offset as well.
    coff_off = nt_off + 4
    symbol_ptr = struct.unpack_from('<I', grown, coff_off + 8)[0]
    if symbol_ptr and symbol_ptr >= insertion:
        if symbol_ptr + delta > 0xffffffff:
            raise RelocationError('shifted COFF symbol table pointer overflows PE field')
        struct.pack_into('<I', grown, coff_off + 8, symbol_ptr + delta)

    # Shift the certificate table file offset (index 4).
    opt_off = nt_off + 4 + 20
    if security and security[0] >= insertion:
        if security[0] + delta > 0xffffffff:
            raise RelocationError('shifted security-directory file offset overflows PE field')
        sec_dir_off = opt_off + (112 if is_pe32_plus else 96) + 4 * 8
        struct.pack_into('<I', grown, sec_dir_off, security[0] + delta)

    # IMAGE_DEBUG_DIRECTORY entries embed PointerToRawData file offsets even
    # though the directory itself is located by RVA.
    if debug_dir:
        debug_rva, debug_size = debug_dir
        debug_raw = -1
        for section in sections:
            relative = debug_rva - section['va']
            if relative >= 0 and relative + min(debug_size, 28) <= section['raw_size']:
                debug_raw = section['raw_ptr'] + relative
                break
        if debug_raw >= 0:
            mapped_debug_raw = debug_raw + (delta if debug_raw >= insertion else 0)
            for offset in range(0, max(0, debug_size - 27), 28):
                field = mapped_debug_raw + offset + 24
                if not (0 <= field <= len(grown) - 4):
                    break
                pointer = struct.unpack_from('<I', grown, field)[0]
                if pointer and pointer >= insertion:
                    if pointer + delta > 0xffffffff:
                        raise RelocationError('shifted debug data pointer overflows PE field')
                    struct.pack_into('<I', grown, field, pointer + delta)

    # SizeOfInitializedData tracks the raw growth of an initialized-data
    # section; SizeOfImage tracks the greatest virtual section end.
    if container['chars'] & 0x00000040:
        initialized = struct.unpack_from('<I', grown, opt_off + 8)[0]
        if initialized + delta > 0xffffffff:
            raise RelocationError("SizeOfInitializedData overflows PE field")
        struct.pack_into('<I', grown, opt_off + 8, initialized + delta)
    size_of_image = struct.unpack_from('<I', grown, opt_off + 56)[0]
    image_end = max(
        (s['va'] + max((new_virt_size if i == container_idx else s['virt_size']),
                       (new_raw_size if i == container_idx else s['raw_size']))
         for i, s in enumerate(sections)), default=0)
    if image_end > size_of_image:
        struct.pack_into('<I', grown, opt_off + 56, _align(image_end, sec_align))
    struct.pack_into('<I', grown, opt_off + 64, 0)  # stale PE checksum

    # Repoint every alias node. Pool arrays/nodes located after the splice move
    # in the file even though their RVAs remain unchanged.
    node_off = file_info.get('node_offset')
    data_rva = file_info.get('pool_data_rva')
    if node_off is None or data_rva is None:
        raise RelocationError("resource node location not recorded — cannot relocate")
    value = new_va - data_rva
    if not (0 <= value < 0xFFFFFFFF):
        raise RelocationError("new payload lands too far from the resource data base")
    old_node_offsets = qt_resources.pool_alias_node_offsets(image, file_info) or [int(node_off)]
    new_node_offsets = [offset + (delta if offset >= insertion else 0)
                        for offset in old_node_offsets]
    for alias_node in new_node_offsets:
        if not (0 <= alias_node <= len(grown) - 14):
            raise RelocationError("resource alias node is outside the grown PE image")
        struct.pack_into('>I', grown, alias_node + 10, value)

    new_info = dict(file_info)
    for key in ('tree_offset', 'name_base', 'data_base_raw'):
        raw_value = new_info.get(key)
        if raw_value is not None and raw_value >= insertion:
            new_info[key] = raw_value + delta
    new_info['entry_offset'] = insertion
    new_info['node_offset'] = int(node_off) + (delta if int(node_off) >= insertion else 0)
    new_info['node_offsets'] = new_node_offsets
    new_info['size'] = len(payload)
    new_info['relocated'] = True

    _verify_whole_pool(bytes(grown), image, new_info, data_rva, new_content,
                       original_file_info=file_info)

    return bytes(grown), new_info, STRATEGY, comp_desc


def relocate_file(path, file_info, new_content, backup_path=None, clear_disk_cache=True):
    """
    Patch `new_content` via relocation. Returns (ok, msg, backup_path).
    Never leaves a broken image behind: verification happens in memory, and
    the on-disk replace is atomic with a .bak kept.
    """
    with open(path, 'rb') as fh:
        image = fh.read()

    if pe_writer.has_authenticode_certificate_table(image):
        return (False,
                "refusing to relocate a PE with a structurally plausible Authenticode "
                "certificate record; signature validity is not checked, and relocation "
                "may invalidate a genuine publisher signature",
                None)

    errors = []
    built = None
    try:
        built = build_relocated_image(image, file_info, new_content)
    except RelocationError as exc:
        errors.append(f"new-section path: {exc}")
        try:
            built = grow_section_image(image, file_info, new_content)
        except RelocationError as exc2:
            errors.append(f"section-growth path: {exc2}")
    if built is None:
        return False, "relocation aborted — " + "; ".join(errors), None
    new_image, new_info, strategy_desc, comp_desc = built

    # Source payload bytes alone do not guarantee Qt will render the edit:
    # invalidate the matching embedded/runtime caches in the candidate image
    # before any disk write, and re-verify every resource afterward.
    runtime_image = bytearray(new_image)
    runtime = qt_resources.prepare_resource_runtime(runtime_image, new_info)
    if not runtime.get('ok'):
        return False, runtime.get('error', 'Qt runtime cache invalidation failed'), None
    new_image = bytes(runtime_image)
    try:
        _verify_whole_pool(new_image, image, new_info, new_info.get('pool_data_rva'),
                           bytes(new_content), runtime.get('changed_resources', ()),
                           original_file_info=file_info)
    except RelocationError as exc:
        return False, str(exc), None

    try:
        backup = pe_writer.replace_binary_atomic(
            path, new_image, backup_path=backup_path, expected_original=image)
    except OSError as exc:
        return False, pe_writer.locked_target_error(path, exc), None

    # commit the updated slot info into the caller's file_info so later
    # reads/patches see the truth without a full re-scan
    file_info.clear()
    file_info.update(new_info)

    # One independent disk round-trip is a final belt-and-braces check. If it
    # fails, restore the exact pre-edit image (not the first-ever .bak, which
    # may predate earlier successful edits in this session).
    def restore_prewrite_image():
        with open(path, 'rb') as fh:
            current = fh.read()
        if current != new_image:
            raise OSError('target changed after the relocation commit; external bytes were left untouched')
        pe_writer.replace_binary_atomic(path, image, expected_original=current)
        with open(path, 'rb') as fh:
            restored = fh.read()
        if restored != image:
            raise OSError('restored bytes differ from the pre-edit image')

    try:
        with open(path, 'rb') as fh:
            disk = fh.read()
        from core.qt_resources import read_file
        if read_file(disk, new_info) != bytes(new_content):
            restore_prewrite_image()
            return False, "post-write verification failed — pre-edit image restored; first .bak preserved", backup
    except Exception as exc:
        try:
            restore_prewrite_image()
            return False, f"post-write verification error ({exc}) — pre-edit image restored; first .bak preserved", backup
        except Exception as restore_exc:
            return False, (f"post-write verification error ({exc}) and restoration failed ({restore_exc}) — "
                           f"manual recovery required from {backup}"), backup

    cache_count = 0
    if runtime.get('source_names') and clear_disk_cache:
        cache_count = qt_resources.clear_source_qml_cache(
            path, runtime['source_names'], runtime.get('identifiers'))
    if runtime.get('source_names'):
        comp_desc += (f" · Qt runtime refreshed ({runtime.get('timestamps', 0)} timestamps, "
                      f"{runtime.get('embedded_units', 0)} embedded caches, "
                      f"{runtime.get('raw_units', 0)} raw units, {cache_count} disk caches)")
    return (True,
            f"relocated via {strategy_desc} ({comp_desc}) — no slot limit · "
            f"backup: {os.path.basename(backup)}",
            backup)
