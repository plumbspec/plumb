"""Boarding: from a project, or from manifests, to a board and what was found out on the way.

The command and the agent's tools are two ways of asking for a board. The tools used to run the command in
this process, keep what it printed to each stream apart, and read the exit code and the text back; for
`story` they asked it for JSON and parsed that. A use case reached by rendering it and parsing the
rendering. :func:`board` is the use case with nothing printed in it: an :class:`Ask` goes in, a
:class:`Boarded` comes out or a :class:`CannotBoard` is raised, and what happens on the way is said to a
callable the caller hands in. The command prints the result and the tools return it; neither runs the other.

The runner is the one thing here that writes on its own account. Its progress would corrupt the neutral
format on its way to a consumer (`dev07-5-3`), so it is given a stream to write to, and the caller names it.
"""

from __future__ import annotations

import contextlib
import sys
from dataclasses import dataclass
from pathlib import Path

from plumb.core.board import Board
from plumb.core.manifest import InvalidManifest, Manifest, merge

#: What ``plumb board`` returns, and the whole of it (``dev07-5-3``). The code describes the
#: **observation**, never the verdict: a board derived from a run that observed tests exits 0 even
#: when every story on it is UNPROVEN, because proof happens at the desk and a fresh, correct spec
#: is all-unproven and green (``dev07-4-3``, ``dev07-4-3``). Failing on UNPROVEN would make CI the gate
#: this tool declines to be; leaving *everything* at 0 gives a CI step that cannot fail. So exactly
#: one outcome is non-zero, and it is the one where there was nothing to derive from.
#:
#: A failing suite is deliberately not here. The runner already has an exit code for that and it is
#: the runner's to give — relaying it would put Plumb's name on a verdict it did not reach.
EXIT_OK = 0
EXIT_CANNOT_BOARD = 2
EXIT_NOTHING_OBSERVED = 3


class CannotBoard(Exception):
    """Nothing could be derived, and the message says why. The command prints it and exits 2."""


@dataclass(frozen=True)
class Ask:
    """What is being asked of a board. ``manifests`` empty means: run the project's tests and board that."""

    project: str | None = None
    manifests: tuple = ()
    scope: str | None = None
    mutation: bool = False
    pytest_args: tuple = ()
    tests: bool = False
    emit_manifest: str | None = None
    series: str | None = None
    #: Where to keep this run's manifest for a later `story`, unannounced.
    keep_at: str | None = None


@dataclass(frozen=True)
class Boarded:
    """A board, and the adapter whose way of citing an empty one would be told in."""

    board: Board
    adapter: str = "python"

    @property
    def manifest(self) -> Manifest:
        return self.board.manifest

    @property
    def nothing_observed(self) -> bool:
        return self.board.observed_nothing

    @property
    def exit_code(self) -> int:
        """Derived once and used twice — printed for a person, returned for a machine — so the two can never
        disagree about what this run was (`dev07-5-2`, `dev07-5-3`)."""
        return EXIT_NOTHING_OBSERVED if self.nothing_observed else EXIT_OK


def board(ask: Ask, *, say, chatter=None) -> Boarded:
    """Derive a board from ``ask``. ``say`` is handed each line of progress as it happens; ``chatter`` is
    where the runner's own output goes (standard error, where it does not corrupt the board).

    ``manifests`` skips the runner entirely and reads ones that already exist. That is not a convenience:
    the core reads only the manifest (`dev07-3-3`), and a manifest this process did not produce is the only
    way to *demonstrate* that rather than assert it. It is also the seam every future adapter arrives
    through — a Java adapter emits this file and nothing else.
    """
    from plumb.config import Config, InvalidConfig

    told_project = ask.project is not None
    project = ask.project if told_project else "."
    namespaces, absent, blind, declared, ignored = (), (), (), (), ()
    adapter = "python"
    if ask.emit_manifest and not ask.manifests:
        # Before anything can fail: a run that cannot board must leave no manifest at this path, or a
        # reused workspace publishes the last run's as this one's.
        Path(ask.emit_manifest).unlink(missing_ok=True)
    if ask.manifests:
        # Repeatable, because several adapters produce several manifests and the board derives from their
        # union (`dev07-3-3`). One file is the same code path with one element.
        try:
            manifest = merge(*[Manifest.read(Path(f)) for f in ask.manifests])
        except (OSError, InvalidManifest, ValueError) as bad:
            raise CannotBoard(f"--manifest: {bad}") from bad
        if told_project:
            # Only when told (`dev07-3-3-ur7`). A saved manifest may be any project's, and the plumb.toml
            # beside wherever the command was typed is not evidence of which.
            try:
                config = Config.find(project)
            except InvalidConfig as bad:
                raise CannotBoard(f"{bad}") from bad
            namespaces, declared, ignored = config.specs, config.declared, config.ignored
    else:
        from plumb.launch import LaunchFailed, produce

        try:
            config = Config.find(project)
        except InvalidConfig as bad:
            raise CannotBoard(f"{bad}") from bad
        try:
            with contextlib.redirect_stdout(sys.stderr if chatter is None else chatter):
                # No flag defers to what the project declared, which defaults to off (`dev07-2-2`). The
                # flag can only turn it *on*: a switch that silently overrode a project's own declaration
                # would make the board depend on how it was invoked. Progress is said as it happens — a
                # run measured in minutes that prints nothing looks like a hang.
                manifest, absent, blind = produce(config, pytest_args=list(ask.pytest_args),
                                                  mutation=ask.mutation, report=say, tests=ask.tests)
                namespaces, declared, ignored = config.specs, config.declared, config.ignored
        except (LaunchFailed, InvalidConfig) as bad:
            raise CannotBoard(f"{bad}") from bad
        if ask.emit_manifest:
            Manifest.write(manifest, Path(ask.emit_manifest))
            say(f"manifest → {ask.emit_manifest}")
        if ask.keep_at:
            Manifest.write(manifest, Path(ask.keep_at))
        adapter = config.adapter

    # Scope changes the *view* and never a status (`dev07-5-1`), and it is applied where the verdicts are
    # derived rather than to the document — the run observed what it observed whatever you asked to see,
    # so run-level facts read the whole manifest.
    for note in ignored:
        # Named where it happened, and on the board below: the run went ahead without it
        # (`dev00-1-2-ur6`).
        say(f"plumb: {note}")
    from plumb import __version__

    derived = Board.render(manifest, namespaces, absent, blind, scope=ask.scope, rendered_by=__version__,
                           declared=declared, ignored=ignored)

    if ask.series:
        # Before the board is shown in either form (`dev07-6-1-ur6`): `--json` once returned ahead of this,
        # so a pipeline reading JSON kept no history and nothing said so. Explicit, never a side effect: a
        # board run that quietly grew a store would make `--json` a mutating operation, and a series
        # nobody chose to keep is one nobody knows the shape of.
        from plumb.core.series import append

        changed = append(Path(ask.series), manifest)
        # Zero is the ordinary case on a healthy project and is said rather than left silent — "nothing
        # changed" and "the store was not written" are different facts (`dev07-3-3`).
        say(f"series: {len(changed)} transition(s) -> {ask.series}")
    return Boarded(derived, adapter)
