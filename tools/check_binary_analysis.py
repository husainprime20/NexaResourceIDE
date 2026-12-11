#!/usr/bin/env python3
"""Regression checks for NexaResource IDE's read-only PE/CLR analysis.

Run with the project dependencies installed:
    python tools/check_binary_analysis.py

The managed fixture is a small, synthetic ECMA-335 image. It is useful for
parser coverage only; it is not an executable test program.
"""
import os
import struct
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools'))

from check_qt_write import make_pe_pool  # noqa: E402
from core import binary_analysis  # noqa: E402
from gui.webapi import Api  # noqa: E402


def align(value, boundary=4):
    return (value + boundary - 1) & ~(boundary - 1)


def build_metadata():
    """Build the CLR metadata root used by ``make_managed_pe`` below."""
    strings = bytearray(b'\0')
    string_index = {}
    for value in ('<Module>', 'Sample', 'Example', 'Main', 'Helper',
                  'AbstractMethod', 'TestAssembly'):
        string_index[value] = len(strings)
        strings.extend(value.encode('utf-8') + b'\0')

    # A static void method signature: DEFAULT, zero parameters, void result.
    blobs = b'\0\x03\x00\x01'

    valid_tables = (1 << 0) | (1 << 2) | (1 << 6) | (1 << 32)
    tables = bytearray(struct.pack('<IBBBBQQ', 0, 2, 0, 0, 1,
                                   valid_tables, 0))
    for row_count in (1, 2, 3, 1):  # Module, TypeDef, MethodDef, Assembly
        tables.extend(struct.pack('<I', row_count))

    # Module row: Generation, Name, Mvid, EncId, EncBaseId.
    tables.extend(struct.pack('<HHHHH', 0, string_index['TestAssembly'], 1, 0, 0))

    # The module pseudo-type owns no methods; Sample owns MethodDef rows 1-3.
    for type_name, namespace in (('<Module>', 0), ('Sample', string_index['Example'])):
        tables.extend(struct.pack('<IHHHHH', 0, string_index[type_name], namespace,
                                  0, 1, 1))

    methods = (
        ('Main', 0x1000, 0x0016),
        ('Helper', 0x1010, 0x0016),
        ('AbstractMethod', 0, 0x0406),
    )
    for name, rva, flags in methods:
        tables.extend(struct.pack('<IHHHHH', rva, 0, flags,
                                  string_index[name], 1, 1))

    # Assembly row: SHA-1, version 1.0.0.0, flags, public key, name, culture.
    tables.extend(struct.pack('<IHHHHIHHH', 0x8004, 1, 0, 0, 0, 0,
                              0, string_index['TestAssembly'], 0))

    streams = (
        ('#~', bytes(tables)),
        ('#Strings', bytes(strings)),
        ('#US', b'\0'),
        ('#GUID', bytes(range(16))),
        ('#Blob', blobs),
    )
    version = b'v4.0.30319\0\0'  # version length includes 4-byte padding
    root = bytearray(struct.pack('<IHHII', 0x424A5342, 1, 1, 0, len(version)))
    root.extend(version)
    root.extend(struct.pack('<HH', 0, len(streams)))

    stream_headers_size = sum(8 + align(len(name.encode('ascii')) + 1)
                              for name, _ in streams)
    stream_offset = align(len(root) + stream_headers_size)
    payload = bytearray(b'\0' * (stream_offset - len(root) - stream_headers_size))
    headers = bytearray()
    for name, contents in streams:
        encoded_name = name.encode('ascii') + b'\0'
        headers.extend(struct.pack('<II', stream_offset, len(contents)))
        headers.extend(encoded_name)
        headers.extend(b'\0' * (align(len(encoded_name)) - len(encoded_name)))
        payload.extend(contents)
        stream_offset += len(contents)
        padding = align(stream_offset) - stream_offset
        payload.extend(b'\0' * padding)
        stream_offset += padding

    return bytes(root + headers + payload)


def make_managed_pe(path):
    image, _link = make_pe_pool(path)
    data = bytearray(image)

    # Tiny IL bodies at .text RVA 0x1000 and 0x1010: ``ret``.
    data[0x200:0x202] = b'\x06\x2a'
    data[0x210:0x212] = b'\x06\x2a'
    # A separate native x64 block at RVA 0x1020: call RVA 0x1026; ret; nop; nop.
    data[0x220:0x22A] = bytes.fromhex('E8 01 00 00 00 C3 90 90 90 90')

    metadata = build_metadata()
    metadata_rva = 0x2048
    clr_header = struct.pack('<IHHIIII' + 'II' * 6,
                             72, 2, 5, metadata_rva, len(metadata),
                             1, 0x06000001, *([0] * 12))
    assert len(clr_header) == 72
    data[0x400:0x400 + len(clr_header)] = clr_header
    data[0x448:0x448 + len(metadata)] = metadata

    # The fixture is PE32+; its COM descriptor is data-directory entry 14.
    import pefile
    pe = pefile.PE(data=bytes(data), fast_load=True)
    try:
        directory_offset = pe.OPTIONAL_HEADER.get_file_offset() + 112 + 14 * 8
    finally:
        pe.close()
    struct.pack_into('<II', data, directory_offset, 0x2000, len(clr_header))
    with open(path, 'wb') as fh:
        fh.write(data)
    return bytes(data)


def check_pe_overview_and_disassembly(image):
    report = binary_analysis.analyze_pe(image)
    assert report['ok'] and report['architecture'] == 'x64', report
    assert report['file_size'] == len(image)
    assert len(report['sha256']) == 64
    assert report['entry_point']['rva'] == 0x1000
    assert report['entry_point']['file_offset'] == 0x200
    assert report['entry_point']['section'] == '.text'
    assert report['section_count'] == 3 and len(report['sections']) == 3
    assert report['sections'][0]['execute'] and report['sections'][0]['read']
    assert report['import_count'] == 0 and report['export_count'] == 0
    assert not report['security_directory']['plausible_certificate_record']
    assert report['managed']['parsed']
    assert report['managed']['metadata_version'] == 'v4.0.30319'
    assert report['managed']['runtime'] == '2.5'
    assert report['managed']['types'] == 2 and report['managed']['methods'] == 3
    assert report['managed']['assemblies'][0]['name'] == 'TestAssembly'

    decoded = binary_analysis.disassemble_rva(image, 0x1020, max_instructions=1)
    assert decoded['architecture'] == 'x64' and decoded['executable_section']
    assert decoded['file_offset'] == 0x220
    assert decoded['instructions'][0]['mnemonic'] == 'call'
    assert decoded['instructions'][0]['kind'] == 'call'
    assert decoded['instructions'][0]['target'] == 0x1026
    assert decoded['truncated'], decoded

    try:
        binary_analysis.disassemble_rva(image, 0x9000)
    except binary_analysis.AnalysisError:
        pass
    else:
        raise AssertionError('unmapped RVA should be rejected')


def check_strings(image):
    data = bytearray(image)
    data.extend(b'\0ASCII prefix NeedleSuffix\0')
    ascii_expected = data.index(b'NeedleSuffix')

    if len(data) % 2:
        data.append(0)
    utf16le_expected = len(data)
    data.extend('ManagedMarker'.encode('utf-16le') + b'\0\0')
    if len(data) % 2:
        data.append(0)
    utf16be_expected = len(data)
    data.extend('WideMarkerBE'.encode('utf-16be') + b'\0\0')

    ascii_hit = binary_analysis.search_strings(data, 'needle', 'ascii')['strings']
    assert len(ascii_hit) == 1 and ascii_hit[0]['offset'] == ascii_expected, ascii_hit
    assert ascii_hit[0]['text'] == 'NeedleSuffix'
    le_hit = binary_analysis.search_strings(data, 'ManagedMarker', 'utf16le')['strings']
    assert len(le_hit) == 1 and le_hit[0]['offset'] == utf16le_expected, le_hit
    assert le_hit[0]['text'] == 'ManagedMarker', le_hit
    be_hit = binary_analysis.search_strings(data, 'WideMarkerBE', 'utf16be')['strings']
    assert len(be_hit) == 1 and be_hit[0]['offset'] == utf16be_expected, be_hit
    assert be_hit[0]['text'] == 'WideMarkerBE', be_hit

    exact = binary_analysis.search_strings(b'one final string', '', 'ascii', limit=1)
    assert len(exact['strings']) == 1 and not exact['has_more'], exact

    many = b'\0'.join(f'entry_{index:03d}'.encode('ascii') for index in range(201))
    first_page = binary_analysis.search_strings(many, '', 'ascii', limit=200)
    assert len(first_page['strings']) == 200 and first_page['has_more'], first_page
    second_page = binary_analysis.search_strings(
        many, '', 'ascii', start_offset=first_page['next_offset'], limit=200)
    assert len(second_page['strings']) == 1 and not second_page['has_more'], second_page
    assert first_page['strings'][-1]['offset'] < second_page['strings'][0]['offset']

    try:
        binary_analysis.search_strings(data, '', 'utf8')
    except binary_analysis.AnalysisError:
        pass
    else:
        raise AssertionError('unsupported string encoding should be rejected')


def check_managed_members_and_il(image):
    result = binary_analysis.managed_members(image, limit=1)
    assert result['total'] == 3 and len(result['members']) == 1 and result['has_more']
    assert result['members'][0]['full_name'] == 'Example.Sample::Main'
    assert result['members'][0]['token'] == 0x06000001
    assert result['members'][0]['file_offset'] == 0x200

    page_two = binary_analysis.managed_members(image, start=1, limit=1)
    page_three = binary_analysis.managed_members(image, start=2, limit=1)
    assert page_two['members'][0]['name'] == 'Helper' and page_two['has_more']
    assert page_three['members'][0]['name'] == 'AbstractMethod' and not page_three['has_more']
    assert not page_three['members'][0]['has_body']

    filtered = binary_analysis.managed_members(image, 'example.sample::HELPER')
    assert filtered['total'] == 1 and filtered['members'][0]['name'] == 'Helper'

    il = binary_analysis.managed_il(image, '0x06000001')
    assert il['name'] == 'Main' and il['code_size'] == 1
    assert len(il['instructions']) == 1
    assert il['instructions'][0]['offset'] == 0
    assert il['instructions'][0]['opcode'] == 'ret'
    assert not il['truncated']

    try:
        binary_analysis.managed_il(image, 0x06000003)
    except binary_analysis.AnalysisError as exc:
        assert 'no managed IL body' in str(exc)
    else:
        raise AssertionError('a method without a body must not produce IL')

    try:
        binary_analysis.managed_il(image, 0x02000001)
    except binary_analysis.AnalysisError:
        pass
    else:
        raise AssertionError('non-MethodDef token should be rejected')


def check_bridge_api(image, path):
    api = Api()
    assert not api.binary_analysis()['ok']
    assert not api.binary_strings()['ok']
    assert not api.binary_disassemble(0x1000)['ok']
    assert not api.managed_members()['ok']
    assert not api.managed_il(0x06000001)['ok']

    api._data = image
    api._path = path
    original = api._data
    report = api.binary_analysis()
    assert report['ok'] and report['path'] == path and report['name'] == os.path.basename(path)
    string_result = api.binary_strings('TestAssembly', 'ascii')
    assert string_result['ok'] and string_result['strings']
    assert api.binary_disassemble(0x1020)['ok']
    assert api.managed_members('Helper')['members'][0]['name'] == 'Helper'
    assert api.managed_il('0x06000001')['instructions'][0]['opcode'] == 'ret'
    assert api._data is original, 'analysis API must not mutate the loaded image'


def main():
    try:
        binary_analysis.analyze_pe(b'not a PE')
    except binary_analysis.AnalysisError:
        pass
    else:
        raise AssertionError('malformed PE input should be rejected')

    with tempfile.TemporaryDirectory(prefix='nexa-binary-analysis-') as temp:
        path = os.path.join(temp, 'managed-fixture.exe')
        image = make_managed_pe(path)
        check_pe_overview_and_disassembly(image)
        check_strings(image)
        check_managed_members_and_il(image)
        check_bridge_api(image, path)

    print('Read-only PE overview, native disassembly, strings, CLR metadata/IL, and bridge API PASS')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        import traceback
        details = traceback.format_exc()
        escaped = (details.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
                   .replace(':', '%3A').replace(',', '%2C'))
        print('::error file=tools/check_binary_analysis.py,title=Binary analysis regression traceback::'
              + escaped, flush=True)
        raise
