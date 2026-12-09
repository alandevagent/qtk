"""Errors that qtk reports to the user as a one-line message (exit code 1)."""


class QtkError(Exception):
    """A user-facing failure: bad config, unreachable target, missing file."""
