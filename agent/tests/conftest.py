"""Test-wide safety net: no test may write to the developer's real ~/.steadesk.

Runs before any test module imports steadesk, so token files and other private
state land in a throwaway folder.
"""

import os
import tempfile

os.environ.setdefault("STEADESK_HOME", tempfile.mkdtemp(prefix="steadesk-test-home-"))


import keyring  # noqa: E402
import pytest  # noqa: E402
from keyring.backend import KeyringBackend  # noqa: E402
from keyring.errors import NoKeyringError  # noqa: E402


class MemoryKeyring(KeyringBackend):
    """Stands in for the system keychain. `broken` behaves like a computer without one."""

    priority = 1

    def __init__(self):
        super().__init__()
        self.items, self.broken = {}, False

    def _check(self):
        if self.broken:
            raise NoKeyringError

    def get_password(self, service, username):
        self._check()
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self._check()
        self.items[service, username] = password

    def delete_password(self, service, username):
        self._check()
        del self.items[service, username]


@pytest.fixture(autouse=True)
def keychain(tmp_path, monkeypatch):
    """No test may read or write the developer's real keychain."""
    from steadesk.auth import api_keys

    fake = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(fake)
    monkeypatch.setattr(api_keys, "KEYCHAIN_INDEX", tmp_path / "keychain-index" / "api_keys.json")
    monkeypatch.setattr(api_keys, "_keychain_cache", {})
    yield fake
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def _logs_in_tmp(tmp_path, monkeypatch):
    """Session and context-window logs go to the test's temp folder, not the repo's LOGS/."""
    import steadesk.logs.contextwindow as contextwindow
    import steadesk.logs.logger as session_logger

    monkeypatch.setattr(session_logger, "LOGS_DIR", tmp_path / "LOGS" / "sessions")
    monkeypatch.setattr(contextwindow, "CONTEXT_LOG_DIR", tmp_path / "LOGS" / "Context")
