#!/usr/bin/env python3
"""Regression checks for writes consumed by Qt's real qUncompress/resource path.

Run with the project dependencies installed:
    python tools/check_qt_write.py
"""
import hashlib
import os
import random
import struct
import tempfile
import zlib
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import pe_relocate, pe_writer, process_guard, qt_resources
from core.pe_writer import _fit_candidates, patch_entry
from gui.webapi import Api


def put16(data, offset, value):
    struct.pack_into('<H', data, offset, value)


def put32(data, offset, value):
    struct.pack_into('<I', data, offset, value)


def put_be16(data, offset, value):
    struct.pack_into('>H', data, offset, value)


def put_be32(data, offset, value):
    struct.pack_into('>I', data, offset, value)


def put_be64(data, offset, value):
    struct.pack_into('>Q', data, offset, value)


def put64(data, offset, value):
    struct.pack_into('<Q', data, offset, value)


def align(value, alignment):
    return (value + alignment - 1) & ~(alignment - 1)


def qt_quncompress(payload):
    """Independent emulator of Qt qUncompress(QByteArray) for assertions."""
    if len(payload) < 6:
        raise ValueError('truncated qCompress payload')
    expected = struct.unpack_from('>I', payload, 0)[0]
    decoded = zlib.decompress(payload[4:])
    if len(decoded) != expected:
        raise ValueError('qCompress size prefix mismatch')
    return decoded


def resource_name(name):
    value = name.encode('utf-16-be')
    h = 0
    for char in name:
        h = (h << 4) + ord(char)
        h ^= (h & 0xF0000000) >> 23
        h &= 0x0FFFFFFF
    return struct.pack('>HI', len(name), h) + value


def add_structural_authenticode_record(image):
    """Mark the fixture's security directory with a bounded WIN_CERTIFICATE header.

    The 24-byte payload is synthetic: this tests refusal based on certificate
    table structure, not PKCS#7 validity, certificate chains, or real signatures.
    """
    data = bytearray(image)
    pe = __import__('pefile').PE(data=bytes(data), fast_load=True)
    try:
        directory = pe.OPTIONAL_HEADER.DATA_DIRECTORY[4]
        offset = int(directory.VirtualAddress)
        size = int(directory.Size)
    finally:
        pe.close()
    if offset <= 0 or size < 8 or offset + size > len(data):
        raise AssertionError('fixture does not contain a bounded security directory')
    put32(data, offset, size)
    put16(data, offset + 4, 0x0200)  # WIN_CERT_REVISION_2_0
    put16(data, offset + 6, 0x0002)  # WIN_CERT_TYPE_PKCS_SIGNED_DATA
    return bytes(data), offset


def make_qv4_unit(source_name):
    """Build a minimal valid Qt 5 QV4 string table for cache identity tests."""
    unit = bytearray(512)
    unit[:8] = b'qv4cdata'
    put32(unit, 8, 1)                 # format version; zero disables the unit
    put32(unit, 12, 0x00050000)       # Qt 5
    put32(unit, 24, len(unit))
    put32(unit, 112, 1)               # one string-table entry
    put32(unit, 116, 248)             # string table starts immediately after header
    put32(unit, 236, 0)               # sourceFileIndex -> entry zero
    put32(unit, 248, 256)             # string-record offset
    put32(unit, 260, len(source_name))
    encoded = source_name.encode('utf-16-le')
    unit[280:280 + len(encoded)] = encoded
    return bytes(unit)


def make_pe_pool(path, with_certificate=False, with_header_slack=False, alias_source=False):
    """PE32+ with zero section-header slack and a QML/QMLC Qt resource pool."""
    tree = 0x600
    names = 0x700
    data_raw = 0x800
    data_rva = 0x3200
    stride = 22
    source = b'Window { property color primary100: "#112233" }\n'
    sibling = b'Window { property int keepMe: 73 }\n'
    compiled = make_qv4_unit('UiSettingsWindow.qml')

    records = [
        ('UiSettingsWindow.qml', source, 1),
        ('UiSettingsWindow.qmlc', compiled, 1),
        ('PlrSidebar.qml', sibling, 1),
    ]
    if alias_source:
        records.append(('UiAlias.qml', source, 1))
        records.append(('UiCacheAlias.qmlc', compiled, 1))
    data = bytearray(0x200)
    names_bytes = bytearray()
    record_bytes = bytearray()
    node_values = []

    for name, content, flags in records:
        name_offset = len(names_bytes)
        names_bytes += resource_name(name)
        entry = data_raw + len(record_bytes)
        if flags == 1:
            qcompressed = qt_resources.qcompress_payload(content, 9)
            # Padding models real rcc slots / prior changers, giving the patch
            # room for zlib refits without encroaching on the next resource.
            stored_payload = qcompressed + b'\0' * 128
        else:
            stored_payload = content
        record_bytes += struct.pack('>I', len(stored_payload)) + stored_payload
        node_values.append((name_offset, flags, entry - data_raw, content))

    # root plus three resource nodes, all in the .rsrc section
    tree_bytes = bytearray(stride * (len(records) + 1))
    put_be32(tree_bytes, 0, 0)
    put_be16(tree_bytes, 4, 2)        # directory
    put_be32(tree_bytes, 6, len(records))
    put_be32(tree_bytes, 10, 1)       # children are nodes 1..3
    put_be64(tree_bytes, 14, 0)
    for index, (name_offset, flags, value, _content) in enumerate(node_values, 1):
        node = index * stride
        put_be32(tree_bytes, node, name_offset)
        put_be16(tree_bytes, node + 4, flags)
        put_be32(tree_bytes, node + 6, 0)
        put_be32(tree_bytes, node + 10, value)
        put_be64(tree_bytes, node + 14, 0x1234 if index == 1 else index)
    if alias_source:
        # Separate paths alias both the source QML and its compiled QV4 unit.
        put_be32(tree_bytes, 4 * stride + 10, node_values[0][2])
        put_be32(tree_bytes, 5 * stride + 10, node_values[1][2])

    rsrc_end = data_raw + len(record_bytes)
    rsrc_raw_size = align(rsrc_end - 0x600, 0x200)
    image = bytearray(0x600 + rsrc_raw_size)
    image[:0x200] = data
    image[0:2] = b'MZ'
    put32(image, 0x3C, 0x80)
    image[0x80:0x84] = b'PE\0\0'

    coff = 0x84
    put16(image, coff, 0x8664)
    put16(image, coff + 2, 3)
    put32(image, coff + 4, 0)
    put32(image, coff + 8, 0)
    put32(image, coff + 12, 0)
    put16(image, coff + 16, 0xF0)
    put16(image, coff + 18, 0x22)

    opt = coff + 20
    put16(image, opt, 0x20B)
    put32(image, opt + 4, 0x200)
    put32(image, opt + 16, 0x1000)
    put32(image, opt + 20, 0x1000)
    put64(image, opt + 24, 0x140000000)
    put32(image, opt + 32, 0x1000)
    put32(image, opt + 36, 0x200)
    put32(image, opt + 56, align(0x3000 + rsrc_raw_size, 0x1000))
    put32(image, opt + 60, 0x200)
    put16(image, opt + 68, 3)
    put32(image, opt + 108, 16)

    section_table = opt + 0xF0
    headers = [
        (b'.text', 0x200, 0x1000, 0x200, 0x200, 0x60000020),
        (b'.rdata', 0x200, 0x2000, 0x200, 0x400, 0x40000040),
        (b'.rsrc', rsrc_raw_size, 0x3000, rsrc_raw_size, 0x600, 0x40000040),
    ]
    for index, (name, vsize, va, raw_size, raw_ptr, chars) in enumerate(headers):
        off = section_table + index * 40
        image[off:off + 8] = name.ljust(8, b'\0')
        put32(image, off + 8, vsize)
        put32(image, off + 12, va)
        put32(image, off + 16, raw_size)
        put32(image, off + 20, raw_ptr)
        put32(image, off + 36, chars)

    image[tree:tree + len(tree_bytes)] = tree_bytes
    image[names:names + len(names_bytes)] = names_bytes
    image[data_raw:data_raw + len(record_bytes)] = record_bytes

    # A real, explicit qres header lets the bridge regression use the same
    # discovery path as the application instead of private test-only metadata.
    qres_header = 0x410
    image[qres_header:qres_header + 4] = b'qres'
    put_be32(image, qres_header + 4, 3)
    qres_base_rva = 0x2010
    put_be32(image, qres_header + 8, 0x3000 - qres_base_rva)
    put_be32(image, qres_header + 12, data_rva - qres_base_rva)
    put_be32(image, qres_header + 16, 0x3100 - qres_base_rva)
    link = {'found': True, 'tree_offset': tree, 'name_base': names,
            'data_base_rva': data_rva, 'node_size': stride, 'version': 3,
            'explicit_bases': True}
    if with_certificate:
        certificate = b'FAKECERT' + bytes(range(1, 25))
        cert_offset = len(image)
        image += certificate
        security = opt + 112 + 4 * 8
        put32(image, security, cert_offset)
        put32(image, security + 4, len(certificate))
    if with_header_slack:
        image = image[:0x200] + bytearray(0x200) + image[0x200:]
        put32(image, opt + 60, 0x400)  # SizeOfHeaders
        for index in range(3):
            header = section_table + index * 40
            raw_ptr = struct.unpack_from('<I', image, header + 20)[0]
            if raw_ptr >= 0x200:
                put32(image, header + 20, raw_ptr + 0x200)
        if with_certificate:
            cert_ptr = struct.unpack_from('<I', image, security)[0]
            put32(image, security, cert_ptr + 0x200)
        link['tree_offset'] += 0x200
        link['name_base'] += 0x200
    with open(path, 'wb') as fh:
        fh.write(image)
    return bytes(image), link


def make_nonfinal_resource_pe(path):
    """Place .rdata after .rsrc, with unequal sizes and raw-offset metadata."""
    image, link = make_pe_pool(path)
    pe = __import__('pefile').PE(data=image)
    try:
        nt = pe.NT_HEADERS.get_file_offset()
        opt = nt + 24
        section_table = opt + pe.FILE_HEADER.SizeOfOptionalHeader
        sections = qt_resources.get_pe_sections(pe)
    finally:
        pe.close()

    rdata = sections[1]
    rsrc = sections[2]
    rsrc_end = rsrc['raw_ptr'] + rsrc['raw_size']
    rdata_bytes = image[rdata['raw_ptr']:rdata['raw_ptr'] + rdata['raw_size']]
    grown = bytearray(image + bytes(len(rdata_bytes)))
    grown[rsrc_end:rsrc_end + len(rdata_bytes)] = rdata_bytes

    # Raw order is .text, .rsrc, .rdata while virtual order remains conventional.
    put32(grown, section_table + 40 + 20, rsrc_end)
    rsrc_header = section_table + 2 * 40
    put32(grown, rsrc_header + 8, max(0x200, rsrc['raw_size'] - 0x100))
    put32(grown, rsrc_header + 20, rsrc['raw_ptr'])
    put32(grown, rsrc_header + 16, rsrc['raw_size'])
    put32(grown, rsrc_header + 12, rsrc['va'])

    rdata_va = rdata['va']
    debug_raw = rsrc_end + 0x40
    debug_payload_raw = rsrc_end + 0x100
    debug = bytearray(28)
    put32(debug, 12, 2)                  # IMAGE_DEBUG_TYPE_CODEVIEW
    put32(debug, 16, 16)                 # SizeOfData
    put32(debug, 20, rdata_va + 0x100)   # AddressOfRawData (RVA)
    put32(debug, 24, debug_payload_raw)  # PointerToRawData (file offset)
    grown[debug_raw:debug_raw + len(debug)] = debug
    grown[debug_payload_raw:debug_payload_raw + 16] = b'NEXA-DEBUG-DATA!'

    # Standard PE32+ data directories: security uses file offset, debug uses RVA.
    put32(grown, opt + 112 + 6 * 8, rdata_va + 0x40)
    put32(grown, opt + 112 + 6 * 8 + 4, len(debug))
    put32(grown, opt + 8, rsrc['raw_size'] + rdata['raw_size'])
    image_size = align(max(rsrc['va'] + rsrc['raw_size'],
                           rdata_va + rdata['virt_size']), 0x1000)
    put32(grown, opt + 56, image_size)

    certificate = b'FAKECERT' + bytes(range(1, 25))
    cert_offset = len(grown)
    grown += certificate
    security = opt + 112 + 4 * 8
    put32(grown, security, cert_offset)
    put32(grown, security + 4, len(certificate))
    with open(path, 'wb') as fh:
        fh.write(grown)
    return bytes(grown), link, {
        'insert_at': rsrc_end, 'rdata_raw': rsrc_end,
        'debug_raw': debug_raw, 'debug_payload_raw': debug_payload_raw,
        'cert_offset': cert_offset, 'rsrc_raw_size': rsrc['raw_size'],
    }


def make_pe32_registered(path):
    """Make a PE32 Qt 5 image with the x86 push-args registration shape."""
    with tempfile.TemporaryDirectory(prefix='nexa-x86-base-') as temp:
        base, _link = make_pe_pool(os.path.join(temp, 'base.exe'))
    image = bytearray(len(base))
    image[0x200:] = base[0x200:]
    image[:2] = b'MZ'
    put32(image, 0x3C, 0x80)
    image[0x80:0x84] = b'PE\0\0'

    coff = 0x84
    put16(image, coff, 0x14C)
    put16(image, coff + 2, 3)
    put32(image, coff + 4, 0)
    put32(image, coff + 8, 0)
    put32(image, coff + 12, 0)
    put16(image, coff + 16, 0xE0)
    put16(image, coff + 18, 0x22)

    opt = coff + 20
    put16(image, opt, 0x10B)
    put32(image, opt + 4, 0x200)
    put32(image, opt + 16, 0x1000)
    put32(image, opt + 20, 0x1000)
    put32(image, opt + 24, 0x2000)
    put32(image, opt + 28, 0x400000)
    put32(image, opt + 32, 0x1000)
    put32(image, opt + 36, 0x200)
    put32(image, opt + 56, 0x4000)
    put32(image, opt + 60, 0x200)
    put16(image, opt + 68, 3)
    put32(image, opt + 92, 16)
    put32(image, opt + 96 + 8, 0x2000)   # import directory RVA
    put32(image, opt + 96 + 12, 40)      # two descriptors

    section_table = opt + 0xE0
    headers = [
        (b'.text', 0x200, 0x1000, 0x200, 0x200, 0x60000020),
        (b'.rdata', 0x200, 0x2000, 0x200, 0x400, 0x40000040),
        (b'.rsrc', 0x600, 0x3000, 0x600, 0x600, 0x40000040),
    ]
    for index, (name, vsize, va, raw_size, raw_ptr, chars) in enumerate(headers):
        off = section_table + index * 40
        image[off:off + 8] = name.ljust(8, b'\0')
        put32(image, off + 8, vsize)
        put32(image, off + 12, va)
        put32(image, off + 16, raw_size)
        put32(image, off + 20, raw_ptr)
        put32(image, off + 36, chars)

    # IMAGE_IMPORT_DESCRIPTOR + lookup/IAT entries. The first lookup thunk uses
    # the standard PE32 RVA; the second uses a VA as found in legacy builds.
    put32(image, 0x400, 0x2030)    # OriginalFirstThunk
    put32(image, 0x40C, 0x2050)    # DLL name
    put32(image, 0x410, 0x2040)    # FirstThunk / IAT
    put32(image, 0x430, 0x2060)    # standard import-by-name RVA
    put32(image, 0x434, 0x402060)  # legacy import-by-name VA
    put32(image, 0x438, 0)
    put32(image, 0x440, 0x402060)
    put32(image, 0x444, 0x402060)
    image[0x450:0x450 + len(b'Qt5Core.dll\0')] = b'Qt5Core.dll\0'
    symbol = b'?qRegisterResourceData@@YAXHQBEI00@Z\0'
    image[0x462:0x462 + len(symbol)] = symbol

    def push(value):
        return b'\x68' + struct.pack('<I', value)

    def register_call(iat):
        return (push(0x403200) + push(0x403100) + push(0x403000)
                + b'\x6a\x03' + b'\xff\x15' + struct.pack('<I', iat))

    code = register_call(0x402040) + register_call(0x402044) + b'\xc3'
    image[0x200:0x200 + len(code)] = code
    with open(path, 'wb') as fh:
        fh.write(image)
    return bytes(image)


def make_pe64_registered(path):
    """Add a PE32+ import table and RIP-relative Qt registration call."""
    with tempfile.TemporaryDirectory(prefix='nexa-x64-base-') as temp:
        base, _link = make_pe_pool(os.path.join(temp, 'base.exe'))
    image = bytearray(base)
    opt = 0x98
    # Import directory and two descriptors in .rdata, away from the qres header.
    put32(image, opt + 108, 16)
    put32(image, opt + 112 + 8, 0x2080)
    put32(image, opt + 112 + 12, 40)
    put32(image, 0x480, 0x20B0)  # OriginalFirstThunk
    put32(image, 0x48C, 0x20D0)  # DLL name
    put32(image, 0x490, 0x20C0)  # IAT
    put64(image, 0x4B0, 0x20E0)  # import-by-name RVA
    put64(image, 0x4B8, 0)
    put64(image, 0x4C0, 0x140001234)
    put64(image, 0x4C8, 0)
    image[0x4D0:0x4D0 + len(b'Qt6Core.dll\0')] = b'Qt6Core.dll\0'
    symbol = b'?qRegisterResourceData@@YA_NHPEBE00@Z\0'
    image[0x4E2:0x4E2 + len(symbol)] = symbol

    code = bytearray()
    for opcode, target in ((b'\x4c\x8d\x0d', 0x3200),
                           (b'\x4c\x8d\x05', 0x3100),
                           (b'\x48\x8d\x15', 0x3000)):
        begin = len(code)
        code += opcode + bytes(4)
        displacement = target - (0x1000 + begin + 7)
        struct.pack_into('<i', code, begin + 3, displacement)
    code += b'\xb9' + struct.pack('<I', 3)
    call_rva = 0x1000 + len(code)
    code += b'\xff\x15' + struct.pack('<i', 0x20C0 - (call_rva + 6)) + b'\xc3'
    image[0x200:0x200 + len(code)] = code
    with open(path, 'wb') as fh:
        fh.write(image)
    return bytes(image)


def main():
    # Prove the writer output follows qCompress, not a Python-only codec path.
    sample = b'import QtQuick\nQtObject { property int value: 42 }\n'
    candidates = _fit_candidates(sample)
    assert candidates and all(name.startswith('qCompress-zlib-') for name, _ in candidates)
    for _name, payload in candidates:
        assert qt_quncompress(payload) == sample

    # A structurally plausible Authenticode record triggers a conservative
    # refusal. This synthetic WIN_CERTIFICATE checks that path only; it is not
    # a valid PKCS#7 signature and proves no publisher/runtime behavior.
    with tempfile.TemporaryDirectory(prefix='nexa-authenticode-refusal-') as temp:
        target = os.path.join(temp, 'HD-Player.exe')
        fixture, _link = make_pe_pool(target, with_certificate=True)
        signed_image, cert_offset = add_structural_authenticode_record(fixture)
        with open(target, 'wb') as fh:
            fh.write(signed_image)
        assert pe_writer.has_authenticode_certificate_table(signed_image)

        malformed = bytearray(signed_image)
        put32(malformed, cert_offset, 0xFFFFFFFF)
        assert not pe_writer.has_authenticode_certificate_table(malformed)
        # Existing PE-layout tests use an intentionally non-WIN_CERTIFICATE
        # overlay; that must not be mistaken for a publisher signature.
        assert not pe_writer.has_authenticode_certificate_table(fixture)

        pools = qt_resources.scan_resources(target)
        source_index = next(i for i, item in enumerate(pools[0]['files'])
                            if item.get('path') == 'UiSettingsWindow.qml')
        source_info = pools[0]['files'][source_index]
        before_hash = hashlib.sha256(signed_image).hexdigest()

        ok, message, backup = pe_writer.patch_file(
            target, source_info, b'Window { property bool changed: true }\n')
        assert not ok and 'Authenticode' in message and backup is None, (ok, message, backup)
        ok, message, backup = pe_relocate.relocate_file(
            target, source_info, b'oversized edit requiring relocation')
        assert not ok and 'Authenticode' in message and backup is None, (ok, message, backup)

        api = Api()
        api._path = target
        api._data = signed_image
        api._pools = pools
        patch = api.patch_resource(0, source_index, 'Window { property bool changed: true }\n')
        rebuild = api.rebuild_resources([{
            'pool_index': 0, 'file_index': source_index,
            'content': 'Window { property bool changed: true }\n',
        }])
        strip = api.strip_aot()
        for operation, result in (('Patch', patch), ('Rebuild', rebuild), ('Strip AOT', strip)):
            assert not result.get('ok') and 'Authenticode' in result.get('error', ''), (operation, result)
            assert result.get('written') is False, (operation, result)
        with open(target, 'rb') as fh:
            assert hashlib.sha256(fh.read()).hexdigest() == before_hash
        assert not os.path.exists(target + '.bak'), 'signature refusal wrote a backup or target'

    # The process guard matches a full executable path, but fails closed when
    # Windows exposes only a same-named process (for example, access denied).
    with tempfile.TemporaryDirectory(prefix='nexa-process-guard-') as temp:
        target = os.path.join(temp, 'HD-Player.exe')
        other = os.path.join(temp, 'other', 'HD-Player.exe')
        assert len(process_guard.matching_processes(target, [
            {'pid': 101, 'image_name': 'HD-Player.exe', 'path': target}])) == 1
        assert not process_guard.matching_processes(target, [
            {'pid': 102, 'image_name': 'HD-Player.exe', 'path': other}])
        assert len(process_guard.matching_processes(target, [
            {'pid': 103, 'image_name': 'HD-Player.exe', 'path': None}])) == 1
    assert process_guard.processes_using_path(sys.executable), \
        'the platform process enumerator must identify the current Python image'

    # A stale scan must not overwrite a binary changed by another process.
    with tempfile.TemporaryDirectory(prefix='nexa-stale-target-') as temp:
        target = os.path.join(temp, 'target.exe')
        scanned = b'original image'
        external = b'external change'
        with open(target, 'wb') as fh:
            fh.write(external)
        try:
            pe_writer.replace_binary_atomic(target, b'candidate', expected_original=scanned)
        except OSError as exc:
            assert 'target changed since it was scanned' in str(exc)
        else:
            raise AssertionError('stale target image was overwritten')
        with open(target, 'rb') as fh:
            assert fh.read() == external
        assert not os.path.exists(target + '.bak')

    # Atomic replacement failures leave the original in place; the writer no
    # longer renames a locked executable to a .pre-swap path as a workaround.
    with tempfile.TemporaryDirectory(prefix='nexa-atomic-refusal-') as temp:
        target = os.path.join(temp, 'target.exe')
        original_image = b'known-good image'
        with open(target, 'wb') as fh:
            fh.write(original_image)
        real_replace = pe_writer.os.replace

        def deny_replace(_src, _dst):
            raise PermissionError('simulated image lock')

        pe_writer.os.replace = deny_replace
        try:
            try:
                pe_writer.replace_binary_atomic(
                    target, b'candidate image', expected_original=original_image)
            except OSError as exc:
                assert 'target was not bypassed or renamed' in str(exc)
            else:
                raise AssertionError('atomic replacement failure was ignored')
        finally:
            pe_writer.os.replace = real_replace
        with open(target, 'rb') as fh:
            assert fh.read() == original_image
        assert open(target + '.bak', 'rb').read() == original_image
        assert not os.path.exists(target + '.pre-swap')
        assert not [name for name in os.listdir(temp) if name.endswith('.tmp')]

    entry = 96
    original = b'Window { property color primary100: "#112233" }\n'
    edited = b'Window { property color primary100: "#ddeeff" }\n'
    payload = qt_resources.qcompress_payload(original, 9) + b'\0' * 64
    image = bytearray(2048)
    image[entry:entry + 4] = struct.pack('>I', len(payload))
    image[entry + 4:entry + 4 + len(payload)] = payload
    info = {'entry_offset': entry, 'flags': qt_resources.FLAG_FILE_COMP}
    assert qt_resources.read_file(image, info) == original
    ok, message = patch_entry(image, info, edited)
    assert ok, message
    stored = struct.unpack_from('>I', image, entry)[0]
    qt_payload = bytes(image[entry + 4:entry + 4 + stored])
    assert qt_quncompress(qt_payload) == edited
    assert qt_resources.read_file(image, info) == edited

    # Resource text above the legacy 512 KB UI threshold must still reach the
    # editor in full; the editor's complete buffer is what Patch writes back.
    long_qml = ('// full editor payload\\n' + 'x' * (512 * 1024 + 37) + '\n').encode('ascii')
    api = Api()
    api._data = struct.pack('>I', len(long_qml)) + long_qml
    api._pools = [{'files': [{'name': 'Large.qml', 'path': 'Large.qml',
                              'entry_offset': 0, 'flags': qt_resources.FLAG_FILE,
                              'size': len(long_qml), 'compressed': False}]}]
    large_result = api.read_resource(0, 0)
    assert large_result['kind'] == 'text'
    assert large_result['text'].encode('ascii') == long_qml

    # Hex pages and find operate on the opened binary and on selected resources,
    # with bounded reads, byte-accurate offsets, direction and wraparound.
    hex_api = Api()
    hex_api._path = os.path.abspath('hex-fixture.exe')
    binary_bytes = b'\x00\xffAB\x00\xffCD\x00'
    hex_api._data = binary_bytes
    binary_source = {'kind': 'binary', 'binary_path': hex_api._path}
    hex_page = hex_api.hex_read(binary_source, 2, 4)
    assert hex_page['ok'] and hex_page['offset'] == 2 and hex_page['size'] == len(binary_bytes)
    assert __import__('base64').b64decode(hex_page['data']) == b'AB\x00\xff'
    assert hex_api.hex_read(binary_source, -1)['ok'] is False
    assert hex_api.hex_read({'kind': 'binary', 'binary_path': 'different.exe'})['ok'] is False
    assert hex_api.hex_search(binary_source, '0x00, 0xFF', 'hex', 1, 1)['offset'] == 4
    assert hex_api.hex_search(binary_source, '0x00 FF', 'hex', 7, 1)['offset'] == 0
    assert hex_api.hex_search(binary_source, 'AB', 'text', 0, 1)['offset'] == 2
    assert hex_api.hex_search(binary_source, '00 FF', 'hex', len(binary_bytes), -1)['offset'] == 4
    assert hex_api.hex_search(binary_source, '00 FF', 'hex', 3, -1)['offset'] == 0
    assert hex_api.hex_search(binary_source, '00 FF', 'hex', 0, -1)['offset'] == 0
    hex_api._data = b'ABCD\x00\xff'
    assert hex_api.hex_search(binary_source, '00 FF', 'hex', 0, -1)['offset'] == 4
    assert not hex_api.hex_search(binary_source, '0', 'hex')['ok']

    resource_bytes = b'\x00\xffembedded resource\x00'
    hex_api._data = struct.pack('>I', len(resource_bytes)) + resource_bytes
    hex_api._pools = [{'files': [{'name': 'payload.bin', 'path': 'qml/payload.bin',
                                  'entry_offset': 0, 'flags': qt_resources.FLAG_FILE,
                                  'size': len(resource_bytes), 'node_index': 7}]}]
    resource_source = {'kind': 'resource', 'binary_path': hex_api._path,
                       'pool_index': 0, 'file_index': 0, 'node_index': 7,
                       'path': 'qml/payload.bin'}
    assert __import__('base64').b64decode(hex_api.hex_read(resource_source)['data']) == resource_bytes
    assert hex_api.hex_search(resource_source, 'embedded', 'text')['offset'] == 2

    # The explorer advertises .mjs/.es6 as JavaScript; opening those resources
    # must reach the editor instead of silently falling back to a hex view.
    module_source = b'export const enabled = true;\n'
    for module_name in ('module.mjs', 'module.es6'):
        api._data = struct.pack('>I', len(module_source)) + module_source
        api._pools = [{'files': [{'name': module_name, 'path': module_name,
                                  'entry_offset': 0, 'flags': qt_resources.FLAG_FILE,
                                  'size': len(module_source), 'compressed': False}]}]
        module_result = api.read_resource(0, 0)
        assert module_result['kind'] == 'text', (module_name, module_result)
        assert module_result['text'].encode('ascii') == module_source

    with tempfile.TemporaryDirectory(prefix='nexa-qt-write-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        # A raw QV4 unit unrelated to the edited source must remain valid. The
        # targeted patch path must never behave like the former Rebuild-wide
        # strip that invalidated every embedded unit in the PE.
        unrelated_unit = make_qv4_unit('UnrelatedPanel.qml')
        with open(exe, 'ab') as fh:
            fh.write(b'\0' * 16 + unrelated_unit + b'\0' * 16)
        with open(exe, 'rb') as fh:
            original_image = fh.read()
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        source_info = api._pools[0]['files'][source_index]
        sibling_before = qt_resources.read_file(
            original_image, next(f for f in api._pools[0]['files']
                                 if f['path'] == 'PlrSidebar.qml'))
        cache_dir = os.path.join(temp, 'cache', 'qmlcache')
        os.makedirs(cache_dir)
        disk_unit = make_qv4_unit('UiSettingsWindow.qml')
        with open(os.path.join(cache_dir, 'hashed-unit.qmlc'), 'wb') as fh:
            fh.write(disk_unit)
        # Sparse tail exceeds the old 32 MiB cap; source-matched disk caches
        # are now checked through mmap rather than silently ignored.
        large_cache = os.path.join(cache_dir, 'large-unit.qmlc')
        with open(large_cache, 'wb') as fh:
            fh.write(disk_unit)
            fh.truncate(32 * 1024 * 1024 + len(disk_unit))

        new_source = b'Window { property color primary100: "#13c7a4" }\n'
        result = api.patch_resource(0, source_index, new_source.decode('utf-8'))
        assert result['ok'] and result['diskVerified'], result
        assert result['runtimeVerified'] is False
        assert 'resource bytes' in result['verificationScope']
        message, backup = result['msg'], result['backup']
        assert result['target'] == os.path.abspath(exe)
        with open(exe, 'rb') as fh:
            patched_image = fh.read()
        current = {f['path']: f for f in api._pools[0]['files']}
        assert qt_resources.read_file(patched_image, current['UiSettingsWindow.qml']) == new_source
        bridge_read = api.read_resource(0, source_index)
        assert bridge_read['kind'] == 'text' and bridge_read['text'] == new_source.decode('utf-8')
        bridge_files = api.get_files(0)['files']
        assert {item['path'] for item in bridge_files} >= set(current)
        assert qt_resources.read_file(patched_image, current['PlrSidebar.qml']) == sibling_before
        unrelated_pos = patched_image.find(unrelated_unit)
        assert unrelated_pos >= 0, 'unrelated raw QV4 unit was removed'
        assert qt_resources.read_le32(patched_image, unrelated_pos + 8) == 1, \
            'unrelated raw QV4 unit was invalidated by a targeted resource patch'
        assert qt_resources.find_qv4_units(patched_image, ['UnrelatedPanel.qml']) == [unrelated_pos]
        invalidated = qt_resources.read_file(patched_image, current['UiSettingsWindow.qmlc'])
        assert invalidated is not None and invalidated.startswith(qt_resources.QV4_MAGIC)
        assert qt_resources.read_le32(invalidated, 8) == 0
        assert qt_resources.read_be64(patched_image, source_info['node_offset'] + 14) > 0x1234
        assert not os.path.exists(os.path.join(cache_dir, 'hashed-unit.qmlc'))
        assert not os.path.exists(large_cache)
        assert backup and open(backup, 'rb').read() == original_image
        assert 'Qt runtime refreshed' in message

    # Exercise the real zero-header-slack case with an oversized, high-entropy
    # QML edit and a shifted Authenticode overlay. The new bytes must remain
    # inside a mapped section and qUncompress must decode them from disk.
    with tempfile.TemporaryDirectory(prefix='nexa-qt-grow-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, link = make_pe_pool(exe, with_certificate=True, alias_source=True)
        pe = __import__('pefile').PE(data=original_image)
        files = qt_resources.files_in_pool(original_image, qt_resources.get_pe_sections(pe), link)
        pe.close()
        for item in files:
            item.update({'pool_data_rva': link['data_base_rva'],
                         'node_size': link['node_size'], 'tree_offset': link['tree_offset'],
                         'name_base': link['name_base'], 'version': link['version']})
        source_info = next(f for f in files if f['path'] == 'UiSettingsWindow.qml')
        sibling_before = qt_resources.read_file(
            original_image, next(f for f in files if f['path'] == 'PlrSidebar.qml'))
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        stale_pools = api._pools
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        rng = random.Random(0x4E455841)
        entropy = bytes(rng.randrange(33, 127) for _ in range(4096))
        large_text = '// QML growth regression: ' + entropy.decode('ascii') + '\n'
        large_edit = large_text.encode('utf-8')
        result = api.patch_resource(0, source_index, large_text)
        assert result['ok'] and result['diskVerified'], result
        message, backup = result['msg'], result['backup']
        assert 'grown section containing the payload' in message
        assert result['target'] == os.path.abspath(exe)
        assert result['beforeSha256'] != result['afterSha256']
        with open(exe, 'rb') as fh:
            patched_image = fh.read()
        pe = __import__('pefile').PE(data=patched_image)
        assert len(pe.sections) == 3 and pe.OPTIONAL_HEADER.SizeOfHeaders == 0x200
        d4 = pe.OPTIONAL_HEADER.DATA_DIRECTORY[4]
        cert_offset = d4.VirtualAddress
        assert patched_image[cert_offset:cert_offset + 8] == b'FAKECERT'
        files_after = qt_resources.files_in_pool(patched_image, qt_resources.get_pe_sections(pe), link)
        pe.close()
        by_path = {f['path']: f for f in files_after}
        assert qt_resources.read_file(patched_image, by_path['UiSettingsWindow.qml']) == large_edit
        assert qt_resources.read_file(patched_image, by_path['PlrSidebar.qml']) == sibling_before
        assert qt_resources.read_file(patched_image, by_path['UiAlias.qml']) == large_edit
        for cache_name in ('UiSettingsWindow.qmlc', 'UiCacheAlias.qmlc'):
            invalidated = qt_resources.read_file(patched_image, by_path[cache_name])
            assert invalidated is not None and qt_resources.read_le32(invalidated, 8) == 0
        relocated_info = next(f for f in api._pools[0]['files']
                              if f['path'] == 'UiSettingsWindow.qml')
        stored = struct.unpack_from('>I', patched_image, relocated_info['entry_offset'])[0]
        qml_payload = patched_image[relocated_info['entry_offset'] + 4:
                                    relocated_info['entry_offset'] + 4 + stored]
        assert qt_quncompress(qml_payload) == large_edit
        assert backup and open(backup, 'rb').read() == original_image

        # Simulate an editor tab still holding its original pre-relocation
        # resource index/offset snapshot. The bridge must rescan before writing.
        api._pools = stale_pools
        api._data = original_image
        second_edit = 'Window { property bool sequentialProof: true }\n'
        second_result = api.patch_resource(0, source_index, second_edit)
        assert second_result['ok'] and second_result['diskVerified'], second_result
        with open(exe, 'rb') as fh:
            sequential_image = fh.read()
        sequential_info = next(f for f in api._pools[0]['files']
                               if f['path'] == 'UiSettingsWindow.qml')
        assert qt_resources.read_file(sequential_image, sequential_info) == second_edit.encode('utf-8')
        assert open(backup, 'rb').read() == original_image

    # Force section growth before a later raw section. The moved .rdata section
    # holds the qres header and IMAGE_DEBUG_DIRECTORY; both debug raw pointers
    # and the Authenticode file offset must be adjusted by the splice length.
    with tempfile.TemporaryDirectory(prefix='nexa-qt-nonfinal-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link, layout = make_nonfinal_resource_pe(exe)
        original_pools = qt_resources.scan_resources(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = original_pools
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        sibling_before = qt_resources.read_file(
            original_image, next(f for f in api._pools[0]['files']
                                 if f['path'] == 'PlrSidebar.qml'))
        rng = random.Random(0x44454247)
        nonfinal_text = '// non-final section: ' + ''.join(
            chr(rng.randrange(33, 127)) for _ in range(4096)) + '\n'
        result = api.patch_resource(0, source_index, nonfinal_text)
        assert result['ok'] and result['diskVerified'], result
        assert 'grown section containing the payload' in result['msg'], result['msg']
        with open(exe, 'rb') as fh:
            patched_image = fh.read()
        pe = __import__('pefile').PE(data=patched_image)
        try:
            rsrc_sec = next(section for section in pe.sections if section.Name.rstrip(b'\0') == b'.rsrc')
            rdata_sec = next(section for section in pe.sections if section.Name.rstrip(b'\0') == b'.rdata')
            delta = rsrc_sec.SizeOfRawData - layout['rsrc_raw_size']
            assert delta > 0 and rsrc_sec.Misc_VirtualSize < rsrc_sec.SizeOfRawData
            assert rdata_sec.PointerToRawData == layout['rdata_raw'] + delta
            security = pe.OPTIONAL_HEADER.DATA_DIRECTORY[4]
            assert security.VirtualAddress == layout['cert_offset'] + delta
            assert patched_image[security.VirtualAddress:security.VirtualAddress + 8] == b'FAKECERT'
            debug_dir = pe.OPTIONAL_HEADER.DATA_DIRECTORY[6]
            debug_raw = rdata_sec.PointerToRawData + (debug_dir.VirtualAddress - rdata_sec.VirtualAddress)
            pointer_to_raw = struct.unpack_from('<I', patched_image, debug_raw + 24)[0]
            assert pointer_to_raw == layout['debug_payload_raw'] + delta
            assert patched_image[pointer_to_raw:pointer_to_raw + 16] == b'NEXA-DEBUG-DATA!'
            latest = {f['path']: f for f in api._pools[0]['files']}
            assert qt_resources.read_file(patched_image, latest['UiSettingsWindow.qml']) == nonfinal_text.encode('utf-8')
            assert qt_resources.read_file(patched_image, latest['PlrSidebar.qml']) == sibling_before
        finally:
            pe.close()
        assert result['backup'] and open(result['backup'], 'rb').read() == original_image

    # Also exercise the alternate .nres0 strategy when PE header slack exists.
    # This fixture has an Authenticode overlay and shifted raw section pointers.
    with tempfile.TemporaryDirectory(prefix='nexa-qt-new-section-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe, with_certificate=True,
                                             with_header_slack=True, alias_source=True)
        original_pools = qt_resources.scan_resources(exe)
        sibling_before = qt_resources.read_file(
            original_image, next(f for f in original_pools[0]['files']
                                 if f['path'] == 'PlrSidebar.qml'))
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = original_pools
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        rng = random.Random(0x51524553)
        section_text = '// new section regression: ' + ''.join(
            chr(rng.randrange(33, 127)) for _ in range(2048)) + '\n'
        result = api.patch_resource(0, source_index, section_text)
        assert result['ok'] and result['diskVerified'], result
        assert 'new section .nres0' in result['msg'], result['msg']
        with open(exe, 'rb') as fh:
            patched_image = fh.read()
        pe = __import__('pefile').PE(data=patched_image)
        assert len(pe.sections) == 4 and pe.OPTIONAL_HEADER.SizeOfHeaders == 0x400
        assert pe.sections[-1].Name.rstrip(b'\0') == b'.nres0'
        new_section = pe.sections[-1]
        assert pe.OPTIONAL_HEADER.SizeOfInitializedData >= new_section.SizeOfRawData
        assert pe.OPTIONAL_HEADER.SizeOfImage >= new_section.VirtualAddress + max(
            new_section.Misc_VirtualSize, new_section.SizeOfRawData)
        security = pe.OPTIONAL_HEADER.DATA_DIRECTORY[4]
        assert patched_image[security.VirtualAddress:security.VirtualAddress + 8] == b'FAKECERT'
        latest_info = next(f for f in api._pools[0]['files']
                           if f['path'] == 'UiSettingsWindow.qml')
        sibling = next(f for f in api._pools[0]['files']
                       if f['path'] == 'PlrSidebar.qml')
        alias = next(f for f in api._pools[0]['files']
                     if f['path'] == 'UiAlias.qml')
        assert qt_resources.read_file(patched_image, latest_info) == section_text.encode('utf-8')
        assert alias['entry_offset'] == latest_info['entry_offset']
        assert alias['node_offset'] != latest_info['node_offset']
        assert qt_resources.read_file(patched_image, alias) == section_text.encode('utf-8')
        assert qt_resources.read_file(patched_image, sibling) == sibling_before
        pe.close()
        assert result['backup'] and open(result['backup'], 'rb').read() == original_image

    # Rebuild now runs in the backend as one transaction: stage two resources,
    # validate both, then replace the target once with an exact .bak.
    with tempfile.TemporaryDirectory(prefix='nexa-batch-rebuild-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        sidebar_index = next(i for i, f in enumerate(api._pools[0]['files'])
                             if f['path'] == 'PlrSidebar.qml')
        source_edit = 'Window { property int atomicRebuildSource: 123 }\n'
        sidebar_edit = 'Window { property int atomicRebuildSidebar: 456 }\n'
        result = api.rebuild_resources([
            {'pool_index': 0, 'file_index': source_index, 'content': source_edit},
            {'pool_index': 0, 'file_index': sidebar_index, 'content': sidebar_edit},
        ])
        assert result['ok'] and result['diskVerified'] and result['written'], result
        assert result['runtimeVerified'] is False and len(result['files']) == 2
        assert result['backup'] and open(result['backup'], 'rb').read() == original_image
        with open(exe, 'rb') as fh:
            rebuilt_image = fh.read()
        rebuilt = {f['path']: qt_resources.read_file(rebuilt_image, f)
                   for f in api._pools[0]['files']}
        assert rebuilt['UiSettingsWindow.qml'] == source_edit.encode('utf-8')
        assert rebuilt['PlrSidebar.qml'] == sidebar_edit.encode('utf-8')
        assert api._data == rebuilt_image

    # If any staged patch fails, no partial resource edits reach the selected
    # target and no backup is created for an uncommitted candidate.
    with tempfile.TemporaryDirectory(prefix='nexa-batch-refusal-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        sidebar_index = next(i for i, f in enumerate(api._pools[0]['files'])
                             if f['path'] == 'PlrSidebar.qml')
        real_patch_file = pe_writer.patch_file
        calls = {'count': 0}

        def refuse_second_stage(path, info, content, clear_disk_cache=True):
            calls['count'] += 1
            if calls['count'] == 2:
                return False, 'simulated second-resource validation failure', None
            return real_patch_file(path, info, content, clear_disk_cache=clear_disk_cache)

        pe_writer.patch_file = refuse_second_stage
        try:
            result = api.rebuild_resources([
                {'pool_index': 0, 'file_index': source_index,
                 'content': 'Window { property int stagedFirst: 1 }\n'},
                {'pool_index': 0, 'file_index': sidebar_index,
                 'content': 'Window { property int stagedSecond: 2 }\n'},
            ])
        finally:
            pe_writer.patch_file = real_patch_file
        assert calls['count'] == 2 and not result['ok'], result
        assert 'original target unchanged' in result['error']
        with open(exe, 'rb') as fh:
            assert fh.read() == original_image
        assert not os.path.exists(exe + '.bak')

    # A process guard refusal must happen before even creating a target backup.
    with tempfile.TemporaryDirectory(prefix='nexa-running-refusal-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        real_assert_stopped = process_guard.assert_not_running

        def refuse_running(_path):
            raise process_guard.ProcessCheckError('simulated process is running')

        process_guard.assert_not_running = refuse_running
        try:
            result = api.patch_resource(0, source_index, 'Window { property int blocked: 1 }\n')
        finally:
            process_guard.assert_not_running = real_assert_stopped
        assert not result['ok'] and not result['written']
        assert 'simulated process is running' in result['error']
        with open(exe, 'rb') as fh:
            assert fh.read() == original_image
        assert not os.path.exists(exe + '.bak')

    # Strip AOT verifies the candidate PE and every resource pool before and
    # after replacement, and invalidates only a structurally valid QV4 unit.
    with tempfile.TemporaryDirectory(prefix='nexa-strip-aot-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        raw_unit = make_qv4_unit('IndependentPanel.qml')
        with open(exe, 'ab') as fh:
            fh.write(b'\0' * 8 + raw_unit + b'\0' * 8)
        with open(exe, 'rb') as fh:
            original_image = fh.read()
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        result = api.strip_aot()
        assert result['ok'] and result['diskVerified'] and result['invalidated'] == 1, result
        assert result['runtimeVerified'] is False
        assert result['backup'] and open(result['backup'], 'rb').read() == original_image
        with open(exe, 'rb') as fh:
            stripped_image = fh.read()
        unit_pos = stripped_image.find(qt_resources.QV4_MAGIC)
        assert unit_pos >= 0 and qt_resources.read_le32(stripped_image, unit_pos + 8) == 0

    # A rejected Strip AOT candidate must never create a backup or touch disk.
    with tempfile.TemporaryDirectory(prefix='nexa-strip-refusal-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        with open(exe, 'ab') as fh:
            fh.write(b'\0' * 8 + make_qv4_unit('RejectedPanel.qml'))
        with open(exe, 'rb') as fh:
            original_image = fh.read()
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        api._verify_strip_candidate = lambda *_args: (_ for _ in ()).throw(
            RuntimeError('simulated invalid Strip AOT candidate'))
        result = api.strip_aot()
        assert not result['ok'] and not result['written'], result
        assert 'target unchanged' in result['error']
        with open(exe, 'rb') as fh:
            assert fh.read() == original_image
        assert not os.path.exists(exe + '.bak')

    # The frontend uses the batch backend instead of looping over individual
    # patch calls, and never strips unrelated AOT units during Rebuild.
    with open(os.path.join(ROOT, 'gui', 'web', 'app.js'), 'r', encoding='utf-8') as fh:
        app_js = fh.read()
    rebuild_start = app_js.index('async function rebuildAll()')
    rebuild_end = app_js.index('function selectAllAction()', rebuild_start)
    rebuild_source = app_js[rebuild_start:rebuild_end]
    assert "rpc('rebuild_resources', edits)" in rebuild_source
    assert "rpc('patch_resource'" not in rebuild_source
    assert "rpc('strip_aot')" not in rebuild_source
    assert 'stripAot(' not in rebuild_source

    # Candidate PE/resource-pool validation happens before replace: when an
    # independent parser rejects the candidate, neither the EXE nor a backup
    # is changed.
    with tempfile.TemporaryDirectory(prefix='nexa-candidate-refusal-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        real_verify = pe_relocate._verify_whole_pool

        def reject_candidate(*_args, **_kwargs):
            raise pe_relocate.RelocationError('simulated PE/resource invariant failure')

        pe_relocate._verify_whole_pool = reject_candidate
        try:
            result = api.patch_resource(
                0, source_index, 'Window { property bool invalidCandidate: true }\\n')
        finally:
            pe_relocate._verify_whole_pool = real_verify
        assert not result['ok'] and not result['written'] and result['restored'], result
        assert 'candidate failed independent PE/resource validation' in result['error'], result
        with open(exe, 'rb') as fh:
            assert fh.read() == original_image
        assert not os.path.exists(exe + '.bak')

    # A bridge rescan failure after a writer commit must roll back to the exact
    # pre-call image instead of leaving a frontend-only/partially verified edit.
    with tempfile.TemporaryDirectory(prefix='nexa-bridge-rollback-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        real_scan = qt_resources.scan_resources
        scan_calls = {'count': 0}

        def fail_second_scan(path):
            scan_calls['count'] += 1
            if scan_calls['count'] == 2:
                raise RuntimeError('simulated post-write rescan failure')
            return real_scan(path)

        qt_resources.scan_resources = fail_second_scan
        try:
            result = api.patch_resource(
                0, source_index, 'Window { property bool rollbackProof: true }\\n')
        finally:
            qt_resources.scan_resources = real_scan
        assert scan_calls['count'] >= 2
        assert not result['ok'] and result['restored'] and result['written'], result
        with open(exe, 'rb') as fh:
            assert fh.read() == original_image
        assert result['backup'] and open(result['backup'], 'rb').read() == original_image

    # A locked target is refused. It is never queued for replacement at the
    # next reboot because this backend cannot runtime-test the candidate.
    with tempfile.TemporaryDirectory(prefix='nexa-bridge-locked-') as temp:
        exe = os.path.join(temp, 'HD-Player.exe')
        original_image, _link = make_pe_pool(exe)
        api = Api()
        api._path = exe
        api._data = original_image
        api._pools = qt_resources.scan_resources(exe)
        source_index = next(i for i, f in enumerate(api._pools[0]['files'])
                            if f['path'] == 'UiSettingsWindow.qml')
        real_replace = pe_writer.replace_binary_atomic

        def simulate_locked_replace(target, _image, backup_path=None, expected_original=None):
            backup = target + '.bak'
            if not os.path.exists(backup):
                with open(target, 'rb') as src, open(backup, 'wb') as dst:
                    dst.write(src.read())
            raise PermissionError('simulated BlueStacks image lock')

        pe_writer.replace_binary_atomic = simulate_locked_replace
        try:
            result = api.patch_resource(
                0, source_index, 'Window { property bool lockedProof: true }\\n')
        finally:
            pe_writer.replace_binary_atomic = real_replace
        assert not result['ok'] and result['restored'] and not result['written'], result
        assert 'no reboot replacement was queued' in result['error'], result
        assert not result.get('stagedPath') and not result.get('scheduledForReboot'), result
        assert not os.path.exists(exe + '.nexaresource-pending')
        with open(exe, 'rb') as fh:
            assert fh.read() == original_image
        assert result['backup'] and open(result['backup'], 'rb').read() == original_image

    # Rebuild must not reintroduce a whole-image strip after the targeted patch.
    with open(os.path.join(ROOT, 'gui', 'web', 'app.js'), 'r', encoding='utf-8') as fh:
        app_js = fh.read()
    rebuild_start = app_js.index('async function rebuildAll()')
    rebuild_end = app_js.index('function selectAllAction()', rebuild_start)
    rebuild_source = app_js[rebuild_start:rebuild_end]
    assert "rpc('strip_aot')" not in rebuild_source
    assert 'stripAot(' not in rebuild_source

    # The registration scanner must resolve both the standard PE32 import RVA
    # and legacy VA-thunk form, then decode the four pushed qRegister arguments.
    with tempfile.TemporaryDirectory(prefix='nexa-x86-scan-') as temp:
        x86_path = os.path.join(temp, 'HD-Player-x86.exe')
        x86_image = make_pe32_registered(x86_path)
        pools = qt_resources.find_registered_pools(x86_path)
        assert len(pools) == 1, f'PE32 registration was not discovered: {pools!r}'
        assert pools[0]['version'] == 3 and pools[0]['registered']
        pool = dict(pools[0])
        pool.update({'found': True, 'tree_offset': pool['tree_raw'],
                     'name_base': pool['names_raw'], 'data_base_rva': pool['data_rva'],
                     'node_size': 22})
        pe = __import__('pefile').PE(data=x86_image)
        try:
            sections = qt_resources.get_pe_sections(pe)
        finally:
            pe.close()
        x86_files = qt_resources.files_in_pool(x86_image, sections, pool)
        assert {f['path'] for f in x86_files} == {
            'UiSettingsWindow.qml', 'UiSettingsWindow.qmlc', 'PlrSidebar.qml'}, x86_files

    # PE32+ uses a qword import thunk and RIP-relative LEA/call operands.
    with tempfile.TemporaryDirectory(prefix='nexa-x64-scan-') as temp:
        x64_path = os.path.join(temp, 'HD-Player-x64.exe')
        make_pe64_registered(x64_path)
        pools = qt_resources.find_registered_pools(x64_path)
        assert len(pools) == 1 and pools[0]['registered'], pools
        full = qt_resources.scan_resources(x64_path)
        assert len(full) == 1
        assert {f['path'] for f in full[0]['files']} == {
            'UiSettingsWindow.qml', 'UiSettingsWindow.qmlc', 'PlrSidebar.qml'}

    print('Qt writes + atomic batch rebuild + process guard + QV4 invalidation + relocation + PE32/x64 registration PASS')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        details = traceback.format_exc()
        escaped = (details.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
                   .replace(':', '%3A').replace(',', '%2C'))
        print('::error file=tools/check_qt_write.py,title=Qt regression traceback::' + escaped,
              flush=True)
        raise
