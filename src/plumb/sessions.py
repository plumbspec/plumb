"""What the two session commands do, as values (`dev03`, `dev10`).

``plumb session start`` opens from a cursor and takes a reading; ``plumb session wrap-up`` closes by measuring
against the one the start took. This module is what each *does*; what each *says* is :mod:`plumb.sessiontext`, and
:mod:`plumb.session` is what a session is made of — a cursor, a reading, the difference between two. Nothing here
prints and nothing reads a command line, so the command and anything else that wants a session can ask the same
question and be told the same things.

Two commands and a deliberate asymmetry: opening reports everything it finds and refuses nothing, because the cost
of a wrong open lands on the person who can see it; closing refuses, because the cost of a wrong close lands on a
session that cannot (`dev10-1`).

The reading and the ground check are handed in, and are the real ones — looked up when called, so a test that
replaces one on :mod:`plumb.session` still reaches it — when they are not, so a refusal is tried without running a
suite or a ``git``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from plumb import session, statefile
from plumb.config import Config, InvalidConfig
from plumb.core.gate import PROVEN
from plumb.launch import LaunchFailed


class CannotSession(Exception):
    """A session could not be opened or closed at all, in the sentence a person is to be told."""


@dataclass(frozen=True)
class Place:
    """Where a session stands: the project, what it declares, and the cursor it left."""

    project: Path
    config: Config
    cursor: session.Cursor | None
    cursor_path: Path
    reading_path: Path


@dataclass(frozen=True)
class History:
    """Where a project's history stands, for a project that keeps one (`dev10-3`)."""

    series: str
    transitions: int
    moved: tuple


@dataclass(frozen=True)
class Target:
    """A story the cursor points at, and what it is now."""

    sid: str
    status: str

    @property
    def proven(self) -> bool:
        return self.status == PROVEN


@dataclass(frozen=True)
class Opened:
    """What a start found: the ground, the reading, the history, and where the cursor points."""

    place: Place
    unclean: tuple[str, ...]
    reading: session.Reading
    history: History | None
    targets: tuple[Target, ...]


@dataclass(frozen=True)
class Refused:
    """A close the gate would not pass, with every reason, in the words a person can act on."""

    reasons: tuple[str, ...]


@dataclass(frozen=True)
class Recorded:
    """The history a close appended to; ``count`` is this session's transitions, or ``None`` when there was no
    opening reading to count from."""

    series: str
    count: int | None


@dataclass(frozen=True)
class Closed:
    """What a close measured and wrote."""

    place: Place
    reading: session.Reading
    before: session.Reading | None
    delta: session.Delta | None
    recorded: Recorded | None
    wrote: tuple[str, ...]
    cursor: session.Cursor


def look(project: Path) -> Place:
    """What the project declares and the cursor it left; a config that cannot be read ends it here."""
    project = Path(project)
    try:
        config = Config.find(project)
    except InvalidConfig as bad:
        raise CannotSession(f"{bad}") from None
    cursor_path = project / config.cursor
    return Place(project, config, session.read_cursor(cursor_path), cursor_path, session.reading_path(project))


def _taken(read: Callable | None, place: Place):
    try:
        return (read or session.take_reading)(place.config, place.project)
    except (LaunchFailed, InvalidConfig) as bad:
        raise CannotSession(f"plumb: cannot take a reading — {bad}") from None


def start(place: Place, *, read: Callable | None = None, ground: Callable | None = None) -> Opened:
    """Open: report the ground, take a reading and keep it for the close, and say where the cursor points."""
    config, project = place.config, place.project
    unclean = tuple((ground or session.dirty)(project, config.repos))
    reading, _ = _taken(read, place)
    history = None
    if config.series:
        history = History(config.series, session.transitions(config, project),
                          tuple(session.volatile(config, project)))
    statefile.replace(place.reading_path, reading.to_json())
    targets = ()
    ref = place.cursor.get("REF") if place.cursor is not None else ""
    if ref:
        standing = {sid: status for sid, status in reading.statuses.items() if ref.startswith(sid) or sid in ref}
        targets = tuple(Target(sid, status) for sid, status in sorted(standing.items()))
    return Opened(place, unclean, reading, history, targets)


def wrap_up(place: Place, *, next_task: str | None, ref: str | None, context: str | None,
            read: Callable | None = None, ground: Callable | None = None) -> Closed | Refused:
    """Close: the gate, held before anything is spent or written, and then the reading and the writes.

    The order is the load-bearing part. This ran the board first, appended to the series, wrote the cursor, and
    only then asked whether the tree was committed and the cursor filled in — so a session caught by the gate had
    already had a cursor written to disk and a transition appended to its history, and satisfying the gate meant
    running the whole board a second time and appending a second time. The refusal is free and the reading is not,
    so the free half goes first: nothing here is spent, and nothing is written, until the gate has passed.

    What that costs is the delta on a refused close, which is the right thing to lose — the session is not over,
    and the number is reported on the run that actually ends it (`dev10-2`).
    """
    config, project, cursor = place.config, place.project, place.cursor
    intended = dict(cursor.fields) if cursor else {}
    sets_cursor = bool(next_task or ref or context)
    for key, value in (("NEXT_TASK", next_task), ("REF", ref), ("CONTEXT", context)):
        if value:
            intended[key] = value

    # What this run will write, exempted from the check: a command cannot both write a file and require it to
    # have been committed already, which would make the gate unsatisfiable in one pass (`dev10-1`). Keyed on
    # *being given* the fields rather than on the values differing — passing the same values a second time still
    # rewrites the file, and a cursor left uncommitted by an earlier run has to stay exempt on the run that
    # writes over it, or the gate is unsatisfiable in one pass for exactly the session that already failed once.
    will_write = []
    if sets_cursor:
        will_write.append(config.cursor)
    if config.series:
        will_write.append(config.series)

    reasons = []
    if not intended:
        reasons.append(f"no cursor at {config.cursor} — set one with --next/--ref/--context")
    else:
        for missing in session.Cursor(intended).missing:
            reasons.append(f"cursor field {missing} is empty")
    unclean = (ground or session.dirty)(project, config.repos, ignoring=will_write)
    if unclean:
        # Committing is checked and pushing is not: a remote is somebody else's availability, and a gate that
        # fails when a network does trains people to pass --force (`dev10-1`).
        reasons.append(f"uncommitted work in {', '.join(unclean)} — the reasoning lives in the commit message")
    if reasons:
        return Refused(tuple(reasons))

    reading, manifest = _taken(read, place)
    before = None
    if place.reading_path.is_file():
        try:
            before = session.Reading.from_json(place.reading_path.read_text())
        except (OSError, ValueError):
            before = None
    delta = session.difference(before, reading) if before is not None else None

    # The gate has passed, so from here the writes happen and nothing after them can refuse.
    wrote, recorded = [], None
    if config.series:
        from plumb.core import series

        series.append(project / config.series, manifest)
        wrote.append(config.series)
        # With no opening reading there is no mark to count from, and a count from the start of the store
        # would claim earlier sessions' transitions as this one's.
        counted = None if before is None else len(session.since(config, project, before.series_seq))
        recorded = Recorded(config.series, counted)
    if sets_cursor:
        session.write_cursor(place.cursor_path, intended)
        cursor = session.read_cursor(place.cursor_path)
        wrote.append(config.cursor)
    return Closed(place, reading, before, delta, recorded, tuple(wrote), cursor)
