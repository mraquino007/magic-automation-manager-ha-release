"""Transaction logging for Magic Automation Manager."""

from datetime import datetime, timezone
import logging
from uuid import uuid4


def new_id() -> str:
    """Return a unique transaction ID for an independent operation."""
    return str(uuid4())


def _escape(value: str) -> str:
    """Escape field delimiters and line breaks."""
    return (
        value.replace("\\", "\\\\")
        .replace("|", "\\|")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def log(
    logger: logging.Logger,
    level: int,
    transaction_id: str,
    component: str,
    message: str,
) -> None:
    """Log a transaction event using a caller-supplied allowlisted message."""
    if not logger.isEnabledFor(level):
        return

    event_time = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )
    logger.log(
        level,
        "%s | %s | %s | %s | %s",
        _escape(logging.getLevelName(level)),
        event_time,
        _escape(transaction_id),
        _escape(component),
        _escape(message),
    )
