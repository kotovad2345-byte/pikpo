"""Получение изображения со сканера.

Windows — через WIA (Windows Image Acquisition), нужен пакет pywin32.
Linux (в т.ч. Astra Linux) — через SANE, нужен пакет python-sane
(apt: python3-sane) и драйвер сканера в SANE.

Если прямое сканирование недоступно, программа работает через «папку
наблюдения»: штатная программа сканера сохраняет файл в папку, «Кучность»
подхватывает его автоматически (см. ui/main_window.py, QFileSystemWatcher).
"""

from __future__ import annotations

import os
import sys
import tempfile
from typing import Optional

import numpy as np

from ..vision.detection import load_image


class ScannerError(RuntimeError):
    pass


def available_backend() -> Optional[str]:
    if sys.platform.startswith("win"):
        try:
            import win32com.client  # noqa: F401
            return "wia"
        except ImportError:
            return None
    try:
        import sane  # noqa: F401
        return "sane"
    except ImportError:
        return None


def scan(dpi: int = 150, device: Optional[str] = None) -> np.ndarray:
    """Отсканировать лист в цвете и вернуть изображение BGR."""
    backend = available_backend()
    if backend == "wia":
        return _scan_wia(dpi)
    if backend == "sane":
        return _scan_sane(dpi, device)
    raise ScannerError("Прямое сканирование недоступно: установите pywin32 (Windows) или "
                       "python3-sane (Linux) либо используйте «папку наблюдения».")


def _scan_wia(dpi: int) -> np.ndarray:
    import win32com.client
    WIA_FORMAT_PNG = "{B96B3CAF-0728-11D3-9D7B-0000F81EF32E}"
    try:
        dlg = win32com.client.Dispatch("WIA.CommonDialog")
        dev = dlg.ShowSelectDevice(1, False, False)      # 1 — сканер
        item = dev.Items[1]
        props = {p.Name: p for p in item.Properties}
        for name, value in (("Horizontal Resolution", dpi), ("Vertical Resolution", dpi),
                            ("Current Intent", 1)):      # 1 — цветное изображение
            if name in props:
                try:
                    props[name].Value = value
                except Exception:
                    pass
        img = dlg.ShowTransfer(item, WIA_FORMAT_PNG, False)
    except Exception as e:
        raise ScannerError(f"Ошибка сканирования (WIA): {e}") from e
    path = os.path.join(tempfile.gettempdir(), "kuchnost_scan.png")
    if os.path.exists(path):
        os.remove(path)
    img.SaveFile(path)
    return load_image(path)


def _scan_sane(dpi: int, device: Optional[str]) -> np.ndarray:
    import sane
    try:
        sane.init()
        devs = sane.get_devices()
        if not devs:
            raise ScannerError("SANE: сканер не найден")
        dev = sane.open(device or devs[0][0])
        try:
            dev.mode = "color"
        except Exception:
            pass
        try:
            dev.resolution = dpi
        except Exception:
            pass
        pil = dev.scan()
        dev.close()
    except ScannerError:
        raise
    except Exception as e:
        raise ScannerError(f"Ошибка сканирования (SANE): {e}") from e
    rgb = np.asarray(pil.convert("RGB"))
    return rgb[:, :, ::-1].copy()
