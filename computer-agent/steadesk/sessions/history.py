"""Turn a session transcript into conversation history for the agent."""

MAX_HISTORY_TURNS = 10


def history_from_transcript(transcript: list[dict], max_turns: int = MAX_HISTORY_TURNS) -> list[tuple[str, str]]:
    """Pair each earlier user message with the final answer (or error) that followed it.

    User messages without a recorded outcome (e.g. a task that was interrupted) are skipped.
    Only the most recent ``max_turns`` pairs are returned.
    """
    pairs: list[tuple[str, str]] = []
    pending: str | None = None
    for entry in transcript:
        kind = entry.get("type")
        if kind == "user":
            pending = entry.get("content") or ""
        elif kind == "message" and pending is not None:
            pending += f"\n\n(Added while you were working:) {entry.get('content') or ''}"
        elif kind in ("result", "error") and pending is not None:
            answer = entry.get("content") or ""
            if kind == "error":
                answer = f"(The previous attempt failed: {answer})"
            pairs.append((pending, answer))
            pending = None
    return pairs[-max_turns:] if max_turns > 0 else []
