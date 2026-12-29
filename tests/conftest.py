"""What every test in this directory is given, whether it asks or not.

The suite builds real projects in temporary directories and runs real boards over them. Anything
the tool writes *outside* a project therefore lands in the developer's own home unless it is
pointed somewhere else first — and a test that leaves its droppings on the machine that ran it is
one nobody notices until the machine is somebody else's.
"""

import os

import pytest


@pytest.fixture(autouse=True)
def _cache_in_the_tmp_dir(monkeypatch, tmp_path):
    """The adapter's scratch, per test rather than per developer.

    ``launch._scratch`` keys a project's run file and manifest by path under ``XDG_CACHE_HOME``,
    so every temporary project a test builds earns a directory of its own that nothing will ever
    read again. One suite run left 67 of them in a real ``~/.cache`` before this existed.

    Autouse because the tests that need it are exactly the ones that do not mention it: a board is
    driven through ``cli.main`` several layers above the scratch, and asking each of them to
    remember is how a cleanup rule ends up applied to the tests that already pass.
    """
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


@pytest.fixture(autouse=True)
def _config_in_the_tmp_dir(monkeypatch, tmp_path):
    """The developer's own credential, kept out of reach of the suite.

    The same rule as the scratch above, applied to the half that is not scratch. An enrolment lives
    outside any project, under ``XDG_CONFIG_HOME``, and is a file the tool writes that is **not**
    disposable.

    The environment variable alone does not do it. The default is a module constant resolved at
    **import**, so a test process that has already imported it keeps the developer's path whatever
    the environment says afterwards. The constant is therefore pointed at the temporary directory
    as well, and a test that redirects it itself still wins — monkeypatch is undone in reverse.
    """
    config = tmp_path / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    from plumb import enrolment

    monkeypatch.setattr(enrolment, "DEFAULT_ENROLMENT", config / "plumb" / "enrolment.json")


@pytest.fixture(autouse=True)
def _no_destination_from_the_machine(monkeypatch):
    """The other half of the developer's credential: the destination named in the environment.

    A destination named for a capability outranks an enrolment file (`dev07-6-2-1-D1`), so a test
    that points plumb at its own server through a file is overridden by whatever the machine names.
    CI's board step names the hosted series and its credential for plumb's own push, and the suite
    it runs inherited both: nine capture tests addressed the hosted series instead of their server,
    and nothing was sent only because none of them had a subject to send under. Cleared for every
    test; a test that names a destination itself sets it after this runs.
    """
    for name in list(os.environ):
        if name in ("PLUMB_ENDPOINT", "PLUMB_CREDENTIAL", "PLUMB_SUBJECT") or (
                name.startswith("PLUMB_") and name.endswith(("_ENDPOINT", "_CREDENTIAL", "_SUBJECT"))):
            monkeypatch.delenv(name)


@pytest.fixture
def runnable_tmp(tmp_path, request):
    """A temporary directory a test may *execute* from, which ``tmp_path`` is not always.

    ``/tmp`` is mounted ``noexec`` on some hosts — including the one this is written on — and
    pytest builds its temporary tree under ``TMPDIR``. Everything a test writes there behaves
    normally right up to the moment something tries to run it, and then ``os.access(…, X_OK)`` is
    ``False`` for a file whose mode bits plainly say otherwise. The installer test read that as
    *the installer did not mark the binary executable*, which is a real defect and was not this
    one.

    Skipping instead would be worse than the confusion: `dev00-1-1`'s whole claim is that the artifact
    **runs** in an environment of the adopter's own, and a test that quietly stops checking on the
    hosts where it is hardest to check is not evidence of anything. So the fallback is a directory
    beside the checkout, on a filesystem the repository is already known to be executable from,
    removed afterwards whichever branch is taken.
    """
    import shutil
    import stat
    import tempfile
    from pathlib import Path

    probe = tmp_path / ".exec-probe"
    probe.write_text("#!/bin/sh\ntrue\n")
    probe.chmod(probe.stat().st_mode | stat.S_IXUSR)
    runnable = os.access(probe, os.X_OK)
    probe.unlink()
    if runnable:
        return tmp_path

    here = Path(__file__).resolve().parent.parent / ".pytest-exec"
    here.mkdir(exist_ok=True)
    mine = Path(tempfile.mkdtemp(dir=here, prefix=request.node.name[:40] + "-"))
    request.addfinalizer(lambda: shutil.rmtree(mine, ignore_errors=True))
    return mine


# ---- the tests that run a mutation pass --------------------------------------------------------------------------------------
#
# A mutation pass runs the tests again for every change it makes, so a test of one is the most expensive kind this suite has: real
# worker processes, real builds, real trials. They are marked `mutation` and they run, because what they prove is part of the
# verdict (`dev07-2-1` to `dev07-2-3` read unproven without them) and the suite is spread over the cores. A person changing
# something they do not touch leaves them out with `-m "not mutation"`.
#
# What belongs is decided here and not at each test, so a new test of the same kind is in the category by what it is.
MUTATION_FILES = {
    "test_dotnet_mutation_shapes", "test_dotnet_mutation_worker", "test_java_worker", "test_java_primitives",
    "test_mutation_across_stories",
}
#: Files that hold the one set of checks every worker answers: the fake worker is the protocol, held in a moment, and the real
#: ones are what each language's worker costs.
MUTATION_WORKERS = {"test_mutation_wire_conformance", "test_mutation_wire_transcripts"}
#: Files that mix, and the words in a test's name that say it runs a pass.
MUTATION_NAMED = {
    "test_the_jvm_adapter": ("mutat",),
    "test_launch_interrupt": ("mutation",),
    "test_end_to_end": ("mutation", "mutant", "survivor"),
}
MUTATION_FIXTURES = {"mutated", "mutated_board"}


def pytest_configure(config):
    config.addinivalue_line("markers", "mutation: runs a mutation pass, the most expensive kind of test here; leave out with -m 'not mutation'")


def _runs_a_mutation_pass(item) -> bool:
    module = item.module.__name__.rsplit(".", 1)[-1]
    if module in MUTATION_FILES or MUTATION_FIXTURES & set(getattr(item, "fixturenames", ())):
        return True
    if module in MUTATION_WORKERS:
        worker = getattr(getattr(item, "callspec", None), "params", {}).get("worker")
        return worker is not None and worker.name != "fake"
    return any(word in item.name for word in MUTATION_NAMED.get(module, ()))


def _group(item) -> str:
    """What must run on one process when the suite is spread over several (`--dist loadgroup`).

    A file, because the tests in one share what they build and what they board. The files that hold one check for every worker
    split by worker, because each is its own program over its own project and the biggest of them is a third of the suite.
    """
    module = item.module.__name__.rsplit(".", 1)[-1]
    worker = getattr(getattr(item, "callspec", None), "params", {}).get("worker")
    return f"{module}-{worker.name}" if module in MUTATION_WORKERS and worker is not None else module


def pytest_collection_modifyitems(config, items):
    for item in items:
        item.add_marker(pytest.mark.xdist_group(_group(item)))
        if _runs_a_mutation_pass(item):
            item.add_marker(pytest.mark.mutation)
