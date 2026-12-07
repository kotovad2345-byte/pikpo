"""Запуск программы «Кучность» (графический интерфейс)."""

import sys

from kuchnost.__main__ import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
