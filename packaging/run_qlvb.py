"""Điểm vào cho PyInstaller (QLVB.exe)."""
import sys

from qlvb.desktop.launcher import main

if __name__ == "__main__":
    sys.exit(main() or 0)
