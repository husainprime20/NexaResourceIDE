import sys
import os
from core.binary import find_qres_in_pe

def main():
    if len(sys.argv) < 2:
        print("Usage: python -m cli.extract <path_to_qt_exe>")
        return

    path = sys.argv[1]
    if not os.path.exists(path):
        print("File not found.")
        return

    print(f"Scanning {path}...")
    res = find_qres_in_pe(path)

    if res:
        print(f"Found potential qres header at: {hex(res['absolute_offset'])}")
    else:
        print("No qres blob found in PE sections.")

if __name__ == "__main__":
    main()
