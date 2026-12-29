"""What a .NET test that reads the production artifact is told it did (``dev07-1-3-sr19``), over a project built by a real SDK
and run by a real test host, one board for the whole file."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
FIXTURE = Path(__file__).parent / "dotnet_mutation_fixture"


def _runs() -> bool:
    from plumb.launchers import dotnet

    try:
        where = dotnet._engine_platform()
        library = dotnet._instrumenter_files(where.rid)[0]
    except Exception:
        return False
    return (shutil.which("dotnet") is not None and (REPO / "adapters" / "dotnet" / "build" / "PlumbSpec.Adapter.dll").is_file()
            and (REPO / "adapters" / "dotnet" / "build" / "instrumenter" / where.rid / library).is_file())


needs_dotnet = pytest.mark.skipif(not _runs(), reason="needs the .NET adapter and its instrumenter built")


@pytest.fixture(scope="module")
def said(tmp_path_factory):
    """Each test of the project and the fact the board said of it."""
    project = tmp_path_factory.mktemp("reads") / "project"
    shutil.copytree(FIXTURE, project, ignore=shutil.ignore_patterns("bin", "obj", "SlowTests.cs"))
    (project / "plumb.toml").write_text(
        'adapter = "dotnet"\nentry_points = ["Shop.Calc.Over"]\nproduction = ["Shop", "Extras"]\n'
        '[dotnet]\ntests = "ShopTests/bin/Debug/net6.0/ShopTests.dll"\n')
    env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
    built = subprocess.run(["dotnet", "build", "ShopTests/ShopTests.csproj"], cwd=project, capture_output=True, text=True)
    assert built.returncode == 0, built.stdout[-3000:]
    done = subprocess.run([sys.executable, "-m", "plumb.cli", "board", "--tests", "--project", str(project)],
                          capture_output=True, encoding="utf-8", errors="replace", cwd=REPO, timeout=900, env=env)
    facts = {test: fact for fact, test in re.findall(
        r"^dotnet: {4}(grounded|ungrounded|inert|untouched|dispatched|not-checked)\s+(.+)$", done.stderr, re.M)}
    assert facts, done.stderr[-3000:]
    return facts


@needs_dotnet
@pytest.mark.proves("dev07-1-3", depth="wiring")
@pytest.mark.parametrize("test,fact", (
    ("ShopTests.ArtifactTests.ReadsTheArtifact", "inert"),
    ("ShopTests.ArtifactTests.ReadsTheSymbolsOfTheArtifact", "inert"),
    ("ShopTests.ArtifactTests.ReadsTheTypesOfTheArtifact", "inert"),
    ("ShopTests.ArtifactTests.ReadsAnAssemblyThatLoadedAfterTheFirstRead", "inert"),
    ("ShopTests.ArtifactTests.ReadsATestsOwnFile", "untouched"),
))
def test_a_test_that_reads_the_artifact_and_runs_none_of_it_is_inert(said, test, fact):
    assert said.get(test) == fact
