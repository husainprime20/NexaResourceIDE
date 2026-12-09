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
    """
    Pure function: (image_bytes, updated_file_info) for the patched image,
    or raises RelocationError. Exposed for testing.
    """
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
    sections2 = sections + [{'name': SECTION_NAME.decode(), 'va': new_va, 'raw_ptr': new_raw,
                             'raw_size': payload_rawsize, 'virt_size': payload_vsize,
                             'chars': CHARACTERISTICS}]
    pool_link = {
        'found': True,
        'tree_offset': file_info.get('tree_offset', 0),
        'name_base': file_info.get('name_base', 0),
        'data_base_rva': data_rva,
        'node_size': file_info.get('node_size', 22),
        'version': file_info.get('version', 3),
        'explicit_bases': True,
    }
    files = files_in_pool(bytes(grown), sections2, pool_link)
    if not files:
        raise RelocationError("re-scan of the patched pool failed — image discarded")
    target_path = file_info.get('path') or file_info.get('name')
    for f in files:
        content = read_file(bytes(grown), f)
        if f.get('path') == target_path:
            if content != new_content:
                raise RelocationError("patched resource did not read back — image discarded")
        else:
            original = read_file(bytes(image), f)
            if original is None:
                # unreadable both before and after — leave it alone
                continue
            if content != original:
                raise RelocationError(f"resource {f.get('path')} changed unexpectedly — image discarded")

    return bytes(grown), new_info, comp_desc


def relocate_file(path, file_info, new_content, backup_path=None):
    """
    Patch `new_content` via relocation. Returns (ok, msg, backup_path).
    Never leaves a broken image behind: verification happens in memory, and
    the on-disk replace is atomic with a .bak kept.
    """
    with open(path, 'rb') as fh:
        image = fh.read()

    try:
        new_image, new_info, comp_desc = build_relocated_image(image, file_info, new_content)
    except RelocationError as exc:
        return False, f"relocation aborted — {exc}", None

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
            f"relocated into new section {SECTION_NAME.decode()} ({comp_desc}) — "
            f"no slot limit · backup: {os.path.basename(backup)}",
            backup)
