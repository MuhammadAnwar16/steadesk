# PyInstaller spec for the bundled Steadesk backend (one-folder build).
#
#   uv run pyinstaller steadesk-backend.spec --noconfirm
#
# Output: dist/steadesk-backend/steadesk-backend[.exe]. The desktop app ships this
# folder as an extra resource and starts it with STEADESK_PORT and STEADESK_TOKEN.
# Build on each target OS (PyInstaller does not cross-compile).
#
# Not bundled: Playwright's browser binaries (the browser tool drives the user's
# installed Chrome/Edge through the relay, or run `playwright install chromium`).

import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

hiddenimports = (
    collect_submodules("steadesk", filter=lambda name: not name.startswith("steadesk.uia") or sys.platform == "win32")
    + collect_submodules("uvicorn")
    + ["steadesk.platform.windows" if sys.platform == "win32" else "steadesk.platform.macos"]
)
if sys.platform == "win32":
    hiddenimports += ["win32timezone", "comtypes.stream"]
else:
    hiddenimports += ["AppKit", "Quartz"]

datas = [
    ("LICENSE", "."),
    ("THIRD_PARTY_NOTICES.md", "."),
    ("licenses", "licenses"),
    ("steadesk/orchestrator/prompts/*.md", "steadesk/orchestrator/prompts"),
    ("steadesk/assets/chrome-extension", "steadesk/assets/chrome-extension"),
]
datas += collect_data_files("readability")  # ships its own JS/regex resources
datas += collect_data_files("certifi")

# Never bundle the Windows-only stack on macOS (or the reverse).
excludes = ["ipykernel", "IPython", "jupyter_client", "twine", "tkinter", "matplotlib"]
if sys.platform != "win32":
    excludes += ["win32api", "win32con", "win32gui", "win32process", "pywintypes", "comtypes", "uiautomation", "xlwings"]

a = Analysis(
    ["server.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=excludes,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="steadesk-backend",
    console=True,           # no window is shown: Electron starts it hidden and captures output
    disable_windowed_traceback=False,
    target_arch=None,       # build natively per arch (arm64 / x86_64) on macOS
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name="steadesk-backend")
