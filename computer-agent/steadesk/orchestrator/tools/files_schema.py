from typing import Literal, Optional

from pydantic import Field

from steadesk.orchestrator.tools.base import SharedBaseModel


class FileItem(SharedBaseModel):
    path: str = Field(..., description="File or folder. '~' works; relative paths start in the home folder.")
    to: Optional[str] = Field(None, description="[move, copy] New path, or an existing folder to put it in.")


class FilesAction(SharedBaseModel):
    """File changes the user can undo."""

    action: Literal["move", "copy", "trash", "make_folder", "write"] = Field(
        ..., description="move: move or rename | copy | trash: move to the Trash | make_folder | write: create a text file or replace its content")
    items: list[FileItem] = Field(..., min_length=1, max_length=500,
                                  description="Everything to change, in one call, so the user approves it once.")
    content: Optional[str] = Field(None, description="[write] The complete text. One item only.")
