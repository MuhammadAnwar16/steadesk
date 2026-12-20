"""Compatibility shim. Desktop control moved to `steadesk.platform`.

`Desktop` is the base type for annotations; create one with `steadesk.platform.get_desktop()`.
"""

from steadesk.platform import BaseDesktop as Desktop, get_desktop

__all__ = ["Desktop", "get_desktop"]
