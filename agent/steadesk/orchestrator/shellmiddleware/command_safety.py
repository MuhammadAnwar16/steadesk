"""Pattern lists for shell commands that are never allowed (BLOCKED) or always flagged (CONFIRM).

The full risk decision lives in steadesk.safety.policy; approval UI in steadesk.safety.approvals.
"""

import re
from typing import Literal

class CommandGuard:
    """Classifies shell commands as safe, requiring confirmation, or blocked."""

    BLOCKED: list[tuple[re.Pattern, str]] = [
        (re.compile(r'\bshutdown\b', re.IGNORECASE),          'System shutdown is not permitted'),
        (re.compile(r'\bStop-Computer\b', re.IGNORECASE),     'System shutdown is not permitted'),
        (re.compile(r'\bRestart-Computer\b', re.IGNORECASE),  'System restart is not permitted'),
        (re.compile(r'\bformat\s+[a-zA-Z]:', re.IGNORECASE), 'Disk formatting is not permitted'),
        (re.compile(r'\bFormat-Volume\b', re.IGNORECASE),     'Disk formatting is not permitted'),
        (re.compile(r'\bdiskpart\b', re.IGNORECASE),          'Disk partitioning is not permitted'),
        (re.compile(r'\bbcdedit\b', re.IGNORECASE),           'Boot configuration changes are not permitted'),
        (re.compile(r'\bcipher\s+/w', re.IGNORECASE),         'Disk wiping is not permitted'),
        (re.compile(r'\bsdelete\b', re.IGNORECASE),           'Secure delete utility is not permitted'),
        (re.compile(r'\brd\s+/s\s+/q\s+[a-zA-Z]:\\', re.IGNORECASE), 'Recursive drive deletion is not permitted'),
        (re.compile(r'Remove-Item.{0,60}-Recurse.{0,60}-Force\s+[a-zA-Z]:\\(?:Windows|System32|Program)', re.IGNORECASE), 'Deleting system directories is not permitted'),
        (re.compile(r'\brm\s+-[^\s]*r[^\s]*f\s+/', re.IGNORECASE), 'Recursive force-delete on root paths is not permitted'),
        (re.compile(r'\bnet\s+user\s+administrator\b', re.IGNORECASE), 'Modifying the administrator account is not permitted'),
        # macOS
        (re.compile(r'\bdiskutil\s+(erase\w*|partitionDisk|zeroDisk|randomDisk|secureErase|apfs\s+delete\w*)\b', re.IGNORECASE), 'Disk erasing/partitioning is not permitted'),
        (re.compile(r'\bcsrutil\b', re.IGNORECASE),          'Changing System Integrity Protection is not permitted'),
        (re.compile(r'\bnvram\b', re.IGNORECASE),            'Changing firmware variables is not permitted'),
        (re.compile(r'\b(reboot|halt)\b', re.IGNORECASE),    'System restart is not permitted'),
        (re.compile(r'\bfdesetup\b', re.IGNORECASE),         'Changing FileVault is not permitted'),
        (re.compile(r'\brm\s+-[^\s]*r[^\s]*\s+(~|\$HOME)/?(\s|$)', re.IGNORECASE), 'Deleting the home folder is not permitted'),
        (re.compile(r'\bdd\s+.*\bof=/dev/', re.IGNORECASE),  'Writing raw disks is not permitted'),
    ]

    CONFIRM: list[tuple[re.Pattern, str]] = [
        (re.compile(r'\bRemove-Item\b', re.IGNORECASE),        'Remove-Item (file/dir deletion)'),
        (re.compile(r'\brm\b', re.IGNORECASE),                 'rm (file/dir deletion)'),
        (re.compile(r'\bdel\b', re.IGNORECASE),                'del (file deletion)'),
        (re.compile(r'\brmdir\b', re.IGNORECASE),              'rmdir (directory removal)'),
        (re.compile(r'\brd\b', re.IGNORECASE),                 'rd (directory removal)'),
        (re.compile(r'\breg\s+(add|delete)\b', re.IGNORECASE), 'registry modification'),
        (re.compile(r'\bnet\s+user\b', re.IGNORECASE),         'user account modification'),
        (re.compile(r'\bSet-ExecutionPolicy\b', re.IGNORECASE),'execution policy change'),
        (re.compile(r'\bInvoke-Expression\b', re.IGNORECASE),  'dynamic code execution (iex)'),
        (re.compile(r'\biex\b', re.IGNORECASE),                'dynamic code execution (iex)'),
        (re.compile(r'\bRunAs\b', re.IGNORECASE),              'elevated process launch'),
    ]

    @classmethod
    def classify(cls, command: str) -> tuple[Literal['allow', 'confirm', 'block'], str]:
        """Return (verdict, reason). Reason is empty string for 'allow'."""
        for pattern, reason in cls.BLOCKED:
            if pattern.search(command):
                return 'block', reason
        for pattern, reason in cls.CONFIRM:
            if pattern.search(command):
                return 'confirm', reason
        return 'allow', ''
