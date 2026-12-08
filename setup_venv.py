import sys
import subprocess
import os

def create_venv():
    """Create a new virtual environment in D:/qray/venv"""
    if not os.path.exists("D:/qray/venv"):
        print("Creating virtual environment...")
        subprocess.run([sys.executable, "-m", "venv", "D:/qray/venv"])
    else:
        print("Virtual environment already exists")

def install_pyside6():
    """Install PySide6 in the virtual environment"""
    venv_python = "D:/qray/venv/Scripts/python.exe"
    print(f"Installing PySide6 in {venv_python}...")
    subprocess.run([venv_python, "-m", "pip", "install", "--no-cache-dir", "PySide6", "pefile", "pyelftools", "zstandard"])

def main():
    create_venv()
    install_pyside6()

if __name__ == "__main__":
    main()