import os
from pathlib import Path

from steadesk.orchestrator.changes import ChangeError
from steadesk.orchestrator.registry.views import ToolResult
from steadesk.orchestrator.tools.files_schema import FilesAction
from steadesk.tool import Tool


def resolve(path: str) -> Path:
    """Absolute path; the last part is kept as it is, so a link is moved and not what it points to."""
    full = Path(os.path.normpath(Path.home() / Path(path).expanduser()))
    return full.parent.resolve() / full.name


@Tool("Files", args_schema=FilesAction)
def files(action: str, items: list, **kwargs) -> ToolResult:
    """
    Move, rename, copy, trash, or write files and folders. The user can undo these changes, so use this
    tool instead of shell commands such as mv, cp, rm, mkdir or redirection. Existing files are never
    overwritten by move and copy. To look at files, use the shell.
    """
    log = getattr(kwargs["desktop"], "change_log", None)
    if log is None:
        return ToolResult(is_success=False, error="File changes aren't available here; use the shell.")
    items = [i if isinstance(i, dict) else i.model_dump() for i in items]
    if action == "write" and (len(items) != 1 or kwargs.get("content") is None):
        return ToolResult(is_success=False, error="write needs exactly one item and its content.")
    if action in ("move", "copy") and any(not i.get("to") for i in items):
        return ToolResult(is_success=False, error=f"Every item needs 'to' for {action}.")

    done, failed = [], []
    for item in items:
        path = resolve(item["path"])
        try:
            if path in (Path.home(), Path(path.anchor)):
                raise ChangeError("That is your whole home folder or disk.")
            if action in ("move", "copy"):
                done.append(f"{path} -> {getattr(log, action)(path, resolve(item['to']))}")
                continue
            if action == "write":
                log.write(path, kwargs["content"])
            elif action == "trash":
                log.trash(path)
            else:
                log.make_folder(path)
            done.append(str(path))
        except (ChangeError, OSError) as exc:
            failed.append(f"{item['path']}: {exc}")
    text = "\n".join(([f"Done ({action}):", *done] if done else []) + (["Failed:", *failed] if failed else []))
    return ToolResult(is_success=not failed, content=text, error=text if failed else None)
