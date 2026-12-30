"""What a window lends the processes a test starts, and what it reads back (``dev07-1-4-sr7``).

A window knows which test it belongs to; a process the test starts knows only its environment. So the
window puts three things there while it is open — a folder holding a ``sitecustomize`` (the child's
side is :mod:`plumb.adapters.python.doorwatch`), where the doors are defined, and a file of its own
to name them in — and takes them out again when it closes. What is in the file when the window
closes is what the test's processes entered; a process that ends later writes into a file nobody
reads, so it is credited to nobody.

Everything is a temporary folder that belongs to this process and goes with it.
"""

from __future__ import annotations

import atexit
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from plumb.adapters.python import doorwatch

_ENV_PATH = "PYTHONPATH"

#: The folder this process lends, made on first use. Not made at all by a run whose surface
#: declares no entry point, and not made by a runtime the other side cannot use.
_home: Path | None = None
_counter = itertools.count()
_sites: dict = {}
#: What each open window has lent, innermost last. A child gets what the **innermost** lent: a test
#: that opens a window of its own inside the board's is asking about its own processes, and the
#: board's window around it must not overwrite where they say what they entered.
_lending: list = []
_original_init = None


def _folder() -> Path:
    global _home
    if _home is None:
        _home = Path(tempfile.mkdtemp(prefix="plumb-doors-"))
        atexit.register(shutil.rmtree, _home, ignore_errors=True)
        (_home / "drops").mkdir()
        # The shim is the child's programme and nothing more: this file's own text, then the two
        # calls that make it do something. Written rather than imported so that a child with no
        # plumb on its path still has all of it.
        source = Path(doorwatch.__file__).read_text(encoding="utf-8")
        (_home / "sitecustomize.py").write_text(
            f"{source}\n\narm()\nchain(__file__)\n", encoding="utf-8")
    return _home


def _lent_sites(surface) -> str:
    """The doors as the other side reads them, worked out once per surface."""
    key = id(surface)
    kept = _sites.get(key)
    if kept is None or kept[0] is not surface:
        kept = _sites[key] = (surface, json.dumps(surface.door_sites()))
    return kept[1]


class Lent:
    """One window's lending. ``names()`` is what the processes it was lent to entered."""

    def __init__(self, drop: Path | None):
        self._drop = drop

    def names(self) -> tuple[str, ...]:
        if self._drop is None:
            return ()
        try:
            text = self._drop.read_text(encoding="utf-8")
        except OSError:
            return ()  # nothing entered a door, so nothing was ever written
        finally:
            try:
                self._drop.unlink()
            except OSError:
                pass
        return tuple(dict.fromkeys(line for line in text.splitlines() if line))


@contextmanager
def lend(surface):
    """Put what a child needs in the environment for the length of one window.

    Gives back exactly what it found — and leaves alone any variable the test changed in the
    meantime, since that is the test's and not this window's to undo.
    """
    if not surface.declares_entry_points or not hasattr(sys, "monitoring"):
        yield Lent(None)
        return
    folder = _folder()
    drop = folder / "drops" / str(next(_counter))
    wanted = {
        doorwatch.SITES: _lent_sites(surface),
        doorwatch.DROP: str(drop),
        _ENV_PATH: os.pathsep.join([str(folder), *filter(None, [os.environ.get(_ENV_PATH)])]),
    }
    before = {name: os.environ.get(name) for name in wanted}
    os.environ.update(wanted)
    _lending.append(wanted)
    _reach_children()
    try:
        yield Lent(drop)
    finally:
        _lending.remove(wanted)
        if not _lending:
            _leave_children_alone()
        for name, value in wanted.items():
            if os.environ.get(name) == value:
                if before[name] is None:
                    del os.environ[name]
                else:
                    os.environ[name] = before[name]


def _merged(given: dict, wanted: dict) -> dict:
    """``given`` with what a window lends added: the doors and the drop, and the folder first on
    the path the caller chose."""
    merged = dict(given)
    merged[doorwatch.SITES] = wanted[doorwatch.SITES]
    merged[doorwatch.DROP] = wanted[doorwatch.DROP]
    folder = wanted[_ENV_PATH].split(os.pathsep)[0]
    chosen = [p for p in (given.get(_ENV_PATH) or "").split(os.pathsep) if p]
    merged[_ENV_PATH] = os.pathsep.join([folder, *(p for p in chosen if p != folder)])
    return merged


def _reach_children() -> None:
    """Lend at the one place that sees the environment a child will actually get.

    A test that builds the child's environment by hand — and sets `PYTHONPATH` to find its code, as
    one has to — has replaced what was put in this process's own. Merged into a copy, so what the
    caller passed is the caller's still. Installed by the first window open and taken out by the
    last, and left alone if something else has put itself in front in the meantime."""
    global _original_init
    if _original_init is not None:
        return
    _original_init = subprocess.Popen.__init__
    original = _original_init

    def lending(self, *args, **kwargs):
        given = kwargs.get("env")
        if isinstance(given, dict) and _lending:
            kwargs["env"] = _merged(given, _lending[-1])
        original(self, *args, **kwargs)

    lending._plumb_doors = True
    subprocess.Popen.__init__ = lending


def _leave_children_alone() -> None:
    global _original_init
    if getattr(subprocess.Popen.__init__, "_plumb_doors", False):
        subprocess.Popen.__init__ = _original_init
    _original_init = None
