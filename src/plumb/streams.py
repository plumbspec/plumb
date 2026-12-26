"""What a process writes, written so that no platform's code page can end the run (`dev07-5-3-sr3`)."""

from __future__ import annotations

import sys


def write_utf8() -> None:
    """Make both output streams carry the board's characters.

    A stream that goes to a console is already UTF-8; one redirected to a pipe or a file takes the
    platform's legacy code page, which on Windows has no box-drawing characters, so the board's own
    heading ended the run in a traceback and a person who redirected it got no board. Switched once,
    by every entry point that writes — the command, and the adapter the launcher starts, whose
    output the launcher reads back as UTF-8 (`dev07-5-3-sr4`) — and with `replace`, so a character
    even UTF-8 cannot carry (a lone surrogate in a file name) costs a `?` and never the run. A stream
    with no `reconfigure` (a test's capture, an embedding host's own) is left as it is.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass
