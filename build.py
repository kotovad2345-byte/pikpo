"""Сборка исполняемого файла PyInstaller (Windows / Linux).

    pip install pyinstaller
    python build.py              # папка dist/Kuchnost с Kuchnost.exe (быстрый запуск)
    python build.py --onefile    # один файл dist/Kuchnost.exe (запуск медленнее)

Собирать нужно на той ОС, для которой нужен файл: .exe — в Windows,
исполняемый файл для Astra Linux — в Linux.
"""

import os
import subprocess
import sys

SEP = os.pathsep        # ';' в Windows, ':' в Linux

args = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
    "--name", "Kuchnost",
    "--windowed",
    "--add-data", f"kuchnost/profiles{SEP}kuchnost/profiles",
    "--add-data", f"kuchnost/assets{SEP}kuchnost/assets",
]
if "--onefile" in sys.argv:
    args.append("--onefile")
args.append("run.py")
print(" ".join(args))
sys.exit(subprocess.call(args))
