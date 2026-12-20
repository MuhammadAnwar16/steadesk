# Lazy exports: importing a submodule (e.g. steadesk.orchestrator.context) must not pull in
# the Windows-only desktop stack via Agent.
__all__ = ['Agent', 'Browser']


def __getattr__(name):
    if name == 'Agent':
        from steadesk.orchestrator.core import Agent
        return Agent
    if name == 'Browser':
        from steadesk.orchestrator.desktop.state import Browser
        return Browser
    raise AttributeError(f"module 'steadesk.orchestrator' has no attribute {name!r}")
