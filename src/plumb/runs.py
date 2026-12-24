"""One directory per run, and who holds a project (`dev07-3-2-sr3`, `dev07-2-3-sr07`, `dev07-2-3-sr08`).

A project's run file, manifest and parked original used to live in one directory keyed by the
project's path alone, so a second board began over the first's facts, and a board begun during a
mutation run restored the parked original from under it. Each run now has a directory of its own
under the project's, with an owner stamp saying which process it is.

**A run in progress is told apart from a dead one by the process being alive, never by the file it
left.** A leftover file cannot say whether the run that wrote it is still going, and guessing wrong
either way is a silent failure: restore under a live run and its mutant is gone mid-run, or wait on
a dead one and the project is wedged for ever. The stamp holds the process's start as well as its
number, because a number alone is reused.

Standard library only, and nothing here knows a language: the adapters never see this module, only
the directory they are handed.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

#: How many finished runs a project keeps beside the one being made. Enough to compare a board with
#: the one before it, few enough that a CI machine's cache does not grow with its history.
KEEP = 5

OWNER = "owner"
ENDED = "ended"
LATEST = "latest"

#: What a mutation run leaves while a mutant stands in for the original. Spelled here as well as in
#: the adapters because recovery must find it in a run that is gone, and a directory that holds one
#: is never pruned: it is the only copy of somebody's source.
PARKED = ".plumb-mutation-rescue"


class Held(RuntimeError):
    """Another run of this project is in progress and this one may not start beside it."""


def project_dir(root: Path | str) -> Path:
    """Where every run of one project lives, keyed by its resolved path.

    Cache rather than state: losing it costs nothing at all. Keyed by path because one tool serves
    many checkouts, and two of them sharing a directory would answer for whichever ran last.
    """
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    key = hashlib.blake2b(str(Path(root).resolve()).encode(), digest_size=8).hexdigest()
    return cache / "plumb" / "runs" / key


def _ticks(pid: int) -> int | None:
    """A process's start, in the kernel's own ticks, where the platform says. ``None`` elsewhere,
    where the number alone has to do."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return None
    # The command name is in parentheses and may itself hold spaces or parentheses.
    try:
        return int(stat[stat.rindex(")") + 2:].split()[19])
    except (ValueError, IndexError):
        return None


def stamp(pid: int | None = None, mutating: bool = False) -> dict:
    pid = os.getpid() if pid is None else pid
    return {"pid": pid, "ticks": _ticks(pid), "mutating": bool(mutating),
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def write_owner(run: Path, owner: dict) -> None:
    (run / OWNER).write_text(json.dumps(owner))


def read_owner(run: Path) -> dict | None:
    try:
        return json.loads((run / OWNER).read_text())
    except (OSError, ValueError):
        return None


def alive(owner: dict | None) -> bool:
    """Whether the process that stamped this is still that process."""
    if not owner or not isinstance(owner.get("pid"), int):
        return False
    pid = owner["pid"]
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass            # exists, and is somebody else's
    except OSError:
        return False
    then = owner.get("ticks")
    return then is None or _ticks(pid) in (None, then)


def in_progress(run: Path) -> bool:
    """Started, not ended, and its process still there."""
    return not (run / ENDED).exists() and alive(read_owner(run))


def _runs(root: Path | str) -> list[Path]:
    here = project_dir(root)
    if not here.is_dir():
        return []
    return sorted(d for d in here.iterdir() if d.is_dir())


def begin(root: Path | str, mutating: bool = False) -> Path:
    """Make this run's directory, or raise :class:`Held` having left nothing behind.

    Announced before looked for: this run's stamp is on disk before the others are read, so two
    runs starting together each see the other, and at worst both refuse — which is safe, where both
    proceeding over a mutant is not.
    """
    here = project_dir(root)
    here.mkdir(parents=True, exist_ok=True)
    mine = here / f"{time.time_ns():020x}-{os.getpid()}"
    mine.mkdir()
    write_owner(mine, stamp(mutating=mutating))

    for other in _runs(root):
        if other == mine or not in_progress(other):
            continue
        theirs = read_owner(other) or {}
        if theirs.get("mutating") or mutating:
            shutil.rmtree(mine, ignore_errors=True)
            raise Held(_why(theirs, mutating))
    _prune(root, keep_besides=mine)
    return mine


def _why(theirs: dict, mutating: bool) -> str:
    who = f"pid {theirs.get('pid')}, since {theirs.get('started', 'an unknown time')}"
    if theirs.get("mutating"):
        return (f"a mutation run ({who}) holds this project: it rewrites the source in place, so "
                "anything measured meanwhile would be measured over a mutant. Wait for it to "
                "finish, or stop it — stopping puts the source back")
    return (f"another run ({who}) is in progress, and mutation rewrites the source in place, so "
            "it will not start beside one. Let that run finish first")


def end(run: Path) -> None:
    """Mark a run finished, and make it the one a reader of the last run is handed."""
    (run / ENDED).write_text("")
    pointer = run.parent / LATEST
    scratch = run.parent / f".{LATEST}.{os.getpid()}"
    scratch.write_text(run.name)
    os.replace(scratch, pointer)


def latest(root: Path | str) -> Path | None:
    """The last run to end, or ``None``. Never one still in progress."""
    try:
        name = (project_dir(root) / LATEST).read_text().strip()
    except OSError:
        return None
    one = project_dir(root) / name
    return one if one.is_dir() else None


def gone(run: Path) -> bool:
    """Ended, or its process is not there: the two ways a parked original becomes recoverable."""
    return (run / ENDED).exists() or not alive(read_owner(run))


def recoverable(root: Path | str) -> list[Path]:
    """Directories of runs that have gone and left an original parked."""
    return [d for d in _runs(root) if (d / PARKED).is_file() and gone(d)]


def _prune(root: Path | str, keep_besides: Path) -> None:
    done = [d for d in _runs(root)
            if d != keep_besides and gone(d) and not (d / PARKED).exists()]
    for old in done[:-KEEP] if len(done) > KEEP else []:
        shutil.rmtree(old, ignore_errors=True)


# ---- the board a long-lived server keeps for a later question (`dev00-1-6-sr8`) -------------

#: Where the boards the MCP server keeps live, beside the runs. One file per board, so a second
#: board never begins over the first's, and a pointer saying which finished last.
BOARDS = "boards"


def _boards(root: Path | str) -> Path:
    return project_dir(root) / BOARDS


def kept_new(root: Path | str) -> Path:
    """A path of this board's own to emit its manifest to. Nothing is written there yet."""
    here = _boards(root)
    here.mkdir(parents=True, exist_ok=True)
    return here / f"{time.time_ns():020x}-{os.getpid()}.json"


def kept_name(root: Path | str) -> str | None:
    """Which board is published now. Taken when a board *begins*, so a failure can tell whether
    anything finished while it ran."""
    try:
        return (_boards(root) / LATEST).read_text().strip() or None
    except OSError:
        return None


def keep(root: Path | str, board: Path) -> None:
    """Publish a finished board whole, and make it the one `story` reads.

    The pointer is replaced rather than written in place, so a reader sees the old board or the
    new one and never half of either. Boards older than the last few are pruned.
    """
    here = _boards(root)
    scratch = here / f".{LATEST}.{os.getpid()}"
    scratch.write_text(board.name)
    os.replace(scratch, here / LATEST)
    old = sorted(f for f in here.glob("*.json") if f != board)
    for stale in old[:-KEEP] if len(old) > KEEP else []:
        stale.unlink(missing_ok=True)


def kept(root: Path | str) -> Path | None:
    """The last board to finish, or ``None``."""
    name = kept_name(root)
    one = _boards(root) / name if name else None
    return one if one is not None and one.is_file() else None


def unkeep_if_unchanged(root: Path | str, began: str | None) -> None:
    """A board that could not run leaves no older board to be read as the last.

    Only if nothing was published since it began: another board finishing meanwhile is a newer
    answer than this failure, and erasing it would hide a board that succeeded.
    """
    if kept_name(root) == began:
        (_boards(root) / LATEST).unlink(missing_ok=True)


# ---- what ran over a build, kept outside the project (`dev07-5-2-ur16`) ----------------------

BUILD = "build-stamp.json"


def fingerprint(dirs) -> str | None:
    """A build output's state: which class files, how big, and when each was last written.

    ``None`` for no class files at all, because a build that is not there has nothing to be stale.
    Metadata only, never the contents: a build tool rewrites a class it rebuilt, and what is being
    asked is whether anything did, across thousands of files, before a run that costs minutes.
    """
    held = hashlib.blake2b(digest_size=16)
    found = False
    for number, base in enumerate(Path(d) for d in dirs):
        if not base.is_dir():
            continue
        for here, _, names in sorted(os.walk(base)):
            for name in sorted(n for n in names if n.endswith(".class")):
                try:
                    seen = (Path(here) / name).stat()
                except OSError:
                    continue
                found = True
                rel = os.path.relpath(os.path.join(here, name), base)
                held.update(f"{number}\0{rel}\0{seen.st_size}\0{seen.st_mtime_ns}\n".encode())
    return held.hexdigest() if found else None


def recall_build(root: Path | str) -> dict | None:
    try:
        return json.loads((project_dir(root) / BUILD).read_text())
    except (OSError, ValueError):
        return None


def remember_build(root: Path | str, record: dict) -> None:
    here = project_dir(root)
    here.mkdir(parents=True, exist_ok=True)
    scratch = here / f".{BUILD}.{os.getpid()}"
    scratch.write_text(json.dumps(record))
    os.replace(scratch, here / BUILD)
