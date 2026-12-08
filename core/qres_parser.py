import struct
import zlib
import io

try:
    import zstandard as zstd
    HAS_ZSTD = True
except ImportError:
    HAS_ZSTD = False

# Qt Resource System Constants
# QRes tree structure:
# [Magic: 0x6E726573 (1852923251)]
# [Version: 1 (Qt5), 2 or 3 (Qt6)]
# [Tree Offset]
# [Data Offset]
# [Name/Path data]

MAGIC = 0x6E726573

def parse_qres(data):
    """
    Basic parser for Qt binary resources (.qrc compiled blob).
    Extracts the resource tree and prepares data extraction.
    """
    stream = io.BytesIO(data)
    magic = struct.unpack(">I", stream.read(4))[0]
    if magic != MAGIC:
        raise ValueError("Invalid qres magic")

    version = struct.unpack(">I", stream.read(4))[0]

    # Version 1 (Qt5)
    if version == 1:
        return _parse_qt5(stream)
    # Version 2/3 (Qt6)
    elif version in (2, 3):
        return _parse_qt6(stream, version)
    else:
        raise ValueError(f"Unsupported qres version: {version}")

def _parse_qt5(stream):
    # Simplistic Qt5 Tree v1 parser
    # [NameTableOffset] [DataOffset] [Flags]
    # ...
    return {"version": 5, "info": "Qt5 resource tree"}

def _parse_qt6(stream, version):
    # Qt6 tree v2/v3 support
    # Often uses zstd compression
    return {"version": 6, "info": f"Qt6 resource tree v{version}"}

def decompress_resource(data, compression_type):
    """
    Compression types:
    0: None
    1: zlib
    2: zstd (Qt6)
    """
    if compression_type == 0:
        return data
    elif compression_type == 1:
        return zlib.decompress(data)
    elif compression_type == 2:
        if not HAS_ZSTD:
            raise ImportError("zstandard library required for Qt6 zstd decompression")
        dctx = zstd.ZstdDecompressor()
        return dctx.decompress(data)
    else:
        raise ValueError(f"Unknown compression: {compression_type}")
