"""Platform layer tests that run on any OS (no real input is sent)."""

from __future__ import annotations

import importlib
import sys

import pytest

from steadesk.platform import permissions
from steadesk.platform.base import BaseDesktop, ScreenSize


class FakeDesktop(BaseDesktop):
    """BaseDesktop with fixed sizes and no OS calls."""

    def __init__(self, width=1920, height=1080):
        self.desktop_state = None
        self._size = ScreenSize(width, height)
        self.resized = None

    def execute_command(self, command): return ("", 0)
    def get_screen_size(self): return self._size
    def launch_app(self, name): return ("", 0)
    def switch_app(self, name): return ("", 0)
    def resize_app(self, size=None, loc=None):
        self.resized = (size, loc)
        return ("ok", 0)
    def running_app_names(self): return []
    def get_clipboard(self): return ""
    def set_clipboard(self, text): pass
    def os_description(self): return "TestOS"
    def user_description(self): return "tester"
    def display_scale(self): return 1.0
    def get_default_language(self): return "English"


@pytest.mark.parametrize("screen,render", [
    ((1920, 1080), (1280, 720)),   # 16:9 keeps its shape (no more forced 1024x576 on 16:10)
    ((1440, 900), (1280, 800)),    # 16:10 MacBook (logical points)
    ((2560, 1440), (1280, 720)),
    ((1024, 768), (1024, 768)),    # never upscaled
    ((3440, 1440), (1280, 536)),   # ultrawide
])
def test_render_size_preserves_aspect(screen, render):
    assert FakeDesktop(*screen).render_size() == ScreenSize(*render)


def test_upscale_maps_render_to_logical_screen():
    d = FakeDesktop(1440, 900)  # e.g. a Retina MacBook: screenshot 2880x1800, logical 1440x900
    assert d.upscale_loc((640, 400)) == (720, 450)
    assert d.upscale_loc((1280, 800)) == (1440, 900)


def test_validate_loc_uses_render_bounds():
    d = FakeDesktop(1920, 1080)
    assert d.validate_loc((1280, 720)) is None
    assert "outside" in d.validate_loc((1281, 10))
    assert d.validate_loc((1.5, 2)) is not None


def test_resize_converts_render_coordinates():
    d = FakeDesktop(1920, 1080)
    d.app("resize", loc=(640, 360), size=(640, 360))
    assert d.resized == ((960, 540), (960, 540))


def test_mac_shortcut_mapping():
    from steadesk.platform.macos import MacDesktop

    mac = MacDesktop.__new__(MacDesktop)  # no __init__: avoids importing pyautogui
    assert mac.map_shortcut(["ctrl", "c"]) == ["command", "c"]
    assert mac.map_shortcut(["Ctrl", "Shift", "Z"]) == ["command", "shift", "z"]
    assert mac.map_shortcut(["ctrl", "tab"]) == ["ctrl", "tab"]          # not an editing shortcut
    assert mac.map_shortcut(["cmd", "space"]) == ["command", "space"]
    assert mac.map_shortcut(["win"]) == ["command"]
    assert mac.map_shortcut(["alt", "f4"]) == ["option", "f4"]


def test_base_shortcut_normalizes_names():
    d = FakeDesktop()
    assert d.map_shortcut(["Control", "Escape"]) == ["ctrl", "esc"]


def test_permissions_report():
    perms = permissions.status()
    if sys.platform == "darwin":
        assert {p.id for p in perms} == {"accessibility", "screen_recording"}
        assert all(p.settings_url.startswith("x-apple.systempreferences:") for p in perms)
        assert all(isinstance(p.granted, bool) for p in perms)
    else:
        assert perms == []
    assert permissions.request("nonsense") is False


@pytest.mark.parametrize("module", [
    "steadesk.platform",
    "steadesk.platform.base",
    "steadesk.platform.permissions",
    "steadesk.orchestrator.desktop.controller",
    "steadesk.orchestrator.prompts.generator",
    "steadesk.orchestrator.tools.shell_tool",
])
@pytest.mark.skipif(sys.platform == "win32", reason="checks that Windows modules stay out on other OSes")
def test_no_windows_imports(module):
    importlib.import_module(module)
    for name in ("win32gui", "win32con", "win32process", "comtypes", "steadesk.uia"):
        assert name not in sys.modules, f"{module} pulled in {name}"


def test_system_endpoints():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from steadesk.api.routers import system

    app = FastAPI()
    app.include_router(system.router)
    client = TestClient(app)
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["platform"] == sys.platform
    perms = client.get("/api/system/permissions").json()
    assert perms["platform"] == sys.platform
    assert isinstance(perms["permissions"], list)
    assert client.post("/api/system/permissions/bogus/request").status_code == 404


def test_credential_store_does_not_touch_keychain_without_credentials(tmp_path, monkeypatch):
    from steadesk.plugins import credentials

    monkeypatch.setattr(credentials, "CRED_FILE", tmp_path / "connectors.enc")
    touched = []
    monkeypatch.setattr(credentials.keyring, "get_password", lambda *a: touched.append("get"))
    monkeypatch.setattr(credentials.keyring, "set_password", lambda *a: touched.append("set"))
    store = credentials.CredentialStore()
    assert store.list_connected() == [] and store.get("gmail") is None
    assert touched == []


def test_credentials_saved_before_the_rename_still_open(tmp_path, monkeypatch):
    from cryptography.fernet import Fernet

    from steadesk.plugins import credentials

    old_key = Fernet.generate_key()
    cred_file = tmp_path / "connectors.enc"
    cred_file.write_bytes(Fernet(old_key).encrypt(b'{"gmail": {"token": "t"}}'))
    ring = {("medusa-connectors", credentials.KEY_NAME): old_key.decode()}
    monkeypatch.setattr(credentials, "CRED_FILE", cred_file)
    monkeypatch.setattr(credentials.keyring, "get_password", lambda svc, name: ring.get((svc, name)))
    monkeypatch.setattr(credentials.keyring, "set_password", lambda svc, name, v: ring.update({(svc, name): v}))
    assert credentials.CredentialStore().get("gmail") == {"token": "t"}
    assert ring[("steadesk-connectors", credentials.KEY_NAME)] == old_key.decode()
