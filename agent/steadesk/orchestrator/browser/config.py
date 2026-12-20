"""Browser configuration and executable discovery (Windows and macOS)."""

import os
import sys
from pathlib import Path
from dataclasses import dataclass, field


DEFAULT_CDP_PORT = 9222


@dataclass
class BrowserConfig:
    channel: str = 'chrome'
    user_data_dir: str | None = None
    headless: bool = False
    viewport_width: int = 1280
    viewport_height: int = 720
    upload_root: str | None = None   # defaults to ~/.steadesk/uploads
    relay_port: int = 18792          # extension relay WebSocket port
    relay_host: str = '127.0.0.1'   # extension relay bind address
    # Default browser profile: 'chrome' or 'edge' = use user's real browser
    # via extension relay.  None = launch isolated Chromium (steadesk profile).
    # Reads from env STEADESK_BROWSER_PROFILE if not set explicitly.
    default_profile: str | None = field(default_factory=lambda: os.getenv('STEADESK_BROWSER_PROFILE'))
    extra_args: list[str] = field(default_factory=list)


def discover_chrome_executable() -> str | None:
    """Find an installed Chrome or Edge executable (Windows or macOS)."""
    if sys.platform == "darwin":
        candidates = [
            Path(root) / app / "Contents" / "MacOS" / binary
            for root in ("/Applications", str(Path.home() / "Applications"))
            for app, binary in (("Google Chrome.app", "Google Chrome"), ("Microsoft Edge.app", "Microsoft Edge"))
        ]
    else:
        def under(env: str, *parts: str) -> Path | None:
            base = os.environ.get(env)
            return Path(base, *parts) if base else None

        candidates = [p for p in (
            under('PROGRAMFILES', 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
            under('PROGRAMFILES(X86)', 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
            under('LOCALAPPDATA', 'Google', 'Chrome', 'Application', 'chrome.exe'),
            under('PROGRAMFILES', 'Google', 'Chrome', 'Application', 'chrome.exe'),
            under('PROGRAMFILES(X86)', 'Google', 'Chrome', 'Application', 'chrome.exe'),
        ) if p is not None]
    for path in candidates:
        if path.exists():
            return str(path)
    return None


def default_user_data_dir() -> str:
    """Return default isolated browser profile directory."""
    return str(Path.home() / '.steadesk' / 'browser-profile')
