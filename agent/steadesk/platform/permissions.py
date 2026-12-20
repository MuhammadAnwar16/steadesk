"""OS permissions the agent needs (macOS: Accessibility and Screen Recording).

macOS attributes these to the *responsible* app: when the desktop app starts the
backend, the permission belongs to Steadesk.app (in development, to the Electron
binary or the terminal running Python). Checks go through ctypes so they work
without pyobjc.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import sys
from dataclasses import asdict, dataclass

_SETTINGS = "x-apple.systempreferences:com.apple.preference.security?"


@dataclass(frozen=True)
class Permission:
    id: str
    label: str
    description: str
    granted: bool
    settings_url: str

    def to_dict(self) -> dict:
        return asdict(self)


def _framework(name: str):
    path = ctypes.util.find_library(name) or f"/System/Library/Frameworks/{name}.framework/{name}"
    return ctypes.cdll.LoadLibrary(path)


def accessibility_granted() -> bool:
    if sys.platform != "darwin":
        return True
    try:
        lib = _framework("ApplicationServices")
        lib.AXIsProcessTrusted.restype = ctypes.c_bool
        return bool(lib.AXIsProcessTrusted())
    except OSError:
        return False


def screen_recording_granted() -> bool:
    if sys.platform != "darwin":
        return True
    try:
        lib = _framework("CoreGraphics")
        lib.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        return bool(lib.CGPreflightScreenCaptureAccess())
    except (OSError, AttributeError):
        return False


def _request_accessibility() -> None:
    """Show the system 'allow accessibility' prompt (AXIsProcessTrustedWithOptions with prompt=true)."""
    cf = _framework("CoreFoundation")
    ax = _framework("ApplicationServices")
    cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    cf.CFDictionaryCreate.restype = ctypes.c_void_p
    cf.CFDictionaryCreate.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                                      ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    key = cf.CFStringCreateWithCString(None, b"AXTrustedCheckOptionPrompt", 0x08000100)  # UTF-8
    true = ctypes.c_void_p.in_dll(cf, "kCFBooleanTrue")
    keys = (ctypes.c_void_p * 1)(key)
    values = (ctypes.c_void_p * 1)(true.value)
    callbacks_k = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryKeyCallBacks"))
    callbacks_v = ctypes.addressof(ctypes.c_char.in_dll(cf, "kCFTypeDictionaryValueCallBacks"))
    options = cf.CFDictionaryCreate(None, keys, values, 1, callbacks_k, callbacks_v)
    ax.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
    ax.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
    try:
        ax.AXIsProcessTrustedWithOptions(options)
    finally:
        cf.CFRelease(options)
        cf.CFRelease(key)


def _request_screen_recording() -> None:
    lib = _framework("CoreGraphics")
    lib.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
    lib.CGRequestScreenCaptureAccess()


def status() -> list[Permission]:
    if sys.platform != "darwin":
        return []
    return [
        Permission(
            id="accessibility",
            label="Accessibility",
            description="Lets Steadesk click, type and switch apps for you.",
            granted=accessibility_granted(),
            settings_url=_SETTINGS + "Privacy_Accessibility",
        ),
        Permission(
            id="screen_recording",
            label="Screen Recording",
            description="Lets Steadesk take screenshots so it can see what's on screen.",
            granted=screen_recording_granted(),
            settings_url=_SETTINGS + "Privacy_ScreenCapture",
        ),
    ]


def request(permission_id: str) -> bool:
    """Ask macOS to show its prompt. Returns False for an unknown id."""
    actions = {"accessibility": _request_accessibility, "screen_recording": _request_screen_recording}
    action = actions.get(permission_id)
    if action is None:
        return False
    if sys.platform == "darwin":
        try:
            action()
        except (OSError, AttributeError, ValueError):
            pass  # the UI falls back to opening System Settings
    return True
