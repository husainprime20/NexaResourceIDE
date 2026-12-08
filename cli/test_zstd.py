import zstandard
import pefile
import struct

def test_zstd_decompress():
    with open("D:/BlueStacks_msi5/HD-Player.exe", "rb") as f:
        data = f.read()
    # Pool 3 sample at raw 0x107cc2e
    pos = 0x107cc2e
    sample = data[pos:pos+32]
    print(f"Sample bytes: {sample.hex()}")
    
    try:
        dctx = zstandard.ZstdDecompressor()
        decompressed = dctx.decompress(sample)
        print(f"Decompressed: {decompressed.hex()}")
    except Exception as e:
        print(f"Decompression failed: {e}")

if __name__ == "__main__":
    test_zstd_decompress()
