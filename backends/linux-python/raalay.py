# raalay.py — entry point tipis: python3 raalay.py [--port N] [--dir PATH]
# Isi asli pindah ke raalay/main.py biar `python -m raalay` dan console-script
# pip jalan sama persis (satu sumber, bukan duplikasi).
import os
import sys

# biar jalan dari manapun: cwd agnostic
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from raalay.main import main  # noqa: E402

if __name__ == "__main__":
    main()