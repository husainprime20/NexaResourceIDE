"""
NexaResource IDE — payload relocation for oversized resource edits.

A Qt resource slot has a hard ceiling: the qres reader locates a file's
payload via an RVA offset stored in a 22-byte (v2/v3) or 14-byte (v1) tree
node — `data_base_rva + node.value`. In-place patching can never exceed the
slot that Qt shipped. This module lifts that ceiling by *appending a new
PE section* (`.nres0`) at the end of the image and pointing the node at it:

  1. Build the replacement payload (same slot byte-format:
     [be32 stored_size][payload]  — uncompressed, or
     [be32 compressed][be32 raw][data]  — compressed, best-fit ladder).
  2. Create a new section covering the payload; the section table grows
     in place (headers region always has zero slack between the last
     section header and the first raw section — verified, else we abort).
  3. Append the new section's raw data after the current end of file —
     nothing existing moves, so the Authenticode certificate table and any
     file-offset references stay valid (signature will not verify — that
     is inherent to any content patch, same as in-place slot patching).
  4. Rewrite the node's `value` to `new_section_RVA - data_base_rva`.
  5. Verify in memory: re-parse EVERY file in the affected pool with the
     extended section table and confirm byte-identity — all untouched
     resources must read back exactly as before, the patched file must
     equal the edit. Any mismatch -> the image is discarded untouched.
  6. .bak + atomic replace (never opens the original for writing).

All PE structure edits are minimal, local, and guarded; if any invariant
fails we raise RelocationError and the caller leaves the file alone.
"""

import io
import os
import shutil
import struct

import pefile

from core.qt_resources import (
    FLAG_FILE, FLAG_FILE_COMP, files_in_pool, get_pe_sections, read_be32, read_file,
)
from core import pe_writer

SECTION_NAME = b'.nres0'
CHARACTERISTICS = 0x40000040  # IMAGE_SCN_CNT_INITIALIZED_DATA | IMAGE_SCN_MEM_READ
MAX_RAW_GROWTH_BYTES = 512 * 1024 * 1024  # refuse absurd growth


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
    except Exception as exc:
        if pe is not None:
            pe.close()
        raise RelocationError(f"cannot parse PE structure: {exc}")
    else:
        pe.close()

    # ── payload bytes (same slot format, best-fit compression) ──
    flags = file_info['flags']
    new_content = bytes(new_content)
    if flags == FLAG_FILE_COMP:
        best_name, best = min(pe_writer._fit_candidates(new_content), key=lambda x: len(x[1]))
        payload = struct.pack(">II", len(best), len(new_content)) + best
        comp_desc = best_name
    else:
        payload = struct.pack(">I", len(new_content)) + new_content
        comp_desc = "stored"

    if len(payload) > MAX_RAW_GROWTH_BYTES:
        raise RelocationError("payload too large to relocate")

    end_va = max(s['va'] + s['virt_size'] for s in sections)
    end_raw = max(s['raw_ptr'] + s['raw_size'] for s in sections)

    new_va = _align(end_va, sec_align)
    new_raw = _align(max(end_raw, len(image)), file_align)
    payload_vsize = len(payload)
    payload_rawsize = _align(payload_vsize, file_align)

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
    # Optional header: SizeOfImage at +56; zero Checksum at +64
    opt_off = nt_off + 4 + 20
    struct.pack_into('<I', grown, opt_off + 56, _align(new_va + payload_vsize, sec_align))  # SizeOfImage
    struct.pack_into('<I', grown, opt_off + 64, 0)

    # ── repoint the resource node at the new payload ─────────────
    node_off = file_info.get('node_offset')
    data_rva = file_info.get('pool_data_rva')
    if node_off is None or data_rva is None:
        raise RelocationError("resource node location not recorded — cannot relocate")
    value = new_va - data_rva
    if not (0 <= value < 0xFFFFFFFF):
        raise RelocationError("new section is too far from the resource data base")
    struct.pack_into('>I', grown, node_off + 10, value)

    # storage for FLAG_FILE_COMP lives at new_raw + 8 (after the 8-byte comp header);
    # for FLAG_FILE the stored size header is at new_raw + 0. read_file handles both.
    new_info = dict(file_info)
    new_info['entry_offset'] = new_raw
    new_info['size'] = len(payload)
    new_info['relocated'] = True

    # ── verify the WHOLE pool against the new image ──────────────
    _verify_whole_pool(bytes(grown), image, file_info, data_rva, new_content)

    return bytes(grown), new_info, STRATEGY, comp_desc


def _verify_whole_pool(image, original, file_info, data_rva, new_content):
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
    max_end = max((s['va'] + s['virt_size'] for s in sections2), default=0)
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
    target_path = file_info.get('path') or file_info.get('name')
    for f in files:
        content = read_file(image, f)
        if f.get('path') == target_path:
            if content != new_content:
                raise RelocationError("patched resource did not read back — image discarded")
        else:
            original_content = read_file(original, f)
            if original_content is None:
                continue
            if content != original_content:
                raise RelocationError(f"resource {f.get('path')} changed unexpectedly — image discarded")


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
        # Security directory (index 4) — the only data directory whose
        # VirtualAddress field stores a FILE offset (documented PE quirk)
        security = None
        if num_rva_sizes > 4:
            sec_dir = opt.DATA_DIRECTORY[4]
            sec_off_val = getattr(sec_dir, 'VirtualAddress', 0)
            if sec_off_val:
                security = (sec_off_val, getattr(sec_dir, 'Size', 0))
        sections = get_pe_sections(pe)
    except Exception as exc:
        if pe is not None:
            pe.close()
        raise RelocationError(f"cannot parse PE structure: {exc}")
    else:
        pe.close()

    # payload (same slot byte-format, best-fit compression)
    flags = file_info['flags']
    new_content = bytes(new_content)
    if flags == FLAG_FILE_COMP:
        best_name, best = min(pe_writer._fit_candidates(new_content), key=lambda x: len(x[1]))
        payload = struct.pack(">II", len(best), len(new_content)) + best
        comp_desc = best_name
    else:
        payload = struct.pack(">I", len(new_content)) + new_content
        comp_desc = "stored"

    entry = file_info.get('entry_offset', 0)
    container = None
    for s in sections:
        if s['raw_ptr'] <= entry < s['raw_ptr'] + s['raw_size']:
            container = s
            break
    if container is None:
        raise RelocationError("cannot find the PE section holding this resource")

    insertion = container['raw_ptr'] + container['raw_size']
    grown_n = _align(len(payload), file_align)

    # shift image tail, splicing payload at the end of the container section
    grown = bytearray(image[:insertion]) + payload + b'\x00' * (grown_n - len(payload)) + image[insertion:]

    # grow the container section: VirtualSize += payload len, SizeOfRawData += grown_n
    container_idx = next(i for i, s in enumerate(sections) if s is container)
    hdr_off = sec_table + container_idx * 40
    struct.pack_into('<I', grown, hdr_off + 8, s['virt_size'] + len(payload))     # VirtualSize
    struct.pack_into('<I', grown, hdr_off + 16, s['raw_size'] + grown_n)           # SizeOfRawData

    # shift raw pointers of all sections after the container
    delta = grown_n
    for idx, s in enumerate(sections):
        if s['raw_ptr'] >= insertion:
            struct.pack_into('<I', grown, sec_table + idx * 40 + 20, s['raw_ptr'] + delta)

    # shift the certificate table offset if it lies beyond the insertion point
    if security:
        sec_off_val, _ = security
        opt_off = nt_off + 4 + 20
        sec_dir_off = opt_off + (112 if is_pe32_plus else 96) + 4 * 8
        if sec_off_val >= insertion:
            struct.pack_into('<I', grown, sec_dir_off, sec_off_val + delta)
    # zero checksum (PE32+ Checksum at opt+64)
    opt_off = nt_off + 4 + 20
    struct.pack_into('<I', grown, opt_off + 64, 0)

    # SizeOfImage: bump only if the grown section now ends past it
    opt_off = nt_off + 4 + 20
    size_of_image = struct.unpack_from('<I', grown, opt_off + 56)[0]
    new_end_va = s['va'] + s['virt_size'] + len(payload)
    if new_end_va > size_of_image:
        struct.pack_into('<I', grown, opt_off + 56, _align(new_end_va, sec_align))

    # repoint the pool node
    node_off = file_info.get('node_offset')
    data_rva = file_info.get('pool_data_rva')
    if node_off is None or data_rva is None:
        raise RelocationError("resource node location not recorded — cannot relocate")
    new_va = s['va'] + s['virt_size']           # payload starts right after old section content
    value = new_va - data_rva
    if not (0 <= value < 0xFFFFFFFF):
        raise RelocationError("new payload lands too far from the resource data base")
    struct.pack_into('>I', grown, node_off + 10, value)

    new_info = dict(file_info)
    new_info['entry_offset'] = insertion
    new_info['size'] = len(payload)
    new_info['relocated'] = True

    _verify_whole_pool(bytes(grown), image, file_info, data_rva, new_content)

    return bytes(grown), new_info, STRATEGY, comp_desc


def relocate_file(path, file_info, new_content, backup_path=None):
    """
    Patch `new_content` via relocation. Returns (ok, msg, backup_path).
    Never leaves a broken image behind: verification happens in memory, and
    the on-disk replace is atomic with a .bak kept.
    """
    with open(path, 'rb') as fh:
        image = fh.read()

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

    try:
        backup = pe_writer.replace_binary_atomic(path, new_image, backup_path=backup_path)
    except OSError as exc:
        staged, msg = pe_writer.stage_pending(path, new_image, exc)
        return False, msg, staged

    # commit the updated slot info into the caller's file_info so later
    # reads/patches see the truth without a full re-scan
    file_info.clear()
    file_info.update(new_info)

    # one disk round-trip as a final belt-and-braces check
    try:
        with open(path, 'rb') as fh:
            disk = fh.read()
        from core.qt_resources import read_file
        if read_file(disk, new_info) != bytes(new_content):
            backup_bytes = open(path + '.bak', 'rb').read()
            pe_writer.replace_binary_atomic(path, backup_bytes, backup_path=None)
            return False, "post-write verification failed — original restored from .bak", backup
    except Exception as exc:
        return False, f"post-write verification error ({exc}) — original kept at {backup}", backup

    return (True,
            f"relocated via {strategy_desc} ({comp_desc}) — no slot limit · "
            f"backup: {os.path.basename(backup)}",
            backup)
