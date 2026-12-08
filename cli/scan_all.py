import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + '/..')
from core.binary import find_qres_in_pe

def scan_directory(root):
    for dirpath, dirnames, filenames in os.walk(root):
        for fname in filenames:
            if fname.lower().endswith(('.exe', '.dll', '.bin')):
                path = os.path.join(dirpath, fname)
                try:
                    res = find_qres_in_pe(path)
                    if res:
                        print(f"FOUND: {path}")
                        print(f"  Section: {res['section']}, Offset: {hex(res['absolute_offset'])}")
                except Exception as e:
                    print(f"Error scanning {path}: {e}")
                    continue

if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    print(f"Scanning {root} for Qt resources...")
    scan_directory(root)
