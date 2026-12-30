"""The two sides of a process hand-off on .NET, held apart from any weave (`dev07-1-4-ur9`, `sr7`).

The opening side lends a window to a process a test starts and reads what the process named as the window closes; the child side
names each door once, and only while the file it was told about is there. A process that ends after the window is credited to
nobody, which is a rule about both: the opener has taken the file away, and the child will not put it back.

Called as woven code calls the adapter, from a program of its own, because the members are the adapter's and not its callers'.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).parent / "dotnet_hand_off_fixture"
ADAPTER = REPO / "adapters" / "dotnet" / "build" / "PlumbSpec.Adapter.dll"

needs_adapter = pytest.mark.skipif(
    shutil.which("dotnet") is None or not ADAPTER.is_file(),
    reason="needs the .NET SDK and `dotnet build adapters/dotnet/adapter` to have run")


def _environment(told: str | None = None) -> dict:
    """What a harness is run with: never what a board's window lent this process, which would read as a window open in it."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PLUMB_DOORS_DROP", "DOTNET_STARTUP_HOOKS")}
    env.update({"DOTNET_CLI_TELEMETRY_OPTOUT": "1", "DOTNET_NOLOGO": "1"})
    if not env.get("DOTNET_ROOT") and shutil.which("dotnet"):
        env["DOTNET_ROOT"] = str(Path(shutil.which("dotnet")).resolve().parent)
    if told is not None:
        env["PLUMB_DOORS_DROP"] = told
    return env


@pytest.fixture(scope="module")
def harness(tmp_path_factory) -> Path:
    work = tmp_path_factory.mktemp("hand-off") / "fixture"
    shutil.copytree(FIXTURE, work, ignore=shutil.ignore_patterns("bin", "obj"))
    built = subprocess.run(["dotnet", "build", "Harness", f"-p:PlumbAdapter={ADAPTER}"], cwd=work, capture_output=True,
                           encoding="utf-8", errors="replace", env=_environment(), timeout=600)
    assert built.returncode == 0, built.stdout[-3000:]
    return work / "Harness" / "bin" / "Debug" / "net6.0" / "Harness.dll"


def _run(harness: Path, mode: str, told: str | None = None) -> dict[str, str]:
    done = subprocess.run(["dotnet", str(harness), mode], capture_output=True, encoding="utf-8", errors="replace",
                          env=_environment(told), timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    return {line.split(" ", 1)[0]: line.split(" ", 1)[1] for line in done.stdout.splitlines()}


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_a_process_is_lent_the_window_and_what_it_named_is_read_as_the_window_closes(harness):
    """A process started with no window open is told nothing; one started inside a window is told where to put its doors. What
    it wrote is read when the window closes — each door once, in the order first named — and counts as the test having been
    through it, though no thread of the test entered one. The file is taken away then, a process that writes after it is
    credited to nobody, and one started after the window is lent nothing."""
    said = _run(harness, "window")
    assert said["shut"] == "False", "a process started with no window open was lent one"
    assert said["open"] == "True"
    assert said["through"] == "B#door,A#door"
    assert said["elsewhere"] == "True", "a door named by a process must ground the test"
    assert said["gone"] == "True"
    assert said["late"] == "B#door,A#door", "what was written after the window closed was credited to the test"
    assert said["after"] == "False", "a process started after the window closed was lent it"


@needs_adapter
@pytest.mark.proves("dev07-1-4", depth="unit")
def test_a_process_names_each_door_once_while_the_window_is_open_and_writes_nowhere_after(harness, tmp_path):
    """The child's side: once for each door, and only for as long as the file it was told about is there. The opener removes it
    as the window closes, so a process that ends after the window finds nothing to write to; creating it again would put a door
    into a window that is shut, and the next test to open one at that place would be credited with it."""
    open_window = tmp_path / "drop.txt"
    open_window.write_text("")
    _run(harness, "tell", told=str(open_window))
    assert open_window.read_text().splitlines() == ["B#door", "A#door"]

    shut = tmp_path / "gone.txt"
    _run(harness, "tell", told=str(shut))
    assert not shut.exists(), "a process that ends after the window wrote where nobody was reading"
