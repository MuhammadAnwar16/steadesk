from steadesk.orchestrator.tools.shell_schema import Shell
from steadesk.orchestrator.shellmiddleware.search_rules import SearchValidator
from steadesk.orchestrator.shellmiddleware.command_safety import CommandGuard
from steadesk.orchestrator.registry.views import ToolResult
from steadesk.platform import BaseDesktop as Desktop
from steadesk.tool import Tool
import sys

_search_validator = SearchValidator()


_COMMON = """
    Prefer this over desktop whenever the task does not require interacting with an application's UI.

    Always use shell for:
        - File system: read, write, copy, move, delete, rename, search files and folders
        - Open files or media with their default app
        - Read file contents and list directories
        - OS tasks: processes, services, network, environment, disk, system info

    File search strategy:
        Use fd for file searching (rg for searching inside files). If fd is not installed, fall back as described in the notes below.
        - ALWAYS include filename keywords in the search — NEVER search by extension alone.
        - Split user queries into individual keywords. Never search full phrases.
        - Apply extension filters when the file type is known (pdf, video, xlsx, etc).
        - Never quote multi-word phrases — use separate keywords so order and spacing do not matter.

    Commands that change files, install software or change settings are shown to the user for approval first.
    The working directory is the user's home directory. Returns command output and exit code.
"""

if sys.platform == "win32":
    _DESCRIPTION = """
    Executes PowerShell commands.""" + _COMMON + """
    Windows notes:
        - NEVER use Get-ChildItem -Recurse to search for files — it is extremely slow; use fd. Get-ChildItem is fine for listing a known directory.
        - If no folder is given, get all drives first: (Get-PSDrive -PSProvider FileSystem).Root — then search each one. Do not assume C: only.
        - Open a file with its default app: Invoke-Item "path".
        - Without fd: Get-ChildItem -Path <folder> -Filter *keyword* -Recurse -ErrorAction SilentlyContinue, limited to a likely folder (never a whole drive).
    """
else:
    _DESCRIPTION = """
    Executes zsh commands on macOS.""" + _COMMON + """
    macOS notes:
        - If no folder is given, search the home folder first (fd keyword ~), then /Volumes for external drives.
        - Without fd (it is often not installed on macOS): use Spotlight, mdfind -name keyword (add -onlyin ~/Folder to narrow), or find ~ -iname '*keyword*' 2>/dev/null.
        - Open a file with its default app: open "path"; open an app: open -a "App Name".
        - BSD tools: sed -i '' (not sed -i), stat -f, du -sh, df -h.
    """


@Tool('Shell', args_schema=Shell, description=_DESCRIPTION)
def shell(command: str, **kwargs) -> str:
    """Run a shell command (see _DESCRIPTION for what the model is told)."""
    # Approval for risky commands happens in the agent loop (steadesk.safety.policy +
    # ApprovalGate). The hard block is repeated here so the tool is never unsafe alone.
    verdict, reason = CommandGuard.classify(command)
    if verdict == 'block':
        return ToolResult(is_success=False, error=f'[BLOCKED] Command not permitted: {reason}')

    ok, msg = _search_validator.validate(command)
    if not ok:
        return ToolResult(is_success=False, error=msg)

    desktop: Desktop = kwargs['desktop']
    response, status = desktop.execute_command(command)
    output = f'Response: {response}\nStatus Code: {status}'

    stop_msg = _search_validator.track_result(command, response, status)
    if stop_msg:
        output += f'\n{stop_msg}'

    return output
