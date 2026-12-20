"""Platform layer: one desktop API, an implementation per OS.

    from steadesk.platform import get_desktop
    desktop = get_desktop()      # WindowsDesktop or MacDesktop

Only `windows.py` may import Windows modules (win32*, ctypes.windll, steadesk.uia);
only `macos.py` may import pyobjc. Everything else talks to `BaseDesktop`.
"""

from __future__ import annotations

import sys

from steadesk.platform.base import BaseDesktop, ScreenSize

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"


def desktop_class() -> type[BaseDesktop]:
    if IS_WINDOWS:
        from steadesk.platform.windows import WindowsDesktop

        return WindowsDesktop
    if IS_MACOS:
        from steadesk.platform.macos import MacDesktop

        return MacDesktop
    raise RuntimeError(f"Steadesk's desktop control supports Windows and macOS, not {sys.platform}.")


def get_desktop() -> BaseDesktop:
    return desktop_class()()


__all__ = ["BaseDesktop", "ScreenSize", "IS_WINDOWS", "IS_MACOS", "desktop_class", "get_desktop"]
