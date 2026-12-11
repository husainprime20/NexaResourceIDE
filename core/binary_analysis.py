"""Bounded, read-only static analysis helpers for PE and CLR images.

This is a lightweight workbench view inspired by native/managed reverse
engineering tools. It does not execute the input, recover source code, or
replace a full disassembler/decompiler.
"""

import hashlib
import heapq
import re
from datetime import datetime, timezone

import pefile

from core.pe_writer import has_authenticode_certificate_table

MAX_SYMBOLS = 5000
MAX_SECTIONS = 96
MAX_DISASSEMBLY_BYTES = 8192
MAX_DISASSEMBLY_INSTRUCTIONS = 512
MAX_IL_INSTRUCTIONS = 4096
MAX_IL_CODE_BYTES = 256 * 1024

_ASCII_STRINGS = re.compile(rb"[\x20-\x7e]{4,}")
_UTF16LE_EVEN = re.compile(rb"(?:[\x20-\x7e]\x00){4,}")
_UTF16BE = re.compile(rb"(?:\x00[\x20-\x7e]){4,}")

MACHINES = {
    0x014C: 'x86', 0x8664: 'x64', 0xAA64: 'ARM64', 0x01C0: 'ARM',
    0x01C2: 'ARM Thumb', 0x01C4: 'ARMNT', 0x0200: 'IA-64',
}


class AnalysisError(ValueError):
    """Raised when an image cannot be safely analyzed as a PE file."""


def _decode(value):
    if value is None:
        return ''
    if isinstance(value, bytes):
        return value.decode('utf-8', errors='replace').rstrip('\0')
    return str(value).rstrip('\0')


def _hex(value, width=8):
    return f'0x{int(value):0{width}X}'


def _rva_to_offset(pe, rva):
    try:
        offset = int(pe.get_offset_from_rva(int(rva)))
        return offset if offset >= 0 else None
    except Exception:
        return None


def _section_for_rva(pe, rva):
    rva = int(rva)
    for section in pe.sections:
        begin = int(section.VirtualAddress)
        extent = max(int(section.Misc_VirtualSize), int(section.SizeOfRawData))
        if begin <= rva < begin + extent:
            return section
    return None


def _describe_managed(image, pe):
    directories = getattr(pe.OPTIONAL_HEADER, 'DATA_DIRECTORY', ())
    if len(directories) <= 14:
        return {'present': False, 'reason': 'No CLR directory'}
    clr_directory = directories[14]
    if not int(getattr(clr_directory, 'VirtualAddress', 0) or 0):
        return {'present': False, 'reason': 'No CLR directory'}

    dnpe = None
    try:
        import dnfile

        dnpe = dnfile.dnPE(data=bytes(image), fast_load=True, clr_lazy_load=True)
        clr_index = dnfile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR']
        dnpe.parse_data_directories(directories=[clr_index])
        net = getattr(dnpe, 'net', None)
        metadata = getattr(net, 'metadata', None) if net else None
        tables = getattr(net, 'mdtables', None) if net else None
        if net is None:
            return {'present': True, 'parsed': False,
                    'reason': 'CLR directory exists but its header could not be parsed'}

        clr = net.struct
        version = ''
        if metadata is not None and getattr(metadata, 'struct', None) is not None:
            version = _decode(getattr(metadata.struct, 'Version', b'')).strip()
        table_counts = []
        if tables is not None:
            for table in getattr(tables, 'tables_list', ()):
                count = int(getattr(table, 'num_rows', 0) or 0)
                if count:
                    table_counts.append({'name': _decode(getattr(table, 'name', '')),
                                         'count': count})
        type_table = getattr(tables, 'TypeDef', None) if tables else None
        method_table = getattr(tables, 'MethodDef', None) if tables else None
        assemblies = []
        assembly_table = getattr(tables, 'Assembly', None) if tables else None
        if assembly_table is not None:
            for row in list(getattr(assembly_table, 'rows', ()))[:64]:
                assemblies.append({
                    'name': _decode(getattr(row, 'Name', '')),
                    'version': '.'.join(str(int(getattr(row, field, 0) or 0))
                                        for field in ('MajorVersion', 'MinorVersion',
                                                      'BuildNumber', 'RevisionNumber')),
                    'culture': _decode(getattr(row, 'Culture', '')),
                })
        flags = int(getattr(clr, 'Flags', 0) or 0)
        entry_token = int(getattr(clr, 'EntryPointTokenOrRva', 0) or 0)
        return {
            'present': True,
            'parsed': metadata is not None and tables is not None,
            'runtime': f"{int(getattr(clr, 'MajorRuntimeVersion', 0) or 0)}."
                       f"{int(getattr(clr, 'MinorRuntimeVersion', 0) or 0)}",
            'metadata_version': version,
            'flags': flags,
            'il_only': bool(flags & 0x1),
            'entry_point': _hex(entry_token),
            'entry_point_is_token': bool(entry_token & 0xFF000000),
            'metadata_rva': int(getattr(clr, 'MetaDataRva', 0) or 0),
            'metadata_size': int(getattr(clr, 'MetaDataSize', 0) or 0),
            'types': int(getattr(type_table, 'num_rows', 0) or 0),
            'methods': int(getattr(method_table, 'num_rows', 0) or 0),
            'assemblies': assemblies,
            'tables': table_counts,
            'reason': (None if metadata is not None and tables is not None else
                       'CLR header parsed; metadata tables are unavailable'),
        }
    except Exception as exc:
        return {'present': True, 'parsed': False,
                'reason': f'CLR metadata parse failed: {exc}'}
    finally:
        if dnpe is not None:
            try:
                dnpe.close()
            except Exception:
                pass


def analyze_pe(image):
    """Return a JSON-safe PE header/section/import/export/CLR overview."""
    image = bytes(image or b'')
    if len(image) < 64:
        raise AnalysisError('File is too small to contain a PE header')

    pe = None
    try:
        pe = pefile.PE(data=image, fast_load=True)
    except Exception as exc:
        raise AnalysisError(f'Cannot parse PE headers: {exc}') from exc

    try:
        file_header = pe.FILE_HEADER
        optional = pe.OPTIONAL_HEADER
        machine = int(file_header.Machine)
        image_base = int(getattr(optional, 'ImageBase', 0) or 0)
        entry_rva = int(getattr(optional, 'AddressOfEntryPoint', 0) or 0)
        entry_offset = _rva_to_offset(pe, entry_rva) if entry_rva else None
        entry_section = _section_for_rva(pe, entry_rva) if entry_rva else None
        try:
            timestamp = int(file_header.TimeDateStamp)
            built_utc = datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat() if timestamp else None
        except (OverflowError, OSError, ValueError):
            built_utc = None
            timestamp = int(getattr(file_header, 'TimeDateStamp', 0) or 0)

        characteristics = int(file_header.Characteristics)
        dll_characteristics = int(getattr(optional, 'DllCharacteristics', 0) or 0)
        sections = []
        for section in list(pe.sections)[:MAX_SECTIONS]:
            flags = int(section.Characteristics)
            raw_ptr = int(section.PointerToRawData)
            raw_size = int(section.SizeOfRawData)
            entropy = 0.0
            try:
                entropy = float(section.get_entropy())
            except Exception:
                pass
            sections.append({
                'name': _decode(section.Name).strip(),
                'rva': int(section.VirtualAddress),
                'virtual_size': int(section.Misc_VirtualSize),
                'raw_offset': raw_ptr,
                'raw_size': raw_size,
                'entropy': round(entropy, 3),
                'read': bool(flags & 0x40000000),
                'write': bool(flags & 0x80000000),
                'execute': bool(flags & 0x20000000),
                'discardable': bool(flags & 0x02000000),
            })

        directory_indices = []
        for name in ('IMAGE_DIRECTORY_ENTRY_IMPORT', 'IMAGE_DIRECTORY_ENTRY_EXPORT'):
            try:
                directory_indices.append(pefile.DIRECTORY_ENTRY[name])
            except Exception:
                continue
        warnings = []
        for directory_index in directory_indices:
            try:
                pe.parse_data_directories(directories=[directory_index])
            except Exception as exc:
                warnings.append(f'Data directory {directory_index} could not be parsed: {exc}')

        imports = []
        import_count = 0
        for descriptor in getattr(pe, 'DIRECTORY_ENTRY_IMPORT', ()):
            dll = _decode(getattr(descriptor, 'dll', b''))
            for imported in getattr(descriptor, 'imports', ()):
                import_count += 1
                if len(imports) >= MAX_SYMBOLS:
                    continue
                address = int(getattr(imported, 'address', 0) or 0)
                iat_rva = address - image_base if address >= image_base else address
                ordinal = getattr(imported, 'ordinal', None)
                name = _decode(getattr(imported, 'name', None))
                if not name:
                    name = f'ordinal #{int(ordinal)}' if ordinal is not None else '<unnamed>'
                imports.append({
                    'dll': dll,
                    'name': name,
                    'ordinal': int(ordinal) if ordinal is not None else None,
                    'iat_rva': iat_rva,
                    'file_offset': _rva_to_offset(pe, iat_rva),
                })

        exports = []
        export_count = 0
        directory = getattr(pe, 'DIRECTORY_ENTRY_EXPORT', None)
        for exported in getattr(directory, 'symbols', ()) if directory else ():
            export_count += 1
            if len(exports) >= MAX_SYMBOLS:
                continue
            rva = int(getattr(exported, 'address', 0) or 0)
            forwarder = _decode(getattr(exported, 'forwarder', None)) or None
            exports.append({
                'name': _decode(getattr(exported, 'name', None))
                         or f'ordinal_{int(getattr(exported, "ordinal", 0) or 0)}',
                'ordinal': int(getattr(exported, 'ordinal', 0) or 0),
                'rva': rva,
                'file_offset': _rva_to_offset(pe, rva) if rva else None,
                'forwarder': forwarder,
            })

        subsystem_value = int(getattr(optional, 'Subsystem', 0) or 0)
        subsystem = pefile.SUBSYSTEM_TYPE.get(subsystem_value, f'Unknown ({subsystem_value})')
        security = optional.DATA_DIRECTORY[4] if len(optional.DATA_DIRECTORY) > 4 else None
        overlay_start = None
        try:
            overlay_start = pe.get_overlay_data_start_offset()
        except Exception:
            pass
        overlay_size = (max(0, len(image) - int(overlay_start))
                        if overlay_start is not None else 0)
        managed = _describe_managed(image, pe)

        return {
            'ok': True,
            'file_size': len(image),
            'sha256': hashlib.sha256(image).hexdigest(),
            'machine': machine,
            'architecture': MACHINES.get(machine, f'Unknown ({_hex(machine, 4)})'),
            'is_dll': bool(characteristics & 0x2000),
            'is_executable': bool(characteristics & 0x0002),
            'pe32_plus': int(getattr(optional, 'Magic', 0) or 0) == 0x20B,
            'image_base': image_base,
            'entry_point': {
                'rva': entry_rva,
                'va': image_base + entry_rva,
                'file_offset': entry_offset,
                'section': _decode(entry_section.Name).strip() if entry_section else None,
            },
            'subsystem': _decode(subsystem),
            'timestamp': timestamp,
            'built_utc': built_utc,
            'size_of_image': int(getattr(optional, 'SizeOfImage', 0) or 0),
            'size_of_headers': int(getattr(optional, 'SizeOfHeaders', 0) or 0),
            'checksum': int(getattr(optional, 'CheckSum', 0) or 0),
            'characteristics': characteristics,
            'large_address_aware': bool(characteristics & 0x0020),
            'aslr': bool(dll_characteristics & 0x0040),
            'dep': bool(dll_characteristics & 0x0100),
            'cfg': bool(dll_characteristics & 0x4000),
            'security_directory': {
                'file_offset': int(getattr(security, 'VirtualAddress', 0) or 0) if security else 0,
                'size': int(getattr(security, 'Size', 0) or 0) if security else 0,
                'plausible_certificate_record': has_authenticode_certificate_table(image),
                'validation_note': 'Structural record presence only; signature trust is not verified.',
            },
            'overlay': {'offset': int(overlay_start) if overlay_start is not None else None,
                        'size': overlay_size},
            'sections': sections,
            'section_count': len(pe.sections),
            'sections_truncated': len(pe.sections) > MAX_SECTIONS,
            'imports': imports,
            'import_count': import_count,
            'imports_truncated': import_count > len(imports),
            'exports': exports,
            'export_count': export_count,
            'exports_truncated': export_count > len(exports),
            'managed': managed,
            'warnings': warnings,
        }
    except AnalysisError:
        raise
    except Exception as exc:
        raise AnalysisError(f'PE analysis failed: {exc}') from exc
    finally:
        if pe is not None:
            pe.close()


def search_strings(image, query='', encoding='both', start_offset=0, limit=200):
    """Find bounded printable ASCII and UTF-16 strings by file offset."""
    image = bytes(image or b'')
    encoding = str(encoding or 'both').lower()
    if encoding not in ('ascii', 'utf16le', 'utf16be', 'both'):
        raise AnalysisError('Encoding must be ascii, utf16le, utf16be, or both')
    try:
        start_offset = int(start_offset)
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError) as exc:
        raise AnalysisError('Invalid string search range') from exc
    if start_offset < 0 or start_offset > len(image):
        raise AnalysisError(f'Start offset must be between 0 and {len(image):,}')
    query = str(query or '')
    if len(query) > 256:
        raise AnalysisError('String query is too long (maximum 256 characters)')
    needle = query.casefold()
    iterators = []
    if encoding in ('ascii', 'both'):
        iterators.append((m.start(), m.end(), 'ascii', m.group().decode('ascii'))
                         for m in _ASCII_STRINGS.finditer(image, start_offset))
    if encoding in ('utf16le', 'both'):
        iterators.append((m.start(), m.end(), 'utf-16le', m.group().decode('utf-16le', errors='replace'))
                         for m in _UTF16LE_EVEN.finditer(image, start_offset))
    if encoding in ('utf16be', 'both'):
        iterators.append((m.start(), m.end(), 'utf-16be', m.group().decode('utf-16be', errors='replace'))
                         for m in _UTF16BE.finditer(image, start_offset))

    matches = heapq.merge(*iterators, key=lambda item: item[0]) if iterators else iter(())
    results = []
    next_offset = len(image)
    has_more = False
    for offset, end, kind, text in matches:
        if needle:
            position = text.casefold().find(needle)
            if position < 0:
                continue
            char_width = 1 if kind == 'ascii' else 2
            offset += position * char_width
            text = text[position:]
        if offset < start_offset:
            continue
        if len(results) >= limit:
            # Look ahead for a real next-page result. Reporting has_more as
            # soon as a page fills makes an exact-size final page show a dead
            # "Load more" button.
            if offset >= next_offset:
                has_more = True
                break
            continue
        results.append({'offset': offset, 'end_offset': end, 'encoding': kind,
                        'length': len(text), 'text': text[:512],
                        'truncated': len(text) > 512})
        next_offset = max(offset + 1, end)
    return {'ok': True, 'query': query, 'encoding': encoding, 'strings': results,
            'next_offset': next_offset, 'has_more': has_more,
            'file_size': len(image)}


def _capstone_arch(machine):
    import capstone

    if machine == 0x014C:
        return capstone.CS_ARCH_X86, capstone.CS_MODE_32, 'x86'
    if machine == 0x8664:
        return capstone.CS_ARCH_X86, capstone.CS_MODE_64, 'x64'
    if machine == 0xAA64:
        return capstone.CS_ARCH_ARM64, capstone.CS_MODE_LITTLE_ENDIAN, 'ARM64'
    if machine in (0x01C0, 0x01C2, 0x01C4):
        mode = capstone.CS_MODE_THUMB if machine in (0x01C2, 0x01C4) else capstone.CS_MODE_ARM
        return capstone.CS_ARCH_ARM, mode, MACHINES.get(machine, 'ARM')
    raise AnalysisError(f'Capstone disassembly is not configured for machine {_hex(machine, 4)}')


def disassemble_rva(image, rva, max_instructions=160):
    """Disassemble a bounded executable-section window starting at an RVA."""
    image = bytes(image or b'')
    pe = None
    try:
        rva = int(rva, 0) if isinstance(rva, str) else int(rva)
        max_instructions = max(1, min(int(max_instructions), MAX_DISASSEMBLY_INSTRUCTIONS))
        pe = pefile.PE(data=image, fast_load=True)
        section = _section_for_rva(pe, rva)
        if section is None:
            raise AnalysisError(f'RVA {_hex(rva)} is not mapped to a PE section')
        raw_offset = _rva_to_offset(pe, rva)
        if raw_offset is None or raw_offset >= len(image):
            raise AnalysisError(f'RVA {_hex(rva)} has no file-backed bytes')
        section_end = int(section.PointerToRawData) + int(section.SizeOfRawData)
        available = min(len(image), section_end) - raw_offset
        if available <= 0:
            raise AnalysisError(f'RVA {_hex(rva)} is outside the raw section data')
        size = min(available, MAX_DISASSEMBLY_BYTES)
        code = image[raw_offset:raw_offset + size]
        machine = int(pe.FILE_HEADER.Machine)
        arch, mode, arch_name = _capstone_arch(machine)
        import capstone
        decoder = capstone.Cs(arch, mode)
        decoder.detail = True
        decoder.skipdata = True
        rows = []
        truncated = False
        for insn in decoder.disasm(code, int(pe.OPTIONAL_HEADER.ImageBase) + rva):
            if len(rows) >= max_instructions:
                truncated = True
                break
            insn_rva = int(insn.address) - int(pe.OPTIONAL_HEADER.ImageBase)
            insn_offset = raw_offset + insn_rva - rva
            if insn.id == 0:
                kind = 'data'
            elif insn.group(capstone.CS_GRP_CALL):
                kind = 'call'
            elif insn.group(capstone.CS_GRP_JUMP):
                kind = 'branch'
            elif insn.group(capstone.CS_GRP_RET):
                kind = 'return'
            else:
                kind = 'instruction'
            target = None
            if kind in ('call', 'branch'):
                try:
                    operand = insn.operands[0]
                    if operand.type == capstone.CS_OP_IMM:
                        target_address = int(operand.imm)
                        image_base = int(pe.OPTIONAL_HEADER.ImageBase)
                        target = target_address - image_base if target_address >= image_base else target_address
                except Exception:
                    pass
            rows.append({
                'address': int(insn.address),
                'rva': insn_rva,
                'file_offset': insn_offset,
                'bytes': bytes(insn.bytes).hex(' ').upper(),
                'mnemonic': str(insn.mnemonic),
                'operands': str(insn.op_str),
                'kind': kind,
                'target': target,
            })
        return {'ok': True, 'architecture': arch_name, 'rva': rva,
                'file_offset': raw_offset, 'bytes_read': len(code),
                'executable_section': bool(int(section.Characteristics) & 0x20000000),
                'section': _decode(section.Name).strip(), 'instructions': rows,
                'truncated': truncated or (len(code) == MAX_DISASSEMBLY_BYTES and available > len(code))}
    except AnalysisError:
        raise
    except ImportError as exc:
        raise AnalysisError('Capstone is not installed; install the analysis extras to disassemble native code') from exc
    except Exception as exc:
        raise AnalysisError(f'Cannot disassemble RVA: {exc}') from exc
    finally:
        if pe is not None:
            pe.close()


def _open_dotnet(image):
    import dnfile

    dnpe = dnfile.dnPE(data=bytes(image), fast_load=True, clr_lazy_load=True)
    try:
        directory = dnfile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_COM_DESCRIPTOR']
        dnpe.parse_data_directories(directories=[directory])
        if getattr(dnpe, 'net', None) is None:
            raise AnalysisError('No parseable CLR metadata directory was found')
        if getattr(dnpe.net, 'mdtables', None) is None:
            raise AnalysisError('CLR metadata tables are unavailable')
        return dnpe
    except Exception:
        dnpe.close()
        raise


def managed_members(image, query='', start=0, limit=200):
    """List/search managed TypeDef/MethodDef rows with their metadata tokens."""
    image = bytes(image or b'')
    query = str(query or '')
    if len(query) > 256:
        raise AnalysisError('Managed-member query is too long (maximum 256 characters)')
    try:
        start = max(0, int(start))
        limit = max(1, min(int(limit), 500))
    except (TypeError, ValueError) as exc:
        raise AnalysisError('Invalid managed-member page') from exc
    needle = query.casefold()
    dnpe = None
    try:
        dnpe = _open_dotnet(image)
        tables = dnpe.net.mdtables
        type_table = getattr(tables, 'TypeDef', None)
        if type_table is None:
            return {'ok': True, 'query': query, 'members': [], 'start': start,
                    'total': 0, 'has_more': False}
        result = []
        total = 0
        for type_row in getattr(type_table, 'rows', ()):
            namespace = _decode(getattr(type_row, 'TypeNamespace', ''))
            type_name = _decode(getattr(type_row, 'TypeName', ''))
            qualified_type = f'{namespace}.{type_name}' if namespace else type_name
            for method_ref in getattr(type_row, 'MethodList', ()):
                method_row = getattr(method_ref, 'row', None)
                row_index = int(getattr(method_ref, 'row_index', 0) or 0)
                if method_row is None or row_index <= 0:
                    continue
                name = _decode(getattr(method_row, 'Name', ''))
                full_name = f'{qualified_type}::{name}'
                if needle and needle not in full_name.casefold():
                    continue
                if total >= start and len(result) < limit:
                    rva = int(getattr(method_row, 'Rva', 0) or 0)
                    result.append({'type': qualified_type, 'name': name,
                                   'full_name': full_name,
                                   'token': 0x06000000 | row_index,
                                   'rva': rva, 'file_offset': _rva_to_offset(dnpe, rva) if rva else None,
                                   'has_body': bool(rva)})
                total += 1
        return {'ok': True, 'query': query, 'members': result, 'start': start,
                'total': total, 'has_more': start + len(result) < total}
    except AnalysisError:
        raise
    except Exception as exc:
        raise AnalysisError(f'Cannot enumerate CLR members: {exc}') from exc
    finally:
        if dnpe is not None:
            dnpe.close()


def managed_il(image, token):
    """Decode one MethodDef body to IL instructions; this is not C# decompilation."""
    image = bytes(image or b'')
    try:
        token = int(token, 0) if isinstance(token, str) else int(token)
    except (TypeError, ValueError) as exc:
        raise AnalysisError('Invalid metadata token') from exc
    if token >> 24 != 0x06 or (token & 0x00FFFFFF) == 0:
        raise AnalysisError('Select a MethodDef token (0x06xxxxxx)')
    dnpe = None
    try:
        from dncil.cil.body import CilMethodBody
        from dncil.cil.body.reader import CilMethodBodyReaderBytes

        dnpe = _open_dotnet(image)
        method_table = getattr(dnpe.net.mdtables, 'MethodDef', None)
        if method_table is None:
            raise AnalysisError('This assembly has no MethodDef table')
        method_index = token & 0x00FFFFFF
        if method_index > int(getattr(method_table, 'num_rows', 0) or 0):
            raise AnalysisError('MethodDef token is outside the metadata table')
        row = method_table.get_with_row_index(method_index)
        if row is None:
            raise AnalysisError('MethodDef token does not resolve to a row')
        rva = int(getattr(row, 'Rva', 0) or 0)
        if not rva:
            raise AnalysisError('This method has no managed IL body (abstract, external, or runtime-provided)')
        section = dnpe.get_section_by_rva(rva)
        offset = _rva_to_offset(dnpe, rva)
        if section is None or offset is None:
            raise AnalysisError(f'Method RVA {_hex(rva)} is not file-backed')
        section_end = int(section.PointerToRawData) + int(section.SizeOfRawData)
        max_size = min(1024 * 1024, len(image), section_end) - offset
        if max_size <= 0:
            raise AnalysisError('Method body extends beyond section data')
        header = dnpe.get_data(rva, min(12, max_size))
        if not header:
            raise AnalysisError('Method body header is unavailable')
        format_bits = header[0] & 0x03
        if format_bits == 0x02:  # tiny method header
            code_size = header[0] >> 2
            header_size = 1
        elif format_bits == 0x03:  # fat method header
            if len(header) < 12:
                raise AnalysisError('Fat method body header is truncated')
            flags_and_size = int.from_bytes(header[:2], 'little')
            header_size = ((flags_and_size >> 12) & 0x0F) * 4
            code_size = int.from_bytes(header[4:8], 'little')
            if header_size < 12 or header_size > max_size:
                raise AnalysisError('Fat method body header has an invalid size')
        else:
            raise AnalysisError('Method body has an invalid CLR header format')
        if code_size > MAX_IL_CODE_BYTES:
            raise AnalysisError('Method IL body exceeds the 256 KiB inspection limit')
        if header_size + code_size > max_size:
            raise AnalysisError('Method IL body is truncated in the file')
        body_data = dnpe.get_data(rva, max_size)
        body = CilMethodBody(CilMethodBodyReaderBytes(body_data))
        instructions = []
        for insn in body.instructions[:MAX_IL_INSTRUCTIONS]:
            instructions.append({
                'offset': int(insn.offset) - int(body.header_size),
                'bytes': insn.get_bytes().hex(' ').upper(),
                'opcode': str(insn.mnemonic),
                'operand': str(insn.operand) if insn.operand is not None else '',
            })
        return {'ok': True, 'token': _hex(token), 'name': _decode(getattr(row, 'Name', '')),
                'rva': rva, 'file_offset': offset, 'code_size': int(body.code_size),
                'header_size': int(body.header_size), 'max_stack': int(body.max_stack),
                'instructions': instructions,
                'truncated': len(body.instructions) > MAX_IL_INSTRUCTIONS,
                'note': 'Managed IL listing only; no C# decompilation or runtime analysis.'}
    except AnalysisError:
        raise
    except ImportError as exc:
        raise AnalysisError('dncil is not installed; install the analysis extras to read IL') from exc
    except Exception as exc:
        raise AnalysisError(f'Cannot decode MethodDef IL: {exc}') from exc
    finally:
        if dnpe is not None:
            dnpe.close()
