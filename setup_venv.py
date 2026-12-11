import sys
import subprocess
import os

def create_venv():
    """Create a new virtual environment in ./venv (NexaResource IDE)"""
    venv_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "venv")
    if not os.path.exists(venv_dir):
        print("Creating virtual environment...")
        subprocess.run([sys.executable, "-m", "venv", venv_dir])
    else:
        print("Virtual environment already exists")

def install_pyside6():
    """Install PySide6 in the virtual environment"""
    base = os.path.dirname(os.path.abspath(__file__))
    venv_python = os.path.join(base, "venv", "Scripts", "python.exe") if os.name == "nt" else os.path.join(base, "venv", "bin", "python")
    print(f"Installing PySide6 in {venv_python}...")
    subprocess.run([venv_python, "-m", "pip", "install", "--no-cache-dir", "PySide6",
                    "pefile", "pyelftools", "zstandard", "capstone", "dnfile", "dncil"])

def main():
    create_venv()
    install_pyside6()

if __name__ == "__main__":
    main()