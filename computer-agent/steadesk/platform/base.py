"""OS-independent desktop control.

`BaseDesktop` implements everything that works the same on every OS — screenshot
scaling, coordinate mapping, mouse and keyboard input through pyautogui, and the
`app` tool dispatcher — and leaves the OS-specific parts (shell, apps and windows,
clipboard, system info) to `WindowsDesktop` and `MacDesktop`.

Coordinates: the model sees a downscaled screenshot (`render_size()`, aspect ratio
preserved) and answers in that space. `upscale_loc` maps those coordinates to the
OS's *logical* screen coordinates, which is what pyautogui expects. On a Retina Mac
the raw screenshot has 2x the pixels of the logical screen; downscaling from the
screenshot and upscaling to logical size handles that without special cases.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass
from time import sleep
from typing import Iterator, Literal, Optional

from PIL import Image
from rapidfuzz import process, utils

from steadesk.safety.gui import Target, app_is_blocked
from steadesk.settings import Settings

logger = logging.getLogger(__name__)

# Longest edges sent to the model. 1280x800 keeps text legible while staying in
# the range computer-use models are trained on.
MAX_RENDER_W = 1280
MAX_RENDER_H = 800


@dataclass(frozen=True)
class ScreenSize:
    width: int
    height: int


class BaseDesktop(ABC):
    #: Shown to the model and used for the shell tool's description.
    shell_name: str = "shell"
    #: The "command" modifier for editing shortcuts (ctrl on Windows, command on macOS).
    primary_modifier: str = "ctrl"

    def __init__(self) -> None:
        self.settings = Settings()  # the agent loop sets the user's; covers blocked apps in screenshots
        self.desktop_state = None  # kept for the dormant accessibility-tree code paths
        import pyautogui as pg

        # No corner-abort: the agent legitimately clicks screen corners (e.g. the
        # macOS Apple menu). Users stop the agent from the app instead.
        pg.FAILSAFE = False
        pg.PAUSE = 0.0

    # ── OS-specific ──────────────────────────────────────────────────────

    @abstractmethod
    def execute_command(self, command: str) -> tuple[str, int]:
        """Run a shell command in the user's home directory. Returns (output, exit code)."""

    @abstractmethod
    def get_screen_size(self) -> ScreenSize:
        """Logical screen size (the coordinate space pyautogui uses)."""

    @abstractmethod
    def launch_app(self, name: str) -> tuple[str, int]: ...

    @abstractmethod
    def switch_app(self, name: str) -> tuple[str, int]: ...

    @abstractmethod
    def resize_app(self, size: tuple[int, int] | None = None, loc: tuple[int, int] | None = None) -> tuple[str, int]: ...

    @abstractmethod
    def running_app_names(self) -> list[str]: ...

    @abstractmethod
    def get_clipboard(self) -> str: ...

    @abstractmethod
    def set_clipboard(self, text: str) -> None: ...

    @abstractmethod
    def os_description(self) -> str: ...

    @abstractmethod
    def user_description(self) -> str: ...

    @abstractmethod
    def display_scale(self) -> float: ...

    @abstractmethod
    def get_default_language(self) -> str: ...

    # ── What is on screen (for the safety rules) ─────────────────────────
    # Best effort: None means the OS couldn't tell. Points are screen coordinates.

    def inspect_point(self, x: int, y: int) -> Target | None:
        return None

    def focused_target(self) -> Target | None:
        """The control that would receive typing."""
        return None

    def windows(self) -> list[tuple[int, str, tuple[int, int, int, int]]]:
        """Visible windows, front to back: (pid, app name, (x, y, width, height))."""
        return []

    def activate_pid(self, pid: int) -> None:
        """Bring an app back to the front."""

    def target_at(self, loc) -> Target | None:
        """What is at a point of the screenshot."""
        if loc is None or self.validate_loc(tuple(loc)):
            return None  # the action itself reports the bad location
        return self.inspect_point(*self.upscale_loc(loc))

    def target_under_cursor(self) -> Target | None:
        return self.inspect_point(*self.cursor())

    def cursor(self) -> tuple[int, int]:
        import pyautogui as pg

        x, y = pg.position()
        return int(x), int(y)

    @contextmanager
    def auto_minimize(self) -> Iterator[None]:
        """Hide Steadesk's own window while the agent works (no-op unless overridden)."""
        yield

    def _wheel(self, direction: Literal["up", "down", "left", "right"], times: int) -> None:
        import pyautogui as pg

        if direction in ("up", "down"):
            pg.scroll(times if direction == "up" else -times)
        else:
            pg.hscroll(times if direction == "right" else -times)

    # ── Screenshots and coordinates ──────────────────────────────────────

    def render_size(self) -> ScreenSize:
        screen = self.get_screen_size()
        scale = min(MAX_RENDER_W / screen.width, MAX_RENDER_H / screen.height, 1.0)
        return ScreenSize(round(screen.width * scale), round(screen.height * scale))

    def get_screenshot(self) -> Image.Image:
        import pyautogui as pg

        windows = self.windows() if self.settings.blocked_apps else []
        return self.cover_blocked(pg.screenshot(), windows)

    def cover_blocked(self, image: Image.Image, windows) -> Image.Image:
        """Grey out the visible parts of apps the user blocked."""
        hidden = [app_is_blocked(name, self.settings) is not None for _, name, _ in windows]
        if not any(hidden):
            return image
        mask = Image.new("1", image.size, 0)
        scale = image.width / self.get_screen_size().width
        # Back to front, so a window in front of a blocked one stays visible
        for (_, _, (x, y, w, h)), hide in reversed(list(zip(windows, hidden))):
            mask.paste(1 if hide else 0, tuple(round(v * scale) for v in (x, y, x + w, y + h)))
        image = image.convert("RGB")
        image.paste((90, 96, 94), mask=mask)
        return image

    def scale_image(self) -> Image.Image:
        """Screenshot at render size: what the model sees and points at."""
        render = self.render_size()
        return self.get_screenshot().convert("RGB").resize((render.width, render.height), Image.LANCZOS)

    def validate_loc(self, loc) -> str | None:
        if not (isinstance(loc, (list, tuple)) and len(loc) == 2):
            return "loc must be [x, y]"
        x, y = loc
        if not (isinstance(x, int) and isinstance(y, int)):
            return f"loc values must be integers, got {loc}"
        render = self.render_size()
        if x < 0 or y < 0 or x > render.width or y > render.height:
            return f"loc {loc} is outside the screenshot ({render.width}x{render.height})"
        return None

    def upscale_loc(self, loc) -> tuple[int, int]:
        screen, render = self.get_screen_size(), self.render_size()
        x, y = loc
        return (round(x * screen.width / render.width), round(y * screen.height / render.height))

    # ── Keyboard ─────────────────────────────────────────────────────────

    def normalize_key(self, key: str) -> str:
        k = key.strip().lower()
        aliases = {"control": "ctrl", "escape": "esc", "return": "enter", "del": "delete", "cmd": "command",
                   "meta": "command", "super": "command", "windows": "win", "option": "alt", "opt": "alt",
                   "pgup": "pageup", "pgdn": "pagedown", "arrowup": "up", "arrowdown": "down",
                   "arrowleft": "left", "arrowright": "right"}
        k = aliases.get(k, k)
        return k

    def map_shortcut(self, keys: list[str]) -> list[str]:
        """Translate a shortcut to this OS (overridden on macOS)."""
        return [self.normalize_key(k) for k in keys]

    def shortcut(self, shortcut: str) -> None:
        import pyautogui as pg

        keys = self.map_shortcut([k for k in shortcut.split("+") if k.strip()])
        if len(keys) > 1:
            pg.hotkey(*keys)
        elif keys:
            pg.press(keys[0])

    def hold_key(self, key: str, duration: float) -> None:
        import pyautogui as pg

        key = self.map_shortcut([key])[0]
        pg.keyDown(key)
        sleep(duration)
        pg.keyUp(key)

    def type(self, text: str, caret_position: Literal["start", "end", "idle"] = "idle",
             clear: Literal["true", "false"] = "false", press_enter: Literal["true", "false"] = "false") -> None:
        import pyautogui as pg

        if caret_position == "start":
            pg.press("home")
        elif caret_position == "end":
            pg.press("end")
        if clear == "true":
            pg.hotkey(self.primary_modifier, "a")
            pg.press("backspace")
        if text.isascii():
            pg.typewrite(text, interval=0.01)
        else:
            # pyautogui drops non-ASCII characters; paste them instead.
            previous = self.get_clipboard()
            self.set_clipboard(text)
            pg.hotkey(self.primary_modifier, "v")
            sleep(0.15)
            self.set_clipboard(previous or "")
        if press_enter == "true":
            pg.press("enter")

    # ── Mouse ────────────────────────────────────────────────────────────

    def _modifier(self, modifier: str | None) -> str | None:
        return self.map_shortcut([modifier])[0] if modifier else None

    def click(self, loc: tuple[int, int], button: str = "left", clicks: int = 1, modifier: str | None = None) -> str | None:
        import pyautogui as pg

        if err := self.validate_loc(loc):
            return err
        x, y = self.upscale_loc(loc)
        mod = self._modifier(modifier)
        if mod:
            pg.keyDown(mod)
        try:
            pg.click(x, y, button=button, clicks=clicks)
        finally:
            if mod:
                pg.keyUp(mod)
        sleep(0.8)
        return None

    def scroll(self, loc: tuple[int, int] | None = None, scroll_direction: str = "down",
               wheel_times: int = 1, modifier: str | None = None) -> str | None:
        import pyautogui as pg

        if scroll_direction not in ("up", "down", "left", "right"):
            return f'Invalid scroll direction "{scroll_direction}". Use "up", "down", "left", or "right".'
        if loc:
            if err := self.move(loc):
                return err
        mod = self._modifier(modifier)
        if mod:
            pg.keyDown(mod)
        try:
            self._wheel(scroll_direction, wheel_times)
        finally:
            if mod:
                pg.keyUp(mod)
        return None

    def drag(self, loc: tuple[int, int], modifier: str | None = None) -> str | None:
        import pyautogui as pg

        if err := self.validate_loc(loc):
            return err
        x, y = self.upscale_loc(loc)
        mod = self._modifier(modifier)
        if mod:
            pg.keyDown(mod)
        try:
            pg.dragTo(x, y, duration=0.2, button="left")
        finally:
            if mod:
                pg.keyUp(mod)
        return None

    def move(self, loc: tuple[int, int]) -> str | None:
        import pyautogui as pg

        if err := self.validate_loc(loc):
            return err
        x, y = self.upscale_loc(loc)
        pg.moveTo(x, y, duration=0.01)
        return None

    def multi_select(self, press_ctrl: Literal["true", "false"] = "false", elements: list | None = None) -> str | None:
        elements = elements or []
        import pyautogui as pg

        mod = self.primary_modifier if press_ctrl == "true" else None
        for element in elements:
            if err := self.validate_loc(tuple(element)[:2]):
                return err
        if mod:
            pg.keyDown(mod)
        try:
            for element in elements:
                x, y = tuple(element)[:2]
                self.click((x, y))
        finally:
            if mod:
                pg.keyUp(mod)
        return None

    def multi_edit(self, elements: list) -> str | None:
        for element in elements:
            x, y, text = element
            if err := self.click((x, y)):
                return err
            self.type(text=text, clear="true")
        return None

    # ── Apps ─────────────────────────────────────────────────────────────

    def is_app_running(self, name: str) -> bool:
        names = self.running_app_names()
        return process.extractOne(name, names, score_cutoff=60, processor=utils.default_process) is not None

    def app(self, mode: Literal["launch", "switch", "resize"], name: Optional[str] = None,
            loc: Optional[tuple[int, int]] = None, size: Optional[tuple[int, int]] = None) -> str:
        match mode:
            case "launch":
                if not name:
                    return "name is required to launch an app."
                response, status = self.launch_app(name)
                if status != 0:
                    return response
                for _ in range(4):
                    sleep(1.25)
                    if self.is_app_running(name):
                        return f"{name} launched."
                return f"Launching {name}; wait for it to load, then take a screenshot."
            case "switch":
                if not name:
                    return "name is required to switch apps."
                return self.switch_app(name)[0]
            case "resize":
                # The model gives screenshot coordinates; windows are placed in screen coordinates.
                if loc is not None:
                    if err := self.validate_loc(tuple(loc)):
                        return err
                    loc = self.upscale_loc(loc)
                if size is not None:
                    screen, render = self.get_screen_size(), self.render_size()
                    size = (round(size[0] * screen.width / render.width), round(size[1] * screen.height / render.height))
                return self.resize_app(size=size, loc=loc)[0]
        return f"Unknown app mode '{mode}'."
