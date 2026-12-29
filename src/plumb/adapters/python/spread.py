"""A suite spread over several processes, observed as it is run (``dev07-1-ur1``, ``dev07-1-sr5``).

The adapter traces the process it runs in, and under ``pytest-xdist`` that process runs no tests: each worker runs some and
the one that makes the board only hears their reports. So the observing is done where the tests are, and what each process saw
is sent to the one that makes the board, which joins them before anything is derived.

Two halves, and neither knows more of the other than the dictionary between them (``PlumbAdapter.share`` and ``merge``):

* :class:`Controller` is registered beside the adapter, in the process that makes the board. It hands each worker what to observe
  with, and takes back what each one saw.
* This module is also a plugin of its own, named to every worker on its command line, and it gives the worker an adapter of its
  own when it was handed that — so a worker sees what a process of one saw, for the tests it runs.

The controller's hooks are xdist's and pytest refuses a hook it does not know, so :class:`Controller` is registered only where
xdist is, and an adapter run without it never carries them.
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

#: How a worker is told to load this module: by name, since a plugin object does not travel to another process.
WORKER = "plumb.adapters.python.spread"


def available() -> bool:
    try:
        import xdist  # noqa: F401
    except ImportError:
        return False
    return True


class Controller:
    """What the process that makes the board does when the tests run elsewhere."""

    def __init__(self, adapter):
        self.adapter = adapter

    def pytest_configure_node(self, node) -> None:
        """Tell a worker what to observe with: the declaration, which only this process was handed."""
        node.workerinput["plumb"] = {
            "marker": self.adapter.marker,
            "roots": [str(root) for root in self.adapter.surface.roots],
            "entry_points": sorted(self.adapter.surface.entry_points),
        }

    def pytest_xdist_node_collection_finished(self, node, ids) -> None:
        # The position's denominator is what will run, and this process never collects: a worker's list is the answer.
        self.adapter.to_run = len(ids)
        self.adapter._say_position()

    def pytest_testnodedown(self, node, error) -> None:
        sent = getattr(node, "workeroutput", {}).get("plumb")
        if sent is None:
            # It ended before it could say what it saw, so the tests it ran have no facts and the board would read them as
            # unobserved — a smaller board that looks like the whole of one.
            self.adapter.lost.append(str(getattr(getattr(node, "gateway", None), "id", "a worker")))
        else:
            self.adapter.merge(sent)


def pytest_configure(config) -> None:
    """On a worker: observe the tests it runs, with what the controller sent."""
    sent = getattr(config, "workerinput", {}).get("plumb")
    if sent is None:
        return
    from plumb.adapters.python.adapter import PlumbAdapter

    config.pluginmanager.register(PlumbAdapter.for_worker(sent), "plumb-observer")


@contextlib.contextmanager
def workers_can_import_plumb():
    """Where a worker finds this package: the same place this process did.

    A worker is a new interpreter, and a package found here by a path the launcher added is not found there. It is the one
    thing a worker needs from Plumb, so the folder it lives in is on the path they start with, for as long as they run.
    """
    import plumb

    here = str(Path(plumb.__file__).resolve().parent.parent)
    before = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = here if not before else here + os.pathsep + before
    try:
        yield
    finally:
        if before is None:
            os.environ.pop("PYTHONPATH", None)
        else:
            os.environ["PYTHONPATH"] = before
