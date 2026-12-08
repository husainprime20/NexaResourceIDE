import pefile
import os

def find_qres_in_pe(file_path):
    """
    Scans a Windows PE file for the Qt resource magic signature (0x6E726573).
    Checks all sections, not just .rsrc.
    """
    try:
        pe = pefile.PE(file_path)
        magic = b"\x6E\x72\x65\x73"  # qres signature

        for section in pe.sections:
            try:
                name = section.Name.decode('utf-8', errors='ignore').rstrip('\x00')
                data = section.get_data()
                offset = data.find(magic)
                if offset != -1:
                    return {
                        "section": name,
                        "section_offset": offset,
                        "absolute_offset": section.PointerToRawData + offset,
                        "section_size": section.SizeOfRawData
                    }
            except Exception:
                continue

        # Fallback: scan entire file raw bytes
        try:
            with open(file_path, 'rb') as f:
                raw = f.read()
            offset = raw.find(magic)
            if offset != -1:
                return {
                    "section": "raw_file",
                    "section_offset": offset,
                    "absolute_offset": offset,
                    "section_size": len(raw)
                }
        except Exception as e:
            print(f"Error scanning raw file: {e}")

        return None
    except Exception as e:
        print(f"Error parsing PE: {e}")
        return None

def find_qres_in_elf(file_path):
    """
    Placeholder for ELF parsing (Linux).
    """
    # Use pyelftools to find .rodata sections
    return None
