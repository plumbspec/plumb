"""What a process the run did not trace says about the front doors it entered (``dev07-1-4-sr7``).

**This file is also the other process's whole programme.** A test starts a child, the child is any
Python, whether or not it can import plumb, and the one thing it inherits from the window is the
environment. So the window writes this file out as a ``sitecustomize`` and puts its folder first on
``PYTHONPATH``; the interpreter runs it before the child's own code. That is why it imports the
standard library and nothing else, and why nothing here runs on import: :func:`arm` is called by the
file the window writes, and by nobody else.

Only the *entry* is reported. A door is named once, as it is entered, to a file the window owns; what
the process ran beyond the door is nobody's business here (``dev07-1-4-sr8``).

Needs ``sys.monitoring``. On a runtime without it :func:`arm` does nothing and the child is left
exactly as it would have been without plumb, which is the degrade ``dev07-1-4-nfr1`` asks for.
"""

import importlib.machinery
import importlib.util
import json
import os
import sys

#: What the window tells the process: the doors as ``{definition: {file: name}}``, and the file to name
#: them in. Absent means nobody lent anything, and the process does nothing at all.
SITES = "PLUMB_DOORS"
DROP = "PLUMB_DOORS_DROP"

_FREE_TOOLS = (3, 4)


def arm() -> None:
    """Watch for the doors, if a window lent this process any."""
    lent, drop = os.environ.get(SITES), os.environ.get(DROP)
    if not lent or not drop or not hasattr(sys, "monitoring"):
        return
    try:
        sites = json.loads(lent)
    except ValueError:
        return
    monitoring = sys.monitoring
    tool = next((t for t in _FREE_TOOLS if monitoring.get_tool(t) is None), None)
    if tool is None:
        return
    named, doors = set(), {}

    def on_start(code, offset):
        # A door is answered from what was already worked out for it. Anything that is not a door
        # is switched off for good, so a process that runs for an hour pays for the number of
        # functions it has, not for the calls it made.
        door = doors.get(code)
        if door is None:
            # The definition's name first: it is a lookup, and nearly everything is switched off
            # on it. A file is resolved only for a name some door shares, which is how a child that
            # imports a hundred thousand functions is not made to stat each of their files.
            where = sites.get(getattr(code, "co_qualname", None))
            if where is None:
                return monitoring.DISABLE
            door = where.get(os.path.realpath(code.co_filename))
            if door is None:
                return monitoring.DISABLE
            doors[code] = door
        if door not in named:
            named.add(door)
            try:
                with open(drop, "a", encoding="utf-8") as out:
                    out.write(door + "\n")
            except OSError:
                pass  # the window is over and its folder is gone; there is nobody to tell
        return None

    monitoring.use_tool_id(tool, "plumb-doors")
    monitoring.register_callback(tool, monitoring.events.PY_START, on_start)
    monitoring.set_events(tool, monitoring.events.PY_START)


def chain(own: str) -> None:
    """Run the ``sitecustomize`` this one stands in front of, if the project or the system has one."""
    here = os.path.dirname(os.path.abspath(own))
    elsewhere = [p for p in sys.path if os.path.abspath(p or os.curdir) != here]
    spec = importlib.machinery.PathFinder.find_spec("sitecustomize", elsewhere)
    if spec is None or spec.loader is None:
        return
    module = importlib.util.module_from_spec(spec)
    sys.modules["sitecustomize"] = module
    spec.loader.exec_module(module)
