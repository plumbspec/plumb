"""Start a program as though no window were open in the process starting it.

A board runs every test with its window open, and a window lends what a child needs to every process the test
starts — merged into the environment at the moment the process is made, over whatever the test passed
(`dev07-1-4-ur9`). A harness that checks what a program does with *no* window, or with one a test hands it, cannot be
told so by its environment: the lend lands after. So the program is started by a launcher that takes the lent names
out and only then starts it, which sees the environment the program will get.
"""

from __future__ import annotations

import sys

#: What a window lends, by name, across the adapters.
LENT = ("PLUMB_DOORS_DROP", "JAVA_TOOL_OPTIONS", "DOTNET_STARTUP_HOOKS")

_LAUNCHER = (
    "import os, subprocess, sys\n"
    "for name in sys.argv[1].split(','):\n"
    "    os.environ.pop(name, None)\n"
    "if sys.argv[2]:\n"
    "    os.environ['PLUMB_DOORS_DROP'] = sys.argv[2]\n"
    "sys.exit(subprocess.call(sys.argv[3:]))\n"
)


def unlent(command: list, drop: str = "") -> list:
    """``command``, started with nothing lent — or with ``drop`` as the drop a harness is told about."""
    return [sys.executable, "-c", _LAUNCHER, ",".join(LENT), drop, *command]
