"""macOS desktop control: pyautogui for input, AppKit/Quartz (pyobjc) for apps and
display info, `open`/`osascript` for launching and window placement, zsh for the shell.

Needs the Accessibility and Screen Recording permissions (see permissions.py).
"""

from __future__ import annotations

import getpass
import logging
import os
import platform
import subprocess
from dataclasses import replace
from pathlib import Path
from time import sleep

from rapidfuzz import process, utils

from steadesk.auth.api_keys import env_without_secrets
from steadesk.safety.gui import Target
from steadesk.platform.base import BaseDesktop, ScreenSize

logger = logging.getLogger(__name__)

APP_DIRS = [
    Path("/Applications"),
    Path("/Applications/Utilities"),
    Path("/System/Applications"),
    Path("/System/Applications/Utilities"),
    Path.home() / "Applications",
]

# Letters that form editing shortcuts. A model used to Windows often sends
# "ctrl+c"; on macOS that means nothing, so ctrl+<letter> becomes cmd+<letter>.
# Other ctrl combos (ctrl+tab, ctrl+left for Spaces...) are left alone.
CMD_LETTERS = set("acvxzyfstwnopqlrhmkbiud")


def _child_env() -> dict[str, str]:
    """UTF-8 locale, and none of Steadesk's own secrets."""
    return {**env_without_secrets(), "LANG": "en_US.UTF-8", "LC_ALL": "en_US.UTF-8"}


def _appkit():
    try:
        import AppKit  # pyobjc-framework-Cocoa

        return AppKit
    except ImportError:
        return None


_ROLES = {
    "AXButton": "button", "AXMenuButton": "button", "AXLink": "link", "AXMenuItem": "menuitem",
    "AXMenuBarItem": "menuitem", "AXCheckBox": "checkbox", "AXRadioButton": "radio", "AXPopUpButton": "popup",
    "AXTabButton": "tab", "AXStaticText": "text", "AXTextField": "text", "AXTextArea": "text", "AXComboBox": "text",
    "AXSearchField": "text",
}


def _ax(element, attribute: str):
    from ApplicationServices import AXUIElementCopyAttributeValue

    error, value = AXUIElementCopyAttributeValue(element, attribute, None)
    return value if error == 0 else None


def _ax_label(element) -> str:
    for attribute in ("AXTitle", "AXDescription", "AXHelp", "AXValue", "AXPlaceholderValue"):
        value = _ax(element, attribute)
        # Long text is content (a document, a message), not the name of a control
        if isinstance(value, str) and value.strip() and len(value) <= 120:
            return value.strip()
    return ""


class MacDesktop(BaseDesktop):
    shell_name = "zsh"
    primary_modifier = "command"

    def execute_command(self, command: str) -> tuple[str, int]:
        try:
            # Login shell so Homebrew tools (fd, rg) from ~/.zprofile are on PATH.
            result = subprocess.run(
                ["/bin/zsh", "-l", "-c", command],
                capture_output=True, text=True, errors="replace", timeout=25,
                cwd=os.path.expanduser("~"), env=_child_env(),
            )
            output = result.stdout
            if result.stderr.strip():
                output = f"{output}\n{result.stderr}" if output.strip() else result.stderr
            return output, result.returncode
        except subprocess.TimeoutExpired:
            return "Command timed out after 25 seconds.", 1
        except OSError as e:
            return f"Command failed to start: {e}", 1

    def get_screen_size(self) -> ScreenSize:
        import pyautogui as pg

        w, h = pg.size()
        return ScreenSize(int(w), int(h))

    # ── Keyboard ─────────────────────────────────────────────────────────

    def map_shortcut(self, keys: list[str]) -> list[str]:
        keys = [self.normalize_key(k) for k in keys]
        mods = {"ctrl", "shift", "alt", "command", "win"}
        letters = [k for k in keys if k not in mods]
        if "ctrl" in keys and "command" not in keys and len(letters) == 1 and letters[0] in CMD_LETTERS:
            keys = ["command" if k == "ctrl" else k for k in keys]
        return ["command" if k == "win" else ("option" if k == "alt" else k) for k in keys]

    def type(self, text, caret_position="idle", clear="false", press_enter="false"):
        import pyautogui as pg

        # Home/End scroll the document in most macOS apps; cmd+arrow moves the caret.
        if caret_position == "start":
            pg.hotkey("command", "left")
        elif caret_position == "end":
            pg.hotkey("command", "right")
        super().type(text, "idle", clear, press_enter)

    def _wheel(self, direction, times):
        import pyautogui as pg

        # One "line" is a small step on macOS; 3 lines ≈ one mouse-wheel notch on Windows.
        amount = times * 3
        if direction in ("up", "down"):
            pg.scroll(amount if direction == "up" else -amount)
        else:
            pg.hscroll(amount if direction == "right" else -amount)

    # ── Clipboard ────────────────────────────────────────────────────────

    def get_clipboard(self) -> str:
        try:
            return subprocess.run(["pbpaste"], capture_output=True, text=True, env=_child_env(), timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return ""

    def set_clipboard(self, text: str) -> None:
        subprocess.run(["pbcopy"], input=text, text=True, env=_child_env(), timeout=5)

    # ── What is on screen ────────────────────────────────────────────────

    def windows(self):
        try:
            import Quartz

            found = Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
        except ImportError:
            return []
        out = []
        for w in found or []:
            # Layer 0 is ordinary windows; above it are menus, the Dock and overlays
            if w.get("kCGWindowLayer") == 0 and w.get("kCGWindowAlpha", 1) > 0:
                b = w["kCGWindowBounds"]
                out.append((int(w["kCGWindowOwnerPID"]), str(w.get("kCGWindowOwnerName") or ""),
                            (int(b["X"]), int(b["Y"]), int(b["Width"]), int(b["Height"]))))
        return out

    def _app_name(self, pid: int) -> str:
        AppKit = _appkit()
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if AppKit else None
        return str(app.localizedName() or "") if app else ""

    def inspect_point(self, x, y):
        window = next(((pid, name) for pid, name, (wx, wy, w, h) in self.windows()
                       if wx <= x < wx + w and wy <= y < wy + h), None)
        fallback = Target(app=window[1], pid=window[0]) if window else None
        try:
            from ApplicationServices import (
                AXUIElementCopyElementAtPosition, AXUIElementCreateSystemWide, AXUIElementSetMessagingTimeout,
            )

            system = AXUIElementCreateSystemWide()
            AXUIElementSetMessagingTimeout(system, 1.0)
            error, element = AXUIElementCopyElementAtPosition(system, float(x), float(y), None)
            return self._describe(element) if error == 0 and element is not None else fallback
        except Exception as exc:
            logger.warning("Could not read what is under the pointer: %s", exc)
            return fallback

    def focused_target(self):
        front = next(iter(self.windows()), None)
        if front is None:
            return None
        pid, name, _ = front
        fallback = Target(app=name, pid=pid)
        try:
            from ApplicationServices import AXUIElementCreateApplication, AXUIElementSetMessagingTimeout

            app = AXUIElementCreateApplication(pid)
            AXUIElementSetMessagingTimeout(app, 1.0)
            element = _ax(app, "AXFocusedUIElement")
            target = self._describe(element) if element is not None else fallback
            window = _ax(app, "AXFocusedWindow")
            button = _ax(window, "AXDefaultButton") if window is not None else None
            return replace(target, default_button=_ax_label(button) if button is not None else "")
        except Exception as exc:
            logger.warning("Could not read what has the focus: %s", exc)
            return fallback

    def _describe(self, element) -> Target:
        from ApplicationServices import AXUIElementGetPid

        _, pid = AXUIElementGetPid(element, None)
        role, label = "", ""
        secure = _ax(element, "AXSubrole") == "AXSecureTextField"
        # The words or icon inside a button are elements of their own: look up to the button
        node = element
        for depth in range(4):
            if node is None:
                break
            found = _ROLES.get(_ax(node, "AXRole") or "", "")
            if found and found != "text":
                role, label = found, _ax_label(node) or label
                break
            if depth == 0:
                role, label = found, _ax_label(node)
            node = _ax(node, "AXParent")
        return Target(app=self._app_name(pid), pid=int(pid), role=role, label=label, secure=secure)

    def activate_pid(self, pid):
        AppKit = _appkit()
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(pid) if AppKit else None
        if app:
            app.activateWithOptions_(0)
            sleep(0.3)

    # ── Apps ─────────────────────────────────────────────────────────────

    def installed_apps(self) -> dict[str, Path]:
        apps: dict[str, Path] = {}
        for folder in APP_DIRS:
            try:
                for bundle in folder.glob("*.app"):
                    apps.setdefault(bundle.stem, bundle)
            except OSError:
                continue
        return apps

    def _running(self):
        AppKit = _appkit()
        if AppKit is None:
            return []
        workspace = AppKit.NSWorkspace.sharedWorkspace()
        return [a for a in workspace.runningApplications()
                if a.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular and a.localizedName()]

    def running_app_names(self) -> list[str]:
        names = [str(a.localizedName()) for a in self._running()]
        if names:
            return names
        out, status = self.execute_command(
            "osascript -e 'tell application \"System Events\" to get name of every process whose background only is false'")
        return [n.strip() for n in out.split(",")] if status == 0 else []

    def launch_app(self, name: str) -> tuple[str, int]:
        apps = self.installed_apps()
        match = process.extractOne(name, list(apps), score_cutoff=70, processor=utils.default_process)
        target = str(apps[match[0]]) if match else name
        result = subprocess.run(["open", "-a", target], capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            return f"{name} not found in Applications. ({result.stderr.strip()})", 1
        return f"Opening {match[0] if match else name}.", 0

    def switch_app(self, name: str) -> tuple[str, int]:
        running = self._running()
        names = [str(a.localizedName()) for a in running]
        match = process.extractOne(name, names, score_cutoff=70, processor=utils.default_process) if names else None
        if match:
            app = running[names.index(match[0])]
            app.unhide()
            app.activateWithOptions_(0)
            sleep(0.3)
            return f"Switched to {match[0]}.", 0
        # Not running (or AppKit unavailable): `open -a` launches or focuses it.
        result = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=15)
        if result.returncode != 0:
            return f"Application {name} is not running and could not be found.", 1
        return f"Brought {name} to the front.", 0

    def resize_app(self, size=None, loc=None) -> tuple[str, int]:
        if size is None and loc is None:
            return "Give a size and/or loc to resize the front window.", 1
        parts = []
        if loc is not None:
            parts.append(f"set position of window 1 to {{{int(loc[0])}, {int(loc[1])}}}")
        if size is not None:
            parts.append(f"set size of window 1 to {{{int(size[0])}, {int(size[1])}}}")
        script = ("tell application \"System Events\" to tell (first application process whose frontmost is true)\n"
                  + "\n".join(parts) + "\nreturn name\nend tell")
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            return f"Could not move/resize the window: {result.stderr.strip()} (Accessibility permission needed).", 1
        return f"{result.stdout.strip()} window moved/resized.", 0

    # ── System info for the prompt ───────────────────────────────────────

    def os_description(self) -> str:
        version = platform.mac_ver()[0] or platform.release()
        return f"macOS {version} ({platform.machine()})"

    def user_description(self) -> str:
        user = getpass.getuser()
        groups, _ = self.execute_command("id -Gn")
        return f"{user} ({'administrator' if 'admin' in groups.split() else 'standard user'})"

    def display_scale(self) -> float:
        AppKit = _appkit()
        if AppKit is not None:
            screen = AppKit.NSScreen.mainScreen()
            if screen is not None:
                return float(screen.backingScaleFactor())
        return 1.0

    def get_default_language(self) -> str:
        AppKit = _appkit()
        if AppKit is not None:
            ident = str(AppKit.NSLocale.currentLocale().localeIdentifier()).split("@")[0]
            english = AppKit.NSLocale.alloc().initWithLocaleIdentifier_("en")
            name = english.localizedStringForLocaleIdentifier_(ident)
            return str(name or ident)
        return "English"
