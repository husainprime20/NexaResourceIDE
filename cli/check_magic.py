import pefile
import struct

def check_magic():
    with open("D:/BlueStacks_msi5/HD-Player.exe", "rb") as f:
        data = f.read()

    # Pool 3 sample at raw 0x107cc2e
    pos = 0x107cc2e
    print(f"Pool 3 sample at raw 0x{pos:x}:")
    print(f"  Bytes 0-7: {data[pos:pos+8].hex()}")
    print(f"  Bytes 4-11: {data[pos+4:pos+12].hex()}")
    print(f"  Bytes 8-15: {data[pos+8:pos+16].hex()}")
    
    # Check for zstd magic at offset 8
    if data[pos+8:pos+12] == b'\x28\xB5\x2F\xFD':
        print("  Found zstd magic at offset 8")

    # Pool 1 sample at raw 0xe461de
    pos1 = 0xe461de
    print(f"Pool 1 sample at raw 0x{pos1:x}:")
    print(f"  Bytes 0-7: {data[pos1:pos1+8].hex()}")
    print(f"  Bytes 4-11: {data[pos1+4:pos1+12].hex()}")
    print(f"  Bytes 8-15: {data[pos1+8:pos1+16].hex()}")
    
    # Check for zstd magic at offset 8 in Pool 1
    if data[pos1+8:pos1+12] == b'\x28\xB5\x2F\xFD':
        print("  Found zstd magic at offset 8")

if __name__ == "__main__":
    check_magic()
