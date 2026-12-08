#!/usr/bin/env python3
"""Build the NexaResource IDE Windows executable.

Usage:
    python build_exe.py            # build into dist/NexaResourceIDE.exe
    python build_exe.py --clean    # wipe build/ and dist/ first

Must be run on Windows (PyInstaller targets the host OS). On Linux/macOS it
builds a host binary purely as a packaging sanity check.
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(ROOT, "dist")
BUILD = os.path.join(ROOT, "build")


def main():
    if "--clean" in sys.argv:
        for d in (BUILD, DIST):
            if os.path.isdir(d):
                shutil.rmtree(d)
                print(f"removed {d}")

    if sys.platform != "win32":
        print(f"NOTE: host is {sys.platform}, not Windows — this produces a host "
              f"binary for validation only, not NexaResourceIDE.exe.\n")

    # Ensure build deps exist
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet",
                           "pywebview", "pefile", "zstandard", "pyelftools", "pyinstaller"])

    print("Running PyInstaller…")
    subprocess.check_call([sys.executable, "-m", "PyInstaller",
                           "--noconfirm", "--clean",
                           os.path.join(ROOT, "NexaResourceIDE.spec")],
                          cwd=ROOT)

    out = os.path.join(DIST, "NexaResourceIDE.exe" if sys.platform == "win32" else "NexaResourceIDE")
    if not os.path.isfile(out):
        raise SystemExit(f"Build finished but {out} is missing")
    size_mb = os.path.getsize(out) / (1024 * 1024)
    print(f"\nOK: {out}  ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
