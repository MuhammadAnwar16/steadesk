from pydantic import Field
from steadesk.orchestrator.tools.base import SharedBaseModel


class Shell(SharedBaseModel):
    command: str = Field(
        ...,
        description=(
            "Command to execute in the system shell (PowerShell on Windows, zsh on macOS; "
            "the tool description says which). Working directory is the user's home folder. "
            "Returns output and exit status code"
        ),
        examples=[
            'ls',
            'echo "Hello World"',
        ]
    )
